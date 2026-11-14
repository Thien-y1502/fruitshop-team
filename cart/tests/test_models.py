"""DR-06/DR-11 and independent-runner failure behavior."""
import io
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import SimpleTestCase
from django.test.runner import DiscoverRunner

from cart.forms import QuantityForm
from cart.models import Cart, CartItem
from cart.testing.runner import CartTestResult, CartTestRunner
from cart.tests import CartTestCase
from cart.validators import MAX_ID, parse_object_id, parse_quantity


class CartModelTests(CartTestCase):
    def test_no_cart_is_created_by_user_or_product_creation(self):
        self.assertEqual(Cart.objects.count(), 0)

    def test_models_defaults_relations_and_timestamps(self):
        cart = Cart.objects.create(user=self.owner)
        item = CartItem(cart=cart, product=self.product)
        item.full_clean()
        item.save()
        self.assertEqual(item.quantity, 1)
        self.assertEqual(list(self.owner.carts.all()), [cart])
        self.assertEqual(list(cart.items.all()), [item])
        self.assertEqual(list(self.product.cart_items.all()), [item])
        for obj in (cart, item):
            self.assertIsNotNone(obj.created_at)
            self.assertIsNotNone(obj.updated_at)
            self.assertNotIn(self.owner.username, str(obj))

    def test_quantity_boundaries_validate(self):
        cart = Cart.objects.create(user=self.owner)
        for value in (1, 100, "1", "100"):
            with self.subTest(quantity=value):
                item = CartItem(cart=cart, product=self.product, quantity=value)
                item.full_clean()
                self.assertEqual(item.quantity, int(value))

    def test_bad_quantity_is_rejected_before_coercion(self):
        cart = Cart.objects.create(user=self.owner)
        for value in (-1, 0, 101, 1.5, 1.0, Decimal("1.5"), True, False, None, "1.0", " 1", "01", "abc"):
            with self.subTest(quantity=value), self.assertRaises(ValidationError) as caught:
                CartItem(cart=cart, product=self.product, quantity=value).full_clean()
            self.assertIn("quantity", caught.exception.message_dict)

    def test_excluded_quantity_follows_django_contract(self):
        cart = Cart.objects.create(user=self.owner)
        CartItem(cart=cart, product=self.product, quantity=1.5).full_clean(exclude={"quantity"})

    def test_cart_and_item_uniqueness_is_validated(self):
        item = self.make_item()
        with self.assertRaises(ValidationError):
            Cart(user=self.owner).full_clean()
        with self.assertRaises(ValidationError):
            CartItem(cart=item.cart, product=self.product).full_clean()

    def test_model_validation_does_not_claim_cross_table_stock_enforcement(self):
        self.product.stock = 0
        self.product.is_active = False
        self.product.save()
        cart = Cart.objects.create(user=self.owner)
        CartItem(cart=cart, product=self.product, quantity=100).full_clean()


