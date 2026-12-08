"""Real HTTP adapters with test-only template/URLConf; no production UI claims."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock
from uuid import uuid4

from django.db import OperationalError
from django.test import Client
from django.urls import NoReverseMatch, Resolver404, resolve, reverse

from catalog.models import Product
from cart import services
from cart.models import Cart, CartItem
from cart.tests import CartTestCase


class CartHTTPTests(CartTestCase):
    def setUp(self):
        self.item = self.make_item(quantity=5)
        self.cart = self.item.cart
        self.client.force_login(self.owner)
        self.detail_url = reverse("cart:detail")
        self.add_url = reverse("cart:add")
        self.update_url = reverse("cart:update", args=[self.item.public_id])
        self.remove_url = reverse("cart:remove", args=[self.item.public_id])

    def values(self):
        return (Cart.objects.values().get(pk=self.cart.pk), CartItem.objects.values().get(pk=self.item.pk))

    def test_get_and_head_are_read_only(self):
        before = self.values()
        self.assertEqual(self.client.get(self.detail_url).status_code, 200)
        self.assertEqual(self.client.head(self.detail_url).status_code, 200)
        self.assertEqual(self.values(), before)

    def test_empty_get_does_not_create_cart(self):
        self.client.force_login(self.other)
        response = self.client.get(self.detail_url)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["snapshot"].cart_id)
        self.assertFalse(Cart.objects.filter(user=self.other).exists())

    def test_add_accumulates_and_redirects(self):
        response = self.client.post(self.add_url, {"product_id": self.product.pk, "quantity": "2"})
        self.assertRedirects(response, self.detail_url)
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 7)

    def test_update_sets_absolute_quantity_and_touches_cart(self):
        timestamp = self.cart.updated_at + timedelta(minutes=1)
        with mock.patch("django.utils.timezone.now", return_value=timestamp):
            response = self.client.post(self.update_url, {"quantity": "2"})
        self.assertEqual(response.status_code, 302)
        self.item.refresh_from_db()
        self.cart.refresh_from_db()
        self.assertEqual(self.item.quantity, 2)
        self.assertEqual(self.cart.updated_at, timestamp)

    def test_delete_last_item_touches_cart_and_retains_it(self):
        timestamp = self.cart.updated_at + timedelta(minutes=1)
        with mock.patch("django.utils.timezone.now", return_value=timestamp):
            response = self.client.post(self.remove_url)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(CartItem.objects.filter(pk=self.item.pk).exists())
        self.cart.refresh_from_db()
        self.assertEqual(self.cart.updated_at, timestamp)

    def test_inactive_strict_decrease_is_allowed(self):
        Product.objects.filter(pk=self.product.pk).update(is_active=False, stock=3)
        self.assertEqual(self.client.post(self.update_url, {"quantity": "2"}).status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 2)

    def test_inactive_equal_and_increase_preserve_item_and_timestamp(self):
        Product.objects.filter(pk=self.product.pk).update(is_active=False)
        before = self.values()
        for quantity in (5, 6):
            with self.subTest(quantity=quantity):
                self.assertEqual(self.client.post(self.update_url, {"quantity": quantity}).status_code, 400)
                self.assertEqual(self.values(), before)

    def test_inactive_decrease_still_above_stock_is_rejected(self):
        Product.objects.filter(pk=self.product.pk).update(is_active=False, stock=3)
        before = self.values()
        self.assertEqual(self.client.post(self.update_url, {"quantity": "4"}).status_code, 400)
        self.assertEqual(self.values(), before)

    def test_inactive_zero_stock_allows_only_removal(self):
        Product.objects.filter(pk=self.product.pk).update(is_active=False, stock=0)
        before = self.values()
        self.assertEqual(self.client.post(self.update_url, {"quantity": "1"}).status_code, 400)
        self.assertEqual(self.values(), before)
        self.assertEqual(self.client.post(self.remove_url).status_code, 302)

    def test_add_out_of_stock_or_inactive_is_rejected(self):
        before = self.values()
        for values in ({"stock": 0}, {"stock": 200, "is_active": False}):
            Product.objects.filter(pk=self.product.pk).update(**values)
            self.assertEqual(self.client.post(self.add_url, {"product_id": self.product.pk, "quantity": "1"}).status_code, 400)
            self.assertEqual(self.values(), before)

    def test_bad_quantities_do_not_write(self):
        before = self.values()
        for value in ("-1", "0", "101", "1.5", "1.0", "True", "1e1", "１", "NaN", "Infinity", "", " 1"):
            for url in (self.add_url, self.update_url):
                with self.subTest(value=value, url=url):
                    response = self.client.post(url, {"product_id": self.product.pk, "quantity": value})
                    self.assertEqual(response.status_code, 400)
                    self.assertIn("quantity", response.context["form"].errors)
                    self.assertEqual(self.values(), before)
        self.assertEqual(self.client.post(self.update_url, {}).status_code, 400)
        self.assertEqual(self.values(), before)

    def test_add_checks_combined_cap_and_available_stock(self):
        before = self.values()
        self.assertEqual(self.client.post(self.add_url, {"product_id": self.product.pk, "quantity": "100"}).status_code, 400)
        Product.objects.filter(pk=self.product.pk).update(stock=5)
        self.assertEqual(self.client.post(self.add_url, {"product_id": self.product.pk, "quantity": "1"}).status_code, 400)
        self.assertEqual(self.values(), before)

    def test_cross_user_update_and_remove_are_404_even_with_invalid_quantity(self):
        self.client.force_login(self.other)
        before = self.values()
        for url, data in ((self.update_url, {"quantity": "bad"}), (self.update_url, {"quantity": "1"}), (self.remove_url, {})):
            self.assertEqual(self.client.post(url, data).status_code, 404)
            self.assertEqual(self.values(), before)

    def test_staff_and_superuser_do_not_bypass_ownership(self):
        before = self.values()
        for superuser in (False, True):
            self.other.is_staff = True
            self.other.is_superuser = superuser
            self.other.save()
            self.client.force_login(self.other)
            self.assertEqual(self.client.post(self.update_url, {"quantity": "1"}).status_code, 404)
            self.assertEqual(self.client.post(self.remove_url).status_code, 404)
        self.assertEqual(self.values(), before)

    def test_cart_query_parameter_cannot_select_another_users_cart(self):
        other_item = self.make_item(actor=self.other, quantity=1)
        response = self.client.get(self.detail_url, {"cart_id": other_item.cart_id, "user_id": self.other.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["snapshot"].cart_id, self.cart.pk)
        self.assertEqual(response.context["snapshot"].items[0].item_id, self.item.pk)
        self.assertEqual(response.context["snapshot"].items[0].public_id, self.item.public_id)

    def test_no_public_cart_id_endpoint(self):
        with self.assertRaises(NoReverseMatch):
            reverse("cart:detail_by_id", args=[self.cart.pk])
        with self.assertRaises(Resolver404):
            resolve(f"/cart/{self.cart.pk}/")
        self.assertEqual(self.client.get(f"/cart/{self.cart.pk}/").status_code, 404)

    def test_bad_or_missing_ids_return_404(self):
        before = self.values()
        sample = uuid4()
        for value in ("0", "-1", "01", "abc", "1.0", "9223372036854775808", "9" * 100, "' OR '1'='1", "999999"):
            with self.subTest(value=value):
                self.assertEqual(self.client.post(self.add_url, {"product_id": value, "quantity": "1"}).status_code, 404)
                self.assertEqual(self.client.post(reverse("cart:update", args=[value]), {"quantity": "1"}).status_code, 404)
                self.assertEqual(self.client.post(reverse("cart:remove", args=[value])).status_code, 404)
        for bad_uuid in (
            str(self.item.pk),
            str(sample).upper(),
            sample.hex,
            "00000000-0000-1000-8000-000000000000",
            "00000000-0000-0000-0000-000000000000",
            str(uuid4()),
        ):
            with self.subTest(bad_uuid=bad_uuid):
                self.assertEqual(self.client.post(reverse("cart:update", args=[bad_uuid]), {"quantity": "1"}).status_code, 404)
                self.assertEqual(self.client.post(reverse("cart:remove", args=[bad_uuid])).status_code, 404)
        self.assertEqual(self.client.post(self.add_url, {"quantity": "1"}).status_code, 404)
        self.assertEqual(self.values(), before)

    def test_anonymous_valid_requests_redirect_to_login(self):
        before = self.values()
        authenticated = Client(enforce_csrf_checks=True)
        authenticated.force_login(self.owner)
        authenticated.get(self.detail_url)
        token = authenticated.cookies["csrftoken"].value
        client = Client(enforce_csrf_checks=True)
        client.cookies["csrftoken"] = token
        self.assertEqual(client.get(self.detail_url).status_code, 302)
        for url, data in (
            (self.add_url, {"product_id": self.product.pk, "quantity": "1"}),
            (self.update_url, {"quantity": "1"}), (self.remove_url, {}),
        ):
            response = client.post(url, {**data, "csrfmiddlewaretoken": token})
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response["Location"].startswith("/accounts/login/?next="))
        self.assertEqual(self.values(), before)

    def test_wrong_methods_never_mutate(self):
        before = self.values()
        for url in (self.add_url, self.update_url, self.remove_url):
            self.assertEqual(self.client.get(url).status_code, 405)
            for method in ("put", "patch", "delete"):
                self.assertEqual(getattr(self.client, method)(url).status_code, 405)
        self.assertEqual(self.client.post(self.detail_url).status_code, 405)
        self.assertEqual(self.values(), before)

    def test_csrf_missing_wrong_and_valid_tokens(self):
        before = self.values()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        client.get(self.detail_url)
        token = client.cookies["csrftoken"].value
        for url, data in (
            (self.add_url, {"product_id": self.product.pk, "quantity": "1"}),
            (self.update_url, {"quantity": "1"}), (self.remove_url, {}),
        ):
            self.assertEqual(client.post(url, data).status_code, 403)
            self.assertEqual(client.post(url, {**data, "csrfmiddlewaretoken": "x" * 32}).status_code, 403)
            self.assertEqual(self.values(), before)
        self.assertEqual(client.post(self.update_url, {"quantity": "2", "csrfmiddlewaretoken": token}).status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 2)

    def test_client_prices_totals_owners_and_product_replacement_are_ignored(self):
        other_item = self.make_item(actor=self.other, quantity=2)
        before_other = CartItem.objects.values().get(pk=other_item.pk)
        data = {
            "quantity": "2", "price": "0", "total": "-1", "unit_price": "NaN",
            "user_id": self.other.pk, "cart_id": other_item.cart_id, "product_id": "999999",
        }
        self.assertEqual(self.client.post(self.update_url, data).status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual((self.item.cart_id, self.item.product_id, self.item.quantity), (self.cart.pk, self.product.pk, 2))
        data["product_id"] = self.product.pk
        self.assertEqual(self.client.post(self.add_url, data).status_code, 302)
        snapshot = services.get_cart_snapshot(actor=self.owner)
        self.assertEqual(snapshot.items[0].quantity, 4)
        self.assertEqual(snapshot.total, Decimal("260000.00"))
        self.assertEqual(CartItem.objects.values().get(pk=other_item.pk), before_other)

    def test_inactive_and_short_stock_lines_render_without_mutation(self):
        Product.objects.filter(pk=self.product.pk).update(is_active=False, stock=0)
        before = self.values()
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Xoài")
        self.assertContains(response, "inactive")
        self.assertContains(response, "insufficient_stock")
        self.assertEqual(self.values(), before)

    def test_product_html_is_escaped(self):
        payload = "<script>alert(1)</script>"
        Product.objects.filter(pk=self.product.pk).update(name=payload)
        response = self.client.get(self.detail_url)
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(response, payload)

    def test_disabled_account_cannot_mutate(self):
        before = self.values()
        type(self.owner).objects.filter(pk=self.owner.pk).update(is_active=False)
        self.assertEqual(self.client.post(self.update_url, {"quantity": "1"}).status_code, 302)
        self.assertEqual(self.values(), before)

    def test_lock_conflict_returns_409_without_rendering_another_snapshot(self):
        before = self.values()
        for method, url, data in (
            ("add_item", self.add_url, {"product_id": self.product.pk, "quantity": "1"}),
            ("set_quantity", self.update_url, {"quantity": "1"}),
            ("remove_item", self.remove_url, {}),
        ):
            with mock.patch(f"cart.services.{method}", side_effect=services.CartBusyError("Vui lòng thử lại.")):
                with mock.patch("cart.services.get_cart_snapshot") as snapshot:
                    self.assertEqual(self.client.post(url, data).status_code, 409)
                    snapshot.assert_not_called()
        self.assertEqual(self.values(), before)

    def test_unknown_database_error_is_not_converted_to_success(self):
        with mock.patch("cart.services.add_item", side_effect=OperationalError("unexpected")):
            with self.assertRaises(OperationalError):
                self.client.post(self.add_url, {"product_id": self.product.pk, "quantity": "1"})
