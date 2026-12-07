"""Application validation, schema/admin contracts and strict suite guards."""
import io
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock
from uuid import UUID, uuid4

from django.contrib import admin
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import SimpleTestCase
from django.test.runner import DiscoverRunner

from mfa.shop_admin import OrderAdmin
from orders.forms import CheckoutForm
from orders.models import Order, OrderItem
from orders.testing.runner import CheckoutTestResult, CheckoutTestRunner
from orders.tests import CheckoutTestCase
from orders.validators import parse_checkout_key, validate_total, validate_unit_price


class OrderModelTests(CheckoutTestCase):
    def test_real_order_item_defaults_relations_and_calculated_total(self):
        order = self.make_order(unit_price=Decimal("65000.00"), quantity=2)
        order.full_clean()
        line = order.items.get()
        line.full_clean()
        self.assertEqual(order.status, "pending")
        self.assertEqual(line.line_total, Decimal("130000.00"))
        self.assertEqual(order.total, line.line_total)
        self.assertEqual(list(self.owner.orders.all()), [order])
        self.assertEqual(list(self.product.order_items.all()), [line])
        self.assertIsNotNone(order.created_at)
        self.assertIsNotNone(line.created_at)
        self.assertNotIn(self.owner.username, str(order))
        self.assertNotIn(self.owner.username, str(line))

    def test_money_boundaries_and_zero_total(self):
        for total in (Decimal("0.00"), Decimal("9999999999.00")):
            Order(user=self.owner, checkout_key=uuid4(), total=total).full_clean()

    def test_invalid_order_totals_and_missing_key_rejected(self):
        for value in (None, Decimal("-1.00"), Decimal("1.50"), Decimal("10000000000.00"), Decimal("NaN"), Decimal("Infinity")):
            with self.subTest(total=value), self.assertRaises(ValidationError):
                Order(user=self.owner, checkout_key=uuid4(), total=value).full_clean()
        with self.assertRaises(ValidationError):
            Order(user=self.owner, total=Decimal("0.00")).full_clean()

    def test_quantity_is_checked_before_integer_coercion(self):
        order = self.make_order()
        original = order.items.get()
        for quantity in (0, -1, 101, 1.5, 1.0, True, False, Decimal("1.5"), "1.0", " 1", None):
            original.quantity = quantity
            with self.subTest(quantity=quantity), self.assertRaises(ValidationError) as caught:
                original.full_clean()
            self.assertIn("quantity", caught.exception.message_dict)

    def test_snapshot_text_validation(self):
        line = self.make_order().items.get()
        for field, value in (
            ("product_name", ""), ("product_name", "   "), ("product_name", "a" * 201),
            ("product_name", "a\x00b"), ("product_slug", ""), ("product_slug", "a" * 161),
            ("product_slug", "ABC"), ("product_slug", "a\x00b"),
        ):
            current = OrderItem.objects.get(pk=line.pk)
            setattr(current, field, value)
            with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                current.full_clean()

    def test_snapshot_text_length_boundaries(self):
        line = self.make_order().items.get()
        line.product_name = "á" * 200
        line.product_slug = "a" * 160
        line.full_clean()

    def test_all_known_status_values_validate_but_unknown_does_not(self):
        for status in Order.Status.values:
            Order(user=self.owner, checkout_key=uuid4(), status=status, total=Decimal("0.00")).full_clean()
        with self.assertRaises(ValidationError):
            Order(user=self.owner, checkout_key=uuid4(), status="other", total=Decimal("0.00")).full_clean()

    def test_models_match_existing_admin_adapter_without_mounting_it(self):
        self.assertIsInstance(admin.site._registry[Order], OrderAdmin)
        self.assertEqual(admin.site.check(None), [])
        adapter = admin.site._registry[Order]
        request = SimpleNamespace(user=self.owner)
        self.assertFalse(adapter.has_add_permission(request))
        self.assertFalse(adapter.has_delete_permission(request))


