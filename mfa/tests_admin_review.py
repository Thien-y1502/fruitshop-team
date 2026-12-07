"""Review 20/11: admin stock, usernames, read-only orders, VND display, audit, CSP (FR-07, SR-08, SR-16, SR-19)."""
import io
import re
import uuid
from decimal import Decimal
from unittest import mock

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.management import call_command
from django.urls import reverse

from audit.models import AuditEvent
from catalog.models import Category, Product
from catalog.validators import MAX_STOCK
from mfa.shop_admin import ProductAdmin
from mfa.tests import PASSWORD, SECRET, MFATestBase
from orders.models import Order, OrderItem

INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>\s*\S", re.I)
INLINE_STYLE = re.compile(r"<style[\s>]|\sstyle\s*=", re.I)
INLINE_HANDLER = re.compile(r"\son[a-z]+\s*=", re.I)


class AdminReviewBase(MFATestBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.category = Category.objects.create(name="Trái cây", slug="trai-cay")
        cls.product = Product.objects.create(
            category=cls.category, name="Xoài", slug="xoai", price=Decimal("65000.00"), stock=10, is_active=True)
        cls.order = Order.objects.create(user=cls.customer, checkout_key=uuid.uuid4(), total=Decimal("130000.00"))
        OrderItem.objects.create(order=cls.order, product=cls.product, product_name="Xoài", product_slug="xoai",
                                 unit_price=Decimal("65000.00"), quantity=2)

    def product_form(self, **changes):
        data = dict(category=str(self.category.pk), name="Xoài", slug="xoai", price="65000.00",
                    description="", is_active="on", stock_delta="0", _save="Lưu")
        data.update(changes)
        return data


class ProductStockTests(AdminReviewBase):
    def setUp(self):
        super().setUp()
        call_command("set_staff_role", str(self.customer.pk), "inventory", stdout=io.StringIO())
        self.customer.refresh_from_db()
        self.verified_login(user=self.customer)
        self.change_url = reverse("admin:catalog_product_change", args=[self.product.pk])

    def test_saving_a_stale_page_keeps_sales_made_meanwhile(self):
        page = self.client.get(self.change_url)
        self.assertContains(page, 'name="stock_delta"')
        self.assertNotContains(page, 'name="stock"')
        # A checkout sells 3 while the page is open.
        Product.objects.filter(pk=self.product.pk).update(stock=7)
        response = self.client.post(self.change_url, self.product_form(name="Xoài cát", stock="10"))
        self.assertEqual(response.status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual((self.product.name, self.product.stock), ("Xoài cát", 7))

    def test_stock_is_changed_by_delta(self):
        self.client.post(self.change_url, self.product_form(stock_delta="5"))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 15)
        self.client.post(self.change_url, self.product_form(stock_delta="-4"))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 11)

    def test_negative_result_is_refused(self):
        response = self.client.post(self.change_url, self.product_form(stock_delta="-11"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "không thể âm")
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

    def test_excessive_stock_result_is_refused(self):
        Product.objects.filter(pk=self.product.pk).update(stock=MAX_STOCK - 5)
        response = self.client.post(self.change_url, self.product_form(stock_delta="6"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "không thể vượt quá")
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, MAX_STOCK - 5)

    def test_concurrent_stock_increase_respects_max_stock(self):
        Product.objects.filter(pk=self.product.pk).update(stock=MAX_STOCK - 10)
        original_save_model = ProductAdmin.save_model

        def save_model_after_concurrent_update(admin_self, request, obj, form, change):
            # Simulate a concurrent stock increase after ProductChangeForm.is_valid() passed.
            Product.objects.filter(pk=self.product.pk).update(stock=MAX_STOCK - 3)
            return original_save_model(admin_self, request, obj, form, change)

        with mock.patch.object(
            ProductAdmin, "save_model", autospec=True, side_effect=save_model_after_concurrent_update
        ):
            response = self.client.post(self.change_url, self.product_form(stock_delta="5"))

        self.assertEqual(response.status_code, 302)
        queued = list(get_messages(response.wsgi_request))
        self.assertTrue(
            any(m.level == messages.ERROR and "vượt quá" in m.message for m in queued),
            queued,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, MAX_STOCK - 3)

    def test_new_product_still_sets_initial_stock(self):
        response = self.client.post(reverse("admin:catalog_product_add"), dict(
            category=str(self.category.pk), name="Ổi", slug="oi", price="20000", stock="25",
            description="", is_active="on", _save="Lưu"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Product.objects.get(slug="oi").stock, 25)

    def test_price_is_shown_in_vnd(self):
        self.assertContains(self.client.get(reverse("admin:catalog_product_changelist")), "65.000 ₫")


class AdminUsernameTests(AdminReviewBase):
    def setUp(self):
        super().setUp()
        self.verified_login(user=self.superuser)

    def test_admin_cannot_create_lookalike_or_short_username(self):
        for name in ("аdmin", "ab", "nguyễn", "STAFF"):
            with self.subTest(name=name):
                response = self.client.post(reverse("admin:auth_user_add"), {
                    "username": name, "password1": PASSWORD, "password2": PASSWORD, "usable_password": "true",
                    "_save": "Lưu"})
                self.assertEqual(response.status_code, 200)
                self.assertFalse(get_user_model().objects.filter(username=name).exists())

    def test_admin_cannot_rename_to_lookalike(self):
        url = reverse("admin:auth_user_change", args=[self.customer.pk])
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        response = self.client.post(url, {
            "username": "khаch", "is_active": "on", "date_joined_0": "2026-01-01", "date_joined_1": "00:00:00",
            "_save": "Lưu"})
        self.assertEqual(response.status_code, 200)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.username, "customer")


class OrderAdminReviewTests(AdminReviewBase):
    def setUp(self):
        super().setUp()
        call_command("set_staff_role", str(self.customer.pk), "orders", stdout=io.StringIO())
        self.customer.refresh_from_db()
        self.verified_login(user=self.customer)

    def test_order_detail_is_read_only_without_save_button(self):
        response = self.client.get(reverse("admin:orders_order_change", args=[self.order.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="_save"')
        self.assertContains(response, "130.000 ₫")

    def test_list_shows_total_in_vnd_and_actions_still_work(self):
        url = reverse("admin:orders_order_changelist")
        self.assertContains(self.client.get(url), "130.000 ₫")
        response = self.client.post(url, {"action": "confirm_orders", "_selected_action": [self.order.pk]})
        self.assertEqual(response.status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "confirmed")
        event = AuditEvent.objects.get(event="order_confirmed")
        self.assertEqual(event.actor_id, self.customer.pk)
        self.assertIsNotNone(event.ip_address)


class AdminAuditReviewTests(MFATestBase):
    def test_wrong_code_after_right_password_records_account_id(self):
        self.client.post(self.login_url, {"username": "staff", "password": PASSWORD, "code": "000000"},
                         REMOTE_ADDR="192.0.2.77")
        event = AuditEvent.objects.get(event="mfa_code_failed")
        self.assertEqual((event.object_type, event.object_id), ("User", str(self.staff.pk)))
        self.assertIsNone(event.actor)
        self.assertEqual(event.ip_address, "192.0.2.77")

    def test_admin_events_never_store_usernames(self):
        self.do_login()
        self.client.post(reverse("admin:logout"))
        self.client.post(self.login_url, {"username": "My-Secret-Pass!2024", "password": "x", "code": "1"})
        for event in AuditEvent.objects.all():
            self.assertNotIn("staff", event.subject_hmac)
            self.assertNotIn("My-Secret-Pass", str(event.__dict__))


class AdminCSPRegressionTests(AdminReviewBase):
    """SR-16: real CSP (not report-only) and no inline script/style on every admin page."""

    def test_admin_pages_have_enforced_csp_and_no_inline_code(self):
        self.verified_login(user=self.superuser)
        urls = [
            reverse("admin:index"),
            reverse("admin:auth_user_changelist"),
            reverse("admin:auth_user_add"),
            reverse("admin:auth_user_change", args=[self.customer.pk]),
            reverse("admin:auth_user_password_change", args=[self.customer.pk]),
            reverse("admin:catalog_category_changelist"),
            reverse("admin:catalog_category_add"),
            reverse("admin:catalog_product_changelist"),
            reverse("admin:catalog_product_add"),
            reverse("admin:catalog_product_change", args=[self.product.pk]),
            reverse("admin:catalog_product_delete", args=[self.product.pk]),
            reverse("admin:catalog_product_history", args=[self.product.pk]),
            reverse("admin:orders_order_changelist"),
            reverse("admin:orders_order_change", args=[self.order.pk]),
            reverse("admin:password_change"),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                policy = response.headers.get("Content-Security-Policy", "")
                self.assertIn("default-src", policy)
                self.assertNotIn("Content-Security-Policy-Report-Only", response.headers)
                self.assertNotIn("unsafe-inline", policy)
                self.assertNotIn("unsafe-eval", policy)
                html = response.content.decode()
                self.assertIsNone(INLINE_SCRIPT.search(html))
                self.assertIsNone(INLINE_STYLE.search(html))
                self.assertIsNone(INLINE_HANDLER.search(html))

    def test_mfa_login_page_has_enforced_csp(self):
        response = self.client.get(self.login_url)
        self.assertIn("default-src", response.headers.get("Content-Security-Policy", ""))
        self.assertNotIn(SECRET, response.content.decode())
