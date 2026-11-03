"""FR-08: repeatable, non-destructive seed and atomic failure handling."""
import io
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from catalog.models import Category, Product


class CatalogSeedTests(TestCase):
    def seed(self):
        output = io.StringIO()
        call_command("seed_catalog", stdout=output)
        return output.getvalue()

    def test_seed_creates_exact_demo_data(self):
        output = self.seed()
        self.assertEqual(Category.objects.count(), 2)
        self.assertEqual(Product.objects.count(), 6)
        expected = {
            "chuoi": ("25000.00", 100, "trai-cay-trong-nuoc"),
            "thanh-long": ("35000.00", 80, "trai-cay-trong-nuoc"),
            "xoai": ("65000.00", 60, "trai-cay-trong-nuoc"),
            "tao": ("90000.00", 50, "trai-cay-nhap-khau"),
            "nho": ("120000.00", 40, "trai-cay-nhap-khau"),
            "kiwi": ("110000.00", 30, "trai-cay-nhap-khau"),
        }
        for product in Product.objects.select_related("category"):
            price, stock, category = expected[product.slug]
            self.assertEqual((product.price, product.stock, product.category.slug), (Decimal(price), stock, category))
            self.assertTrue(product.is_active)
            product.full_clean()
        for category in Category.objects.all():
            category.full_clean()
            self.assertEqual(category.products.count(), 3)
        self.assertIn("Category: created=2, kept=0", output)
        self.assertIn("Product: created=6, kept=0", output)

    def test_second_and_third_runs_preserve_every_field_and_identity(self):
        self.seed()
        categories = list(Category.objects.order_by("pk").values())
        products = list(Product.objects.order_by("pk").values())
        for _ in range(2):
            output = self.seed()
            self.assertEqual(list(Category.objects.order_by("pk").values()), categories)
            self.assertEqual(list(Product.objects.order_by("pk").values()), products)
            self.assertIn("Category: created=0, kept=2", output)
            self.assertIn("Product: created=0, kept=6", output)

    def test_staff_changes_are_not_reset(self):
        self.seed()
        product = Product.objects.get(slug="xoai")
        product.name = "Tên đã sửa"
        product.description = "Mô tả đã sửa"
        product.price = Decimal("1.00")
        product.stock = 0
        product.is_active = False
        product.save()
        category = product.category
        category.name = "Danh mục đã sửa"
        category.save()
        before = Product.objects.filter(pk=product.pk).values().get()
        before_category = Category.objects.filter(pk=category.pk).values().get()
        self.seed()
        self.assertEqual(Product.objects.filter(pk=product.pk).values().get(), before)
        self.assertEqual(Category.objects.filter(pk=category.pk).values().get(), before_category)

    def test_unrelated_records_are_untouched(self):
        category = Category.objects.create(name="Riêng", slug="rieng")
        product = Product.objects.create(category=category, name="Riêng", slug="rieng", price=Decimal("0.00"))
        before = Product.objects.filter(pk=product.pk).values().get()
        self.seed()
        self.assertEqual(Product.objects.count(), 7)
        self.assertEqual(Category.objects.count(), 3)
        self.assertEqual(Product.objects.filter(pk=product.pk).values().get(), before)

    def test_only_missing_product_is_recreated(self):
        self.seed()
        Product.objects.get(slug="kiwi").delete()
        before = list(Product.objects.order_by("pk").values())
        output = self.seed()
        self.assertEqual(Product.objects.count(), 6)
        self.assertEqual(list(Product.objects.exclude(slug="kiwi").order_by("pk").values()), before)
        self.assertIn("Product: created=1, kept=5", output)

    def test_partial_initial_data_is_completed(self):
        Category.objects.create(name="Tên giữ lại", slug="trai-cay-trong-nuoc")
        output = self.seed()
        self.assertEqual(Category.objects.count(), 2)
        self.assertEqual(Category.objects.get(slug="trai-cay-trong-nuoc").name, "Tên giữ lại")
        self.assertEqual(Product.objects.count(), 6)
        self.assertIn("Category: created=1, kept=1", output)

    def test_category_collision_rolls_back_new_records(self):
        category = Category.objects.create(name="Khác", slug="khac")
        Product.objects.create(category=category, name="Chuối khác", slug="chuoi", price=Decimal("1.00"))
        with self.assertRaisesMessage(CommandError, "chuoi"):
            self.seed()
        self.assertEqual(Category.objects.count(), 1)
        self.assertEqual(Product.objects.count(), 1)
        self.assertEqual(Product.objects.get(slug="chuoi").category, category)

    def test_validation_failure_mid_seed_rolls_back_every_insert(self):
        original = Product.full_clean

        def fail_second(product, *args, **kwargs):
            if product.slug == "thanh-long":
                raise ValidationError("Dữ liệu không hợp lệ")
            return original(product, *args, **kwargs)

        with mock.patch.object(Product, "full_clean", new=fail_second):
            with self.assertRaises(CommandError):
                self.seed()
        self.assertEqual(Category.objects.count(), 0)
        self.assertEqual(Product.objects.count(), 0)