class CheckoutValidationTests(SimpleTestCase):
    def test_uuid4_parser_and_form(self):
        key = uuid4()
        self.assertEqual(parse_checkout_key(key), key)
        self.assertEqual(parse_checkout_key(str(key)), key)
        form = CheckoutForm({"checkout_key": str(key), "total": "-1", "status": "completed"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data, {"checkout_key": key, "cart_version": ""})

    def test_bad_keys_are_never_replaced(self):
        key = uuid4()
        for value in (None, "", "abc", "a" * 10000, str(key).upper(), key.hex, " " + str(key), True,
                      UUID(int=0), "00000000-0000-1000-8000-000000000000", "' OR '1'='1"):
            with self.subTest(value=str(value)[:40]):
                with self.assertRaises(ValidationError):
                    parse_checkout_key(value)
                self.assertFalse(CheckoutForm({"checkout_key": value}).is_valid())
        self.assertFalse(CheckoutForm({}).is_valid())

    def test_money_requires_finite_non_negative_whole_decimal(self):
        for validator in (validate_total, validate_unit_price):
            for value in (Decimal("0.00"), Decimal("9999999999.00")):
                validator(value)
            for value in (1, 1.0, True, "1.00", Decimal("-1"), Decimal("0.01"), Decimal("10000000000"),
                          Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity")):
                with self.subTest(value=value), self.assertRaises(ValidationError):
                    validator(value)


class CheckoutRunnerTests(SimpleTestCase):
    def suite(self, *, concurrency=False):
        modules = set(CheckoutTestRunner.required_modules)
        if concurrency:
            modules.add("orders.mysql_tests.concurrency")
        return unittest.TestSuite([
            type("Probe", (unittest.TestCase,), {"__module__": module, "runTest": lambda self: None})()
            for module in modules
        ])

    def test_missing_apps_and_empty_or_incomplete_suite_fail(self):
        with mock.patch("orders.testing.runner.apps.is_installed", return_value=False):
            with self.assertRaises(ImproperlyConfigured):
                CheckoutTestRunner(verbosity=0).build_suite(["orders.tests"])
        for suite in (unittest.TestSuite(), unittest.TestSuite([unittest.FunctionTestCase(lambda: None)])):
            with mock.patch.object(DiscoverRunner, "build_suite", return_value=suite):
                with self.assertRaises(ImproperlyConfigured):
                    CheckoutTestRunner(verbosity=0).build_suite(["orders.tests"])

    def test_mysql_requires_concurrency_and_sqlite_refuses_it(self):
        with mock.patch("orders.testing.runner.connection", SimpleNamespace(vendor="mysql")):
            with mock.patch.object(DiscoverRunner, "build_suite", return_value=self.suite()):
                with self.assertRaises(ImproperlyConfigured):
                    CheckoutTestRunner(verbosity=0).build_suite(["orders.tests"])
            suite = self.suite(concurrency=True)
            with mock.patch.object(DiscoverRunner, "build_suite", return_value=suite):
                self.assertIs(CheckoutTestRunner(verbosity=0).build_suite(["orders.tests"]), suite)
        with mock.patch("orders.testing.runner.connection", SimpleNamespace(vendor="sqlite")):
            with mock.patch.object(DiscoverRunner, "build_suite", return_value=self.suite(concurrency=True)):
                with self.assertRaises(ImproperlyConfigured):
                    CheckoutTestRunner(verbosity=0).build_suite(["orders.tests"])

    def test_discovery_errors_are_not_hidden(self):
        runner = CheckoutTestRunner(verbosity=0)
        runner.test_loader = SimpleNamespace(errors=["ImportError: probe"])
        with mock.patch.object(DiscoverRunner, "build_suite", return_value=self.suite()):
            with self.assertRaisesMessage(ImproperlyConfigured, "ImportError: probe"):
                runner.build_suite(["orders.tests"])

    def test_skip_xfail_and_unexpected_success_fail_runner(self):
        runner = CheckoutTestRunner(verbosity=0)
        for outcome in ("skip", "xfail", "xpass"):
            result = CheckoutTestResult(io.StringIO(), False, 0)
            case = unittest.FunctionTestCase(lambda: None)
            result.startTest(case)
            if outcome == "skip":
                result.addSkip(case, "must fail")
            elif outcome == "xfail":
                result.addExpectedFailure(case, (AssertionError, AssertionError("xfail"), None))
            else:
                result.addUnexpectedSuccess(case)
            with mock.patch.object(runner, "log"):
                self.assertGreater(runner.suite_result(None, result), 0)

    def test_success_count_is_reported(self):
        result = CheckoutTestResult(io.StringIO(), False, 0)
        case = unittest.FunctionTestCase(lambda: None)
        result.startTest(case)
        result.addSuccess(case)
        runner = CheckoutTestRunner(verbosity=0)
        with mock.patch.object(runner, "log") as log:
            self.assertEqual(runner.suite_result(None, result), 0)
        self.assertIn("RUN=1 PASS=1 FAIL=0 ERROR=0 SKIP=0", log.call_args.args[0])
