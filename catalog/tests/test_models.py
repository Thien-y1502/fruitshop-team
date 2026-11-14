"""FR-01/DR-06/DR-11: application validation and lifecycle contracts."""
import io
import unittest
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import SimpleTestCase, TestCase
from django.test.runner import DiscoverRunner

from catalog.models import Category, Product
from catalog.testing.runner import CatalogTestResult, CatalogTestRunner
from catalog.validators import MAX_PRICE, MAX_STOCK


class CatalogModelTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Trái cây", slug="trai-cay")

    def product(self, **changes):
        values = dict(category=self.category, name="Xoài", slug="xoai", price=Decimal("65000.00"))
        values.update(changes)
        return Product(**values)

    def assert_invalid(self, obj, field):
        with self.assertRaises(ValidationError) as caught:
            obj.full_clean()
        self.assertIn(field, caught.exception.message_dict)

    def test_valid_models_round_trip(self):
        product = self.product()
        product.full_clean()
        product.save()
        product.refresh_from_db()
        self.assertEqual(product.category, self.category)
        self.assertEqual(product.price, Decimal("65000.00"))
        self.assertIsInstance(product.price, Decimal)
        self.assertEqual(str(product), "Xoài")
        self.assertEqual(str(self.category), "Trái cây")
        self.assertEqual(list(self.category.products.all()), [product])

    def test_safe_product_defaults(self):
        product = self.product()
        self.assertEqual(product.stock, 0)
        self.assertIs(product.is_active, False)
        self.assertEqual(product.description, "")
        self.assertIsNone(Product(category=self.category, name="A", slug="a").price)

    def test_vietnamese_names_at_length_boundaries(self):
        Category(name="á" * 100, slug="danh-muc").full_clean()
        self.product(name="á" * 200).full_clean()

    def test_names_are_trimmed(self):
        category = Category(name="  Danh mục  ", slug="danh-muc")
        category.full_clean()
        self.assertEqual(category.name, "Danh mục")
        product = self.product(name="  Xoài  ")
        product.full_clean()
        self.assertEqual(product.name, "Xoài")

    def test_missing_empty_and_whitespace_names_rejected(self):
        for value in (None, "", " \t\n "):
            for obj in (Category(name=value, slug="a"), self.product(name=value)):
                with self.subTest(model=type(obj).__name__, value=value):
                    self.assert_invalid(obj, "name")

    def test_overlong_names_rejected(self):
        self.assert_invalid(Category(name="a" * 101, slug="a"), "name")
        self.assert_invalid(self.product(name="a" * 201), "name")

    def test_description_boundaries(self):
        for value in ("", "á" * 2000):
            self.product(description=value).full_clean()
        self.assert_invalid(self.product(description="a" * 2001), "description")

    def test_slug_boundaries(self):
        Category(name="A", slug="a" * 100).full_clean()
        self.product(slug="a" * 160).full_clean()
        self.product(slug="xoai-cat-123").full_clean()

    def test_invalid_slugs_rejected(self):
        for value in ("", "A", "trái-cây", "a b", "-a", "a-", "a--b", "a_b", "a\n", "a/../b"):
            for obj in (Category(name="A", slug=value), self.product(slug=value)):
                with self.subTest(model=type(obj).__name__, value=value):
                    self.assert_invalid(obj, "slug")
        self.assert_invalid(Category(name="A", slug="a" * 101), "slug")
        self.assert_invalid(self.product(slug="a" * 161), "slug")

    def test_duplicate_slug_validation(self):
        self.assert_invalid(Category(name="Khác", slug=self.category.slug), "slug")
        self.product().save()
        self.assert_invalid(self.product(name="Khác"), "slug")

    def test_duplicate_names_and_cross_model_slugs_allowed(self):
        Category(name=self.category.name, slug="khac").full_clean()
        self.product(slug=self.category.slug).full_clean()
        self.product().save()
        self.product(slug="xoai-khac").full_clean()

    def test_whole_vnd_boundaries(self):
        for value in (Decimal("0.00"), Decimal("65000.00"), MAX_PRICE):
            with self.subTest(price=value):
                product = self.product(price=value)
                product.full_clean()
                product.save()
                product.refresh_from_db()
                self.assertEqual(product.price, value)
                product.delete()

    def test_missing_negative_and_overflow_prices_rejected(self):
        for value in (None, Decimal("-1.00"), Decimal("9999999999.01"), Decimal("10000000000.00")):
            with self.subTest(price=value):
                self.assert_invalid(self.product(price=value), "price")

    def test_fractional_and_excess_precision_prices_rejected_without_rounding(self):
        for value in (Decimal("0.01"), Decimal("65000.50"), Decimal("0.001"), Decimal("1.000")):
            with self.subTest(price=value):
                product = self.product(price=value)
                self.assert_invalid(product, "price")
                self.assertEqual(product.price, value)

    def test_non_numeric_and_non_finite_prices_rejected(self):
        for value in ("abc", Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")):
            with self.subTest(price=value):
                self.assert_invalid(self.product(price=value), "price")

    def test_stock_boundaries_and_integer_text(self):
        for value in (0, 1, 101, MAX_STOCK, "123"):
            with self.subTest(stock=value):
                product = self.product(stock=value)
                product.full_clean()
                self.assertEqual(product.stock, int(value))

    def test_invalid_stock_is_not_silently_coerced(self):
        for value in (-1, MAX_STOCK + 1, 1.5, 1.0, Decimal("1.5"), True, False, None, "1.5", "abc"):
            with self.subTest(stock=value):
                self.assert_invalid(self.product(stock=value), "stock")

    def test_excluded_fields_follow_django_validation_contract(self):
        self.product(stock=1.5).full_clean(exclude={"stock"})

    def test_active_queryset_does_not_filter_by_stock(self):
        active = self.product(stock=0, is_active=True)
        active.save()
        inactive = self.product(slug="ngung-ban", stock=50, is_active=False)
        inactive.save()
        self.assertEqual(list(Product.objects.active()), [active])
        self.assertEqual(Product.objects.get(pk=inactive.pk), inactive)
        self.assertEqual(Product._base_manager.get(pk=inactive.pk), inactive)
        self.assertEqual(self.category.products.count(), 2)

    def test_rename_does_not_change_slug(self):
        product = self.product()
        product.save()
        product.name = "Xoài đổi tên"
        product.full_clean()
        product.save()
        product.refresh_from_db()
        self.assertEqual(product.slug, "xoai")

    def test_timestamps_and_deactivation_preserve_identity(self):
        product = self.product(is_active=True)
        product.save()
        created = product.created_at
        updated = product.updated_at
        product.is_active = False
        product.save()
        product.refresh_from_db()
        self.assertEqual(product.created_at, created)
        self.assertGreaterEqual(product.updated_at, updated)
        self.assertEqual(Product.objects.count(), 1)
        self.assertIsNotNone(self.category.created_at)
        self.assertIsNotNone(self.category.updated_at)

    def test_nul_characters_rejected(self):
        for obj, field in (
            (Category(name="a\x00b", slug="a"), "name"),
            (Category(name="A", slug="a\x00b"), "slug"),
            (self.product(name="a\x00b"), "name"),
            (self.product(slug="a\x00b"), "slug"),
            (self.product(description="a\x00b"), "description"),
        ):
            with self.subTest(model=type(obj).__name__, field=field):
                self.assert_invalid(obj, field)


class CatalogRunnerTests(SimpleTestCase):
    def test_missing_app_fails_instead_of_skipping_independent_suite(self):
        with mock.patch("catalog.testing.runner.apps.is_installed", return_value=False):
            with self.assertRaises(ImproperlyConfigured):
                CatalogTestRunner(verbosity=0).build_suite(["catalog.tests"])

    def test_empty_suite_is_rejected(self):
        with mock.patch.object(DiscoverRunner, "build_suite", return_value=unittest.TestSuite()):
            with self.assertRaises(ImproperlyConfigured):
                CatalogTestRunner(verbosity=0).build_suite(["catalog.tests"])

    def test_suite_missing_required_modules_is_rejected(self):
        suite = unittest.TestSuite([unittest.FunctionTestCase(lambda: None)])
        with mock.patch.object(DiscoverRunner, "build_suite", return_value=suite):
            with self.assertRaises(ImproperlyConfigured):
                CatalogTestRunner(verbosity=0).build_suite(["catalog.tests"])

    def test_skips_and_expected_failures_make_runner_fail(self):
        runner = CatalogTestRunner(verbosity=0)
        for outcome in ("addSkip", "addExpectedFailure"):
            with self.subTest(outcome=outcome):
                result = CatalogTestResult(io.StringIO(), False, 0)
                case = unittest.FunctionTestCase(lambda: None)
                result.startTest(case)
                if outcome == "addSkip":
                    result.addSkip(case, "must fail")
                else:
                    result.addExpectedFailure(case, (AssertionError, AssertionError("expected"), None))
                with mock.patch.object(runner, "log"):
                    self.assertGreater(runner.suite_result(None, result), 0)

    def test_passing_result_reports_actual_success_count(self):
        result = CatalogTestResult(io.StringIO(), False, 0)
        case = unittest.FunctionTestCase(lambda: None)
        result.startTest(case)
        result.addSuccess(case)
        runner = CatalogTestRunner(verbosity=0)
        with mock.patch.object(runner, "log") as log:
            self.assertEqual(runner.suite_result(None, result), 0)
        self.assertIn("RUN=1 PASS=1 FAIL=0 ERROR=0 SKIP=0", log.call_args.args[0])
