"""Authentication, CSRF, owned receipts, tamper resistance and response recovery."""
import re
from decimal import Decimal
from unittest import mock
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.db import OperationalError
from django.http import Http404
from django.test import Client
from django.urls import Resolver404, resolve, reverse

from catalog.models import Product
from orders import services
from orders.models import Order
from orders.tests import CheckoutTestCase


class CheckoutHTTPTests(CheckoutTestCase):
    def setUp(self):
        self.review_url = reverse("checkout:review")
        self.place_url = reverse("checkout:place")
        self.client.force_login(self.owner)

    def _cart_version(self, client=None):
        html = (client or self.client).get(self.review_url).content.decode()
        return re.search(r'name="cart_version" value="([0-9a-f]{64})"', html).group(1)

    def test_review_and_head_do_not_mutate_or_reserve_a_key(self):
        self.make_cart()
        before = self.state()
        first = self.client.get(self.review_url)
        second = self.client.get(self.review_url)
        self.assertEqual(first.status_code, 200)
        self.assertNotEqual(first.context["form"].initial["checkout_key"], second.context["form"].initial["checkout_key"])
        self.assertEqual(self.client.head(self.review_url).status_code, 200)
        self.assertEqual(self.state(), before)

    def test_review_without_cart_is_read_only(self):
        response = self.client.get(self.review_url)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["snapshot"].cart_id)

    def test_success_and_replay_redirect_303_to_same_owned_receipt(self):
        self.make_cart()
        key = str(uuid4())
        first = self.client.post(self.place_url, {"checkout_key": key, "cart_version": self._cart_version()})
        self.assertEqual(first.status_code, 303)
        order = Order.objects.get()
        self.assertEqual(first["Location"], reverse("checkout:receipt", args=[order.public_id]))
        before = self.state()
        second = self.client.post(self.place_url, {"checkout_key": key})
        self.assertEqual(second.status_code, 303)
        self.assertEqual(second["Location"], first["Location"])
        self.assertEqual(self.state(), before)
        receipt = self.client.get(first["Location"])
        self.assertContains(receipt, "Xoài")
        self.assertNotContains(receipt, key)

    def test_business_error_preserves_same_key_and_all_data(self):
        self.make_cart()
        Product.objects.filter(pk=self.product.pk).update(is_active=False)
        before = self.state()
        key = str(uuid4())
        response = self.client.post(self.place_url, {"checkout_key": key, "cart_version": self._cart_version()})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.context["form"]["checkout_key"].value(), key)
        self.assertEqual(self.state(), before)

    def test_empty_cart_is_400(self):
        before = self.state()
        self.assertEqual(self.client.post(self.place_url, {"checkout_key": str(uuid4())}).status_code, 400)
        self.assertEqual(self.state(), before)

    def test_bad_keys_do_not_auto_generate_another_key(self):
        self.make_cart()
        before = self.state()
        for key in (None, "", "bad", "a" * 100, "' OR '1'='1", "<script>alert(1)</script>"):
            data = {} if key is None else {"checkout_key": key}
            with self.subTest(key=key):
                response = self.client.post(self.place_url, data)
                self.assertEqual(response.status_code, 400)
                self.assertIn("checkout_key", response.context["form"].errors)
        self.assertEqual(self.state(), before)

    def test_client_order_fields_cannot_select_cart_or_change_totals(self):
        self.make_cart()
        other_cart = self.make_cart(actor=self.other, lines=[(self.second_product, 1)])
        key = str(uuid4())
        response = self.client.post(self.place_url, {
            "checkout_key": key, "cart_version": self._cart_version(),
            "user_id": self.other.pk, "cart_id": other_cart.pk,
            "product_id": self.second_product.pk, "product_ids": [self.second_product.pk],
            "quantity": "100", "price": "0", "total": "0", "status": "completed",
            "order_id": "999999", "next": "https://example.invalid/",
        })
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response["Location"].startswith("/checkout/receipt/"))
        order = Order.objects.get()
        self.assertEqual((order.user_id, order.total, order.status), (self.owner.pk, Decimal("130000.00"), "pending"))
        self.assertEqual(order.items.get().quantity, 2)
        self.assertEqual(other_cart.items.count(), 1)

    def test_client_cannot_exclude_bad_line_by_sending_only_active_product_id(self):
        self.make_cart(lines=[(self.product, 1), (self.second_product, 1)])
        Product.objects.filter(pk=self.second_product.pk).update(is_active=False)
        before = self.state()
        response = self.client.post(self.place_url, {
            "checkout_key": str(uuid4()), "cart_version": self._cart_version(), "product_id": self.product.pk,
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.state(), before)

    def test_other_users_receipt_is_404_for_customer_staff_and_superuser(self):
        order = self.make_order(actor=self.other)
        url = reverse("checkout:receipt", args=[order.public_id])
        before = self.state()
        for staff, superuser in ((False, False), (True, False), (True, True)):
            self.owner.is_staff, self.owner.is_superuser = staff, superuser
            self.owner.save()
            self.client.force_login(self.owner)
            self.assertEqual(self.client.get(url).status_code, 404)
            with self.assertRaises(Http404):
                services.get_receipt(actor=self.owner, order_id=order.pk)
            with self.assertRaises(Http404):
                services.get_receipt_by_public_id(actor=self.owner, public_id=order.public_id)
        self.assertEqual(self.state(), before)

    def test_bad_receipt_ids_are_404_before_service_queries(self):
        order = self.make_order()
        self.assertEqual(self.client.get(reverse("checkout:receipt", args=[order.pk])).status_code, 404)
        for value in ("0", "-1", "01", "bad", "1.5", "9223372036854775808", "9" * 100, "' OR '1'='1"):
            with self.subTest(value=value):
                self.assertEqual(self.client.get(reverse("checkout:receipt", args=[value])).status_code, 404)
                with self.assertNumQueries(0), self.assertRaises(Http404):
                    services.get_receipt(actor=self.owner, order_id=value)
                with self.assertNumQueries(0), self.assertRaises(Http404):
                    services.get_receipt_by_public_id(actor=self.owner, public_id=value)
        sample = uuid4()
        for bad_uuid in (
            str(order.pk),
            str(sample).upper(),
            sample.hex,
            "00000000-0000-1000-8000-000000000000",
            "00000000-0000-0000-0000-000000000000",
        ):
            with self.subTest(bad_uuid=bad_uuid):
                self.assertEqual(self.client.get(reverse("checkout:receipt", args=[bad_uuid])).status_code, 404)
                with self.assertNumQueries(0), self.assertRaises(Http404):
                    services.get_receipt_by_public_id(actor=self.owner, public_id=bad_uuid)
        self.assertEqual(self.client.get(reverse("checkout:receipt", args=[uuid4()])).status_code, 404)

    def test_receipt_get_and_head_are_read_only(self):
        order = self.make_order()
        before = self.state()
        url = reverse("checkout:receipt", args=[order.public_id])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.head(url).status_code, 200)
        self.assertEqual(self.state(), before)

    def test_anonymous_valid_requests_redirect_to_login(self):
        order = self.make_order()
        authenticated = Client(enforce_csrf_checks=True)
        authenticated.force_login(self.owner)
        authenticated.get(self.review_url)
        token = authenticated.cookies["csrftoken"].value
        anonymous = Client(enforce_csrf_checks=True)
        anonymous.cookies["csrftoken"] = token
        before = self.state()
        self.assertEqual(anonymous.get(self.review_url).status_code, 302)
        self.assertEqual(anonymous.get(reverse("checkout:receipt", args=[order.public_id])).status_code, 302)
        response = anonymous.post(self.place_url, {"checkout_key": str(uuid4()), "csrfmiddlewaretoken": token})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/accounts/login/?next="))
        self.assertEqual(self.state(), before)

    def test_disabled_user_cannot_checkout_or_read_receipt(self):
        self.make_cart()
        order = self.make_order()
        type(self.owner).objects.filter(pk=self.owner.pk).update(is_active=False)
        before = self.state()
        self.assertEqual(self.client.post(self.place_url, {"checkout_key": str(uuid4())}).status_code, 302)
        self.assertEqual(self.client.get(reverse("checkout:receipt", args=[order.public_id])).status_code, 302)
        with self.assertRaises(PermissionDenied):
            services.get_receipt(actor=self.owner, order_id=order.pk)
        with self.assertRaises(PermissionDenied):
            services.get_receipt_by_public_id(actor=self.owner, public_id=order.public_id)
        with self.assertRaises(PermissionDenied):
            services.get_receipt(actor=AnonymousUser(), order_id=order.pk)
        self.assertEqual(self.state(), before)

    def test_wrong_methods_never_mutate(self):
        self.make_cart()
        order = self.make_order()
        before = self.state()
        self.assertEqual(self.client.get(self.place_url).status_code, 405)
        for method in ("put", "patch", "delete"):
            self.assertEqual(getattr(self.client, method)(self.place_url).status_code, 405)
        self.assertEqual(self.client.post(self.review_url).status_code, 405)
        self.assertEqual(self.client.post(reverse("checkout:receipt", args=[order.public_id])).status_code, 405)
        self.assertEqual(self.state(), before)

    def test_csrf_missing_wrong_and_valid_tokens(self):
        self.make_cart()
        before = self.state()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        version = self._cart_version(client)
        key = str(uuid4())
        self.assertEqual(client.post(self.place_url, {"checkout_key": key, "cart_version": version}).status_code, 403)
        self.assertEqual(client.post(self.place_url, {
            "checkout_key": key, "cart_version": version, "csrfmiddlewaretoken": "x" * 32,
        }).status_code, 403)
        self.assertEqual(self.state(), before)
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.post(self.place_url, {
            "checkout_key": key, "cart_version": version, "csrfmiddlewaretoken": token,
        }).status_code, 303)

    def test_snapshot_html_is_escaped_and_later_product_changes_do_not_rewrite_it(self):
        payload = "<script>alert(1)</script>"
        Product.objects.filter(pk=self.product.pk).update(name=payload)
        self.make_cart()
        response = self.client.post(self.place_url, {"checkout_key": str(uuid4()), "cart_version": self._cart_version()})
        Product.objects.filter(pk=self.product.pk).update(name="Tên khác", price=Decimal("1.00"))
        receipt = self.client.get(response["Location"])
        self.assertContains(receipt, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(receipt, payload)
        self.assertNotContains(receipt, "Tên khác")

    def test_known_lock_conflict_is_409_with_same_key_and_no_followup_query(self):
        self.make_cart()
        key = str(uuid4())
        before = self.state()
        with mock.patch("orders.services.checkout", side_effect=services.CheckoutBusyError("Vui lòng thử lại.")) as checkout:
            with mock.patch("orders.checkout_views.get_cart_snapshot") as snapshot:
                response = self.client.post(self.place_url, {"checkout_key": key})
            snapshot.assert_not_called()
            checkout.assert_called_once()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.context["form"]["checkout_key"].value(), key)
        self.assertEqual(self.state(), before)

    def test_unknown_database_error_does_not_claim_failed_commit_or_expose_details(self):
        self.make_cart()
        key = str(uuid4())
        before = self.state()
        with mock.patch("orders.services.checkout", side_effect=OperationalError("driver-sensitive-details")):
            with mock.patch("orders.checkout_views.get_cart_snapshot") as snapshot:
                response = self.client.post(self.place_url, {"checkout_key": key})
            snapshot.assert_not_called()
        self.assertContains(response, "Chưa xác nhận được kết quả", status_code=503)
        self.assertNotContains(response, "driver-sensitive-details", status_code=503)
        self.assertEqual(response.context["form"]["checkout_key"].value(), key)
        self.assertEqual(self.state(), before)

    def test_checkout_routes_and_shared_error_navigation_contract(self):
        order = self.make_order()
        before = self.state()
        self.assertEqual(resolve(self.review_url).view_name, "checkout:review")
        self.assertEqual(resolve(reverse("home")).view_name, "home")
        self.assertEqual(resolve(reverse("admin:index")).view_name, "admin:index")
        for path in (f"/orders/{order.pk}/edit/", "/admin/"):
            with self.subTest(path=path), self.assertRaises(Resolver404):
                resolve(path)
        self.assertEqual(self.state(), before)