class CartValidationTests(SimpleTestCase):
    def test_valid_object_id_boundaries(self):
        for value in (1, MAX_ID, "1", str(MAX_ID)):
            self.assertEqual(parse_object_id(value), int(value))

    def test_invalid_ids_and_overflow(self):
        for value in (0, -1, MAX_ID + 1, str(MAX_ID + 1), "9" * 10000, None, True, 1.0,
                      "1.0", "1e1", "+1", "01", " 1", "1 ", "１", "١", "1\n", "' OR '1'='1"):
            with self.subTest(value=str(value)[:30]), self.assertRaises(ValidationError):
                parse_object_id(value)

    def test_quantity_parser_and_form_share_strict_rules(self):
        for value in (1, 100, "1", "100"):
            self.assertEqual(parse_quantity(value), int(value))
            form = QuantityForm({"quantity": value})
            self.assertTrue(form.is_valid(), form.errors)
        for value in (None, "", 0, -1, 101, True, False, 1.5, 1.0, Decimal("1"),
                      "1.0", "1e1", "+1", "01", " 1", "1 ", "１", "NaN", "Infinity"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    parse_quantity(value)
                self.assertFalse(QuantityForm({"quantity": value}).is_valid())
        self.assertFalse(QuantityForm({}).is_valid())


class CartRunnerTests(SimpleTestCase):
    def complete_suite(self, *, concurrency=False):
        modules = set(CartTestRunner.required_modules)
        if concurrency:
            modules.add("cart.mysql_tests.concurrency")
        return unittest.TestSuite([
            type("Probe", (unittest.TestCase,), {"__module__": module, "runTest": lambda self: None})()
            for module in modules
        ])

    def test_missing_apps_fail_instead_of_skip(self):
        with mock.patch("cart.testing.runner.apps.is_installed", return_value=False):
            with self.assertRaises(ImproperlyConfigured):
                CartTestRunner(verbosity=0).build_suite(["cart.tests"])

    def test_empty_or_incomplete_suite_is_rejected(self):
        for suite in (unittest.TestSuite(), unittest.TestSuite([unittest.FunctionTestCase(lambda: None)])):
            with self.subTest(count=suite.countTestCases()):
                with mock.patch.object(DiscoverRunner, "build_suite", return_value=suite):
                    with self.assertRaises(ImproperlyConfigured):
                        CartTestRunner(verbosity=0).build_suite(["cart.tests"])

    def test_skip_and_expected_failure_make_runner_fail(self):
        runner = CartTestRunner(verbosity=0)
        for outcome in ("skip", "xfail"):
            result = CartTestResult(io.StringIO(), False, 0)
            case = unittest.FunctionTestCase(lambda: None)
            result.startTest(case)
            if outcome == "skip":
                result.addSkip(case, "not accepted")
            else:
                result.addExpectedFailure(case, (AssertionError, AssertionError("xfail"), None))
            with mock.patch.object(runner, "log"):
                self.assertGreater(runner.suite_result(None, result), 0)

    def test_mysql_suite_must_include_real_concurrency_module(self):
        with mock.patch("cart.testing.runner.connection", SimpleNamespace(vendor="mysql")):
            with mock.patch.object(DiscoverRunner, "build_suite", return_value=self.complete_suite()):
                with self.assertRaises(ImproperlyConfigured):
                    CartTestRunner(verbosity=0).build_suite(["cart.tests"])
            suite = self.complete_suite(concurrency=True)
            with mock.patch.object(DiscoverRunner, "build_suite", return_value=suite):
                self.assertIs(CartTestRunner(verbosity=0).build_suite(["cart.tests"]), suite)

    def test_concurrency_module_cannot_be_counted_under_sqlite(self):
        with mock.patch("cart.testing.runner.connection", SimpleNamespace(vendor="sqlite")):
            with mock.patch.object(DiscoverRunner, "build_suite", return_value=self.complete_suite(concurrency=True)):
                with self.assertRaises(ImproperlyConfigured):
                    CartTestRunner(verbosity=0).build_suite(["cart.tests"])

    def test_discovery_errors_are_exposed_not_skipped(self):
        runner = CartTestRunner(verbosity=0)
        runner.test_loader = SimpleNamespace(errors=["ImportError: guard probe"])
        with mock.patch.object(DiscoverRunner, "build_suite", return_value=self.complete_suite()):
            with self.assertRaisesMessage(ImproperlyConfigured, "ImportError: guard probe"):
                runner.build_suite(["cart.tests"])

    def test_success_count_is_reported(self):
        result = CartTestResult(io.StringIO(), False, 0)
        case = unittest.FunctionTestCase(lambda: None)
        result.startTest(case)
        result.addSuccess(case)
        runner = CartTestRunner(verbosity=0)
        with mock.patch.object(runner, "log") as log:
            self.assertEqual(runner.suite_result(None, result), 0)
        self.assertIn("RUN=1 PASS=1 FAIL=0 ERROR=0 SKIP=0", log.call_args.args[0])
