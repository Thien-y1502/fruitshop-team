"""FR-07/SR-01/02/03/12: real models behind TV2's existing secure admin."""
import io
from decimal import Decimal

from django.contrib import admin
from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from catalog.models import Category, Product
from dbsec.privileges import FORBIDDEN, runtime_grants
from mfa.shop_admin import CategoryAdmin, ProductAdmin, register_shop_admin
from mfa.tests import MFATestBase


class CatalogAdminIntegrationTests(MFATestBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.category = Category.objects.create(name="Trái cây", slug="trai-cay")
        cls.product = Product.objects.create(
            category=cls.category, name="Xoài", slug="xoai", price=Decimal("65000.00"), stock=10,
            is_active=True,
        )

    def setUp(self):
        super().setUp()
        self.list_url = reverse("admin:catalog_product_changelist")
        self.add_url = reverse("admin:catalog_product_add")
        self.change_url = reverse("admin:catalog_product_change", args=[self.product.pk])
        self.delete_url = reverse("admin:catalog_product_delete", args=[self.product.pk])

    def grant(self, *codenames):
        permissions = Permission.objects.filter(content_type__app_label="catalog", codename__in=codenames)
        self.assertEqual(permissions.count(), len(codenames))
        self.staff.user_permissions.add(*permissions)

    def inventory_login(self, client=None):
        call_command("set_staff_role", str(self.customer.pk), "inventory", stdout=io.StringIO())
        self.customer.refresh_from_db()
        self.verified_login(user=self.customer, client=client)

    def form_data(self, **changes):
        data = dict(
            category=str(self.category.pk), name="Xoài", slug="xoai", price="65000.00",
            stock="10", description="", is_active="on", _save="Lưu",
        )
        data.update(changes)
        return data

    def test_models_registered_with_existing_tv2_adapters(self):
        self.assertIsInstance(admin.site._registry[Category], CategoryAdmin)
        self.assertIsInstance(admin.site._registry[Product], ProductAdmin)
        self.assertEqual(admin.site.check(None), [])

    def test_anonymous_and_customer_cannot_access_catalog_admin(self):
        self.assertEqual(self.client.get(self.list_url).status_code, 302)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(self.list_url).status_code, 302)
        self.assertEqual(self.client.post(self.change_url, self.form_data(stock="1")).status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

    def test_staff_and_superuser_cannot_bypass_mfa(self):
        for user in (self.staff, self.superuser):
            with self.subTest(user_id=user.pk):
                client = Client()
                client.force_login(user)
                self.assertEqual(client.get(self.list_url).status_code, 302)
                self.assertEqual(client.post(self.change_url, self.form_data(stock="1")).status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

    def test_verified_staff_without_catalog_permissions_is_denied(self):
        self.verified_login()
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.assertEqual(self.client.post(self.change_url, self.form_data()).status_code, 403)

    def test_support_role_cannot_access_catalog(self):
        call_command("set_staff_role", str(self.customer.pk), "support", stdout=io.StringIO())
        self.customer.refresh_from_db()
        self.verified_login(user=self.customer)
        self.assertEqual(self.client.get(self.list_url).status_code, 403)

    def test_orders_group_name_does_not_confer_catalog_permissions(self):
        group = Group.objects.create(name="TV2:orders")
        self.staff.groups.add(group)
        self.verified_login()
        self.assertEqual(self.client.get(self.list_url).status_code, 403)

    def test_view_only_permissions_do_not_allow_mutation(self):
        self.grant("view_product")
        self.verified_login()
        self.assertEqual(self.client.get(self.list_url).status_code, 200)
        self.assertEqual(self.client.get(self.change_url).status_code, 200)
        self.assertEqual(self.client.get(self.add_url).status_code, 403)
        self.assertEqual(self.client.get(self.delete_url).status_code, 403)
        self.assertEqual(self.client.post(self.change_url, self.form_data(stock="1")).status_code, 403)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

    def test_inventory_role_has_exact_catalog_permissions(self):
        self.inventory_login()
        expected = {
            f"catalog.{action}_{model}"
            for action in ("view", "add", "change", "delete")
            for model in ("category", "product")
        }
        self.assertEqual(self.customer.get_all_permissions(), expected)
        self.assertEqual(self.client.get(self.list_url).status_code, 200)

    def test_inventory_can_create_category_and_product(self):
        self.inventory_login()
        response = self.client.post(reverse("admin:catalog_category_add"), {
            "name": "Danh mục mới", "slug": "danh-muc-moi", "_save": "Lưu",
        })
        self.assertEqual(response.status_code, 302)
        category = Category.objects.get(slug="danh-muc-moi")
        response = self.client.post(self.add_url, self.form_data(
            category=str(category.pk), name="Sản phẩm mới", slug="san-pham-moi", price="0.00", stock="101"
        ))
        self.assertEqual(response.status_code, 302)
        product = Product.objects.get(slug="san-pham-moi")
        self.assertEqual(product.price, Decimal("0.00"))
        self.assertEqual(product.stock, 101)
        product.full_clean()

    def test_inventory_can_edit_stock_price_and_deactivate(self):
        self.inventory_login()
        data = self.form_data(name="Xoài mới", price="70000.00", stock_delta="10")
        del data["is_active"]
        response = self.client.post(self.change_url, data)
        self.assertEqual(response.status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual(self.product.price, Decimal("70000.00"))
        self.assertEqual(self.product.stock, 20)
        self.assertFalse(self.product.is_active)
        self.assertEqual(self.product.slug, "xoai")

    def test_admin_preserves_protected_category_and_allows_unreferenced_deletion(self):
        self.inventory_login()
        category_delete = reverse("admin:catalog_category_delete", args=[self.category.pk])
        self.assertEqual(self.client.post(category_delete, {"post": "yes"}).status_code, 200)
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())
        self.assertEqual(self.client.post(self.delete_url, {"post": "yes"}).status_code, 302)
        self.assertFalse(Product.objects.filter(pk=self.product.pk).exists())
        self.assertEqual(self.client.post(category_delete, {"post": "yes"}).status_code, 302)
        self.assertFalse(Category.objects.filter(pk=self.category.pk).exists())

    def test_manager_and_orders_roles_require_actual_orders_permissions(self):
        for role in ("manager", "orders"):
            with self.subTest(role=role):
                if apps.is_installed("orders"):
                    call_command("set_staff_role", str(self.customer.pk), role, stdout=io.StringIO())
                    self.customer.refresh_from_db()
                    self.assertTrue(self.customer.has_perm("orders.change_order"))
                else:
                    with self.assertRaises(CommandError):
                        call_command("set_staff_role", str(self.customer.pk), role, stdout=io.StringIO())
                    self.customer.refresh_from_db()
                    self.assertFalse(self.customer.is_staff)

    def test_invalid_admin_form_does_not_change_database(self):
        self.inventory_login()
        for changes, field in (
            ({"price": "-1.00"}, "price"), ({"price": "1.50"}, "price"),
            ({"price": "0.001"}, "price"), ({"price": "NaN"}, "price"),
            ({"price": "Infinity"}, "price"), ({"price": "10000000000.00"}, "price"),
            ({"stock_delta": "-11"}, "stock_delta"), ({"stock_delta": "2147483648"}, "stock_delta"),
            ({"stock_delta": "1.5"}, "stock_delta"), ({"name": "a" * 201}, "name"),
            ({"slug": "a" * 161}, "slug"), ({"description": "a" * 2001}, "description"),
        ):
            with self.subTest(changes=changes):
                response = self.client.post(self.change_url, self.form_data(**changes))
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["adminform"].form.errors)
        self.product.refresh_from_db()
        self.assertEqual((self.product.price, self.product.stock, self.product.name), (Decimal("65000.00"), 10, "Xoài"))

    def test_post_requires_csrf_and_valid_token_allows_change(self):
        client = Client(enforce_csrf_checks=True)
        self.inventory_login(client=client)
        self.assertEqual(client.get(self.change_url).status_code, 200)
        data = self.form_data(stock_delta="1")
        self.assertEqual(client.post(self.change_url, data).status_code, 403)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)
        data["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
        self.assertEqual(client.post(self.change_url, data).status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 11)

    def test_get_edit_and_delete_confirmation_do_not_mutate(self):
        self.inventory_login()
        before = Product.objects.values().get(pk=self.product.pk)
        self.assertEqual(self.client.get(self.change_url).status_code, 200)
        self.assertEqual(self.client.get(self.delete_url).status_code, 200)
        self.assertEqual(Product.objects.values().get(pk=self.product.pk), before)

    def test_html_payload_is_escaped_in_admin(self):
        payload = "<script>alert(1)</script>"
        Product.objects.filter(pk=self.product.pk).update(name=payload, description=payload)
        self.inventory_login()
        for url in (self.list_url, self.change_url):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
                self.assertNotContains(response, payload)

    def test_admin_search_treats_sql_payload_as_text(self):
        self.inventory_login()
        response = self.client.get(self.list_url, {"q": "' OR '1'='1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["cl"].result_count, 0)
        self.assertEqual(Product.objects.count(), 1)

    def test_repeated_adapter_registration_is_safe(self):
        site = admin.AdminSite()
        for _ in range(2):
            register_shop_admin(site)
            expected = {Category, Product}
            if apps.is_installed("orders"):
                expected.add(apps.get_model("orders", "Order"))
            self.assertEqual(set(site._registry), expected)
            self.assertIsInstance(site._registry[Category], CategoryAdmin)
            self.assertIsInstance(site._registry[Product], ProductAdmin)

    def test_catalog_runtime_policy_is_dml_only(self):
        grants = runtime_grants([Category._meta.db_table, Product._meta.db_table])
        for privileges in grants.values():
            self.assertEqual(privileges, ("SELECT", "INSERT", "UPDATE", "DELETE"))
            self.assertFalse(FORBIDDEN.intersection(privileges))
