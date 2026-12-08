from unittest import mock
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.test import Client
from django.urls import resolve, reverse

from orders import services
from . import LifecycleTestCase


class OrdersHTTPTests(LifecycleTestCase):
    def setUp(self):
        self.order = self.placed()
        self.client.force_login(self.owner)
        self.detail = reverse("orders:detail", args=[self.order.public_id])
        self.cancel_url = reverse("orders:cancel", args=[self.order.public_id])

    def test_list_detail_head_are_read_only(self):
        before = self.state()
        for url in (reverse("orders:list"), self.detail):
            for method in (self.client.get, self.client.head):
                with self.subTest(url=url, method=method):
                    self.assertEqual(method(url).status_code, 200)
        self.assertEqual(before, self.state())

    def test_foreign_ids_are_404_even_for_staff_and_superuser(self):
        superuser = get_user_model().objects.create_superuser("orders_super", password="irrelevant")
        before = self.state()
        for actor in (self.other, self.staff, superuser):
            self.client.force_login(actor)
            with self.subTest(actor=actor):
                self.assertEqual(self.client.get(self.detail).status_code, 404)
                self.assertEqual(self.client.post(self.cancel_url, {"status": "pending"}).status_code, 404)
                self.assertEqual(self.client.get(reverse("orders:list")).context["page"].paginator.count, 0)
        self.assertEqual(self.state(), before)

    def test_anonymous_redirects_without_mutation(self):
        self.client.logout()
        before = self.state()
        for response in (self.client.get(reverse("orders:list")), self.client.get(self.detail), self.client.post(self.cancel_url)):
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response["Location"].startswith("/accounts/login/?next="))
        self.assertEqual(self.state(), before)

    def test_disabled_user_cannot_use_existing_session(self):
        get_user_model().objects.filter(pk=self.owner.pk).update(is_active=False)
        before = self.state()
        self.assertEqual(self.client.post(self.cancel_url).status_code, 302)
        self.assertEqual(self.state(), before)

    def test_methods_return_405_without_mutation(self):
        before = self.state()
        for method, url in ((self.client.get, self.cancel_url), (self.client.head, self.cancel_url),
                            (self.client.post, self.detail), (self.client.post, reverse("orders:list")),
                            (self.client.put, self.cancel_url), (self.client.delete, self.cancel_url)):
            with self.subTest(method=method, url=url):
                self.assertEqual(method(url).status_code, 405)
        self.assertEqual(self.state(), before)

    def test_csrf_rejects_missing_and_wrong_token_accepts_correct(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        before = self.state()
        self.assertEqual(client.post(self.cancel_url).status_code, 403)
        self.assertEqual(client.post(self.cancel_url, {"csrfmiddlewaretoken": "bad"}).status_code, 403)
        self.assertEqual(self.state(), before)
        response = client.get(self.detail)
        self.assertContains(response, "csrfmiddlewaretoken")
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.post(self.cancel_url, {"csrfmiddlewaretoken": token}).status_code, 303)

    def test_cancel_ignores_all_client_business_fields_and_redirect_target(self):
        response = self.client.post(self.cancel_url, {
            "status": "shipped", "stock": "0", "total": "-999", "user_id": self.other.pk,
            "quantity": "100", "product_name": "fake", "checkout_key": "fake",
            "next": "https://attacker.example/", "redirect": "https://attacker.example/",
        })
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response["Location"], self.detail)
        before = self.state()
        replay = self.client.post(self.cancel_url)
        self.assertEqual(replay.status_code, 303)
        self.assertEqual(replay["Location"], self.detail)
        self.assertEqual(self.state(), before)

    def test_bad_ids_are_404(self):
        before = self.state()
        sample = uuid4()
        for value in (
            "0", "-1", "x", "1.0", "01", "９", "9" * 100, str(2**63), "1'OR'1=1",
            str(self.order.pk), str(sample).upper(), sample.hex,
            "00000000-0000-1000-8000-000000000000", "00000000-0000-0000-0000-000000000000",
        ):
            with self.subTest(value=value):
                self.assertEqual(self.client.get(reverse("orders:detail", args=[value])).status_code, 404)
                self.assertEqual(self.client.post(reverse("orders:cancel", args=[value])).status_code, 404)
        self.assertEqual(self.state(), before)

    def test_list_ignores_foreign_user_sort_and_page_size(self):
        self.make_order(actor=self.other)
        response = self.client.get(reverse("orders:list"), {"user_id": self.other.pk, "page_size": "1000", "sort": "id"})
        self.assertEqual([row.order_id for row in response.context["page"]], [self.order.pk])
        self.assertNotContains(response, str(self.order.checkout_key))
        for page in ("0", "-1", "1.5", "2", "１", "1 OR 1=1", "9" * 100):
            with self.subTest(page=page):
                self.assertEqual(self.client.get(reverse("orders:list"), {"page": page}).status_code, 404)

    def test_snapshot_is_escaped_and_receipt_remains_available(self):
        from catalog.models import Product
        Product.objects.filter(pk=self.second_product.pk).update(name="<script>alert(1)</script>")
        self.make_cart(lines=[(self.second_product, 1)])
        public_id = services.checkout(actor=self.owner, checkout_key=uuid4()).public_id
        for name in ("orders:detail", "checkout:receipt"):
            response = self.client.get(reverse(name, args=[public_id]))
            self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
            self.assertNotContains(response, "<script>")

    def test_status_and_overflow_errors_are_400(self):
        self.transition(self.order)
        self.transition(self.order, "shipped")
        before = self.state()
        self.assertEqual(self.client.post(self.cancel_url).status_code, 400)
        self.assertEqual(self.state(), before)

    def test_busy_and_conflict_are_409_unknown_db_error_503(self):
        for error, expected in ((services.OrderBusyError("busy"), 409),
                                (services.OrderConflictError("changed"), 409),
                                (OperationalError("password=do-not-expose"), 503)):
            before = self.state()
            with self.subTest(expected=expected), mock.patch("orders.services.cancel_order_by_public_id", side_effect=error):
                response = self.client.post(self.cancel_url)
            self.assertEqual(response.status_code, expected)
            self.assertNotContains(response, "do-not-expose", status_code=expected)
            self.assertEqual(self.state(), before)

    def test_lost_response_after_commit_retries_without_duplicate_refund(self):
        real = services.cancel_order_by_public_id
        def lost(**kwargs):
            real(**kwargs)
            raise OperationalError("lost commit acknowledgement")
        with mock.patch("orders.services.cancel_order_by_public_id", side_effect=lost):
            self.assertEqual(self.client.post(self.cancel_url).status_code, 503)
        before = self.state()
        self.assertEqual(self.client.post(self.cancel_url).status_code, 303)
        self.assertEqual(self.state(), before)

    def test_no_staff_endpoint_or_order_edit_and_no_default_admin(self):
        for url in ("/admin/", f"/orders/{self.order.public_id}/transition/", f"/orders/{self.order.public_id}/edit/",
                    f"/orders/{self.order.public_id}/ship/"):
            self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(resolve("/checkout/").view_name, "checkout:review")
        self.assertEqual(resolve("/cart/").view_name, "cart:detail")

    def test_reads_with_database_failure_return_generic_503(self):
        for name, url in (("list_orders", reverse("orders:list")), ("get_receipt_by_public_id", self.detail)):
            with self.subTest(name=name), mock.patch("orders.services." + name, side_effect=OperationalError("secret-driver-detail")):
                response = self.client.get(url)
            self.assertEqual(response.status_code, 503)
            self.assertNotContains(response, "secret-driver-detail", status_code=503)
