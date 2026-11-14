import io
import unittest
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase
from django.test.runner import DiscoverRunner

from dbsec.privileges import runtime_grants
from orders.testing.lifecycle_runner import OrdersTestRunner
from orders.testing.runner import CheckoutTestResult


class LifecycleRunnerTests(SimpleTestCase):
    def setUp(self):
        self.runner = OrdersTestRunner(verbosity=0)

    def fixture_suite(self):
        suite = unittest.TestSuite()
        for name in self.runner.required_modules:
            case = type("Probe", (unittest.TestCase,), {"__module__": name, "runTest": lambda self: None})
            suite.addTest(case())
        return suite

    def test_empty_or_missing_module_is_fatal(self):
        suites = (unittest.TestSuite(), unittest.TestSuite(list(self.fixture_suite())[1:]))
        for suite in suites:
            with mock.patch.object(DiscoverRunner, "build_suite", return_value=suite), self.assertRaises(ImproperlyConfigured):
                self.runner.build_suite()

    def test_loader_import_error_is_fatal(self):
        loader = unittest.TestLoader()
        loader.errors.append("injected broken import")
        with mock.patch.object(self.runner, "test_loader", loader), mock.patch.object(DiscoverRunner, "build_suite", return_value=self.fixture_suite()):
            with self.assertRaisesMessage(ImproperlyConfigured, "discovery failed"):
                self.runner.build_suite()

    def test_real_complete_suite_passes_discovery(self):
        with mock.patch.object(DiscoverRunner, "build_suite", return_value=self.fixture_suite()):
            self.assertEqual(self.runner.build_suite().countTestCases(), 8)

    def test_concurrency_on_sqlite_is_fatal_and_mysql_requires_it(self):
        suite = self.fixture_suite()
        case = type("Probe", (unittest.TestCase,), {"__module__": "orders.mysql_tests.lifecycle_concurrency", "runTest": lambda self: None})
        suite.addTest(case())
        with mock.patch.object(DiscoverRunner, "build_suite", return_value=suite), self.assertRaisesMessage(ImproperlyConfigured, "never SQLite"):
            self.runner.build_suite()
        with mock.patch("django.db.connection.vendor", "mysql"), mock.patch.object(DiscoverRunner, "build_suite", return_value=self.fixture_suite()), self.assertRaises(ImproperlyConfigured):
            self.runner.build_suite()

    def test_skip_and_expected_failure_make_exit_code_nonzero(self):
        for kind in ("skip", "xfail", "fail", "error", "xpass"):
            result = CheckoutTestResult(io.StringIO(), True, 0)
            test = unittest.FunctionTestCase(lambda: None)
            if kind == "skip":
                result.addSkip(test, "injected")
            elif kind == "xpass":
                result.addUnexpectedSuccess(test)
            else:
                try:
                    raise AssertionError("injected")
                except AssertionError:
                    import sys
                    {"xfail": result.addExpectedFailure, "fail": result.addFailure, "error": result.addError}[kind](test, sys.exc_info())
            self.assertGreater(self.runner.suite_result(unittest.TestSuite(), result), 0, kind)

    def test_checkout_settings_urlconf_and_runner_stay_separate(self):
        from orders.testing import settings as checkout, lifecycle_settings as lifecycle
        self.assertEqual(checkout.TEST_RUNNER, "orders.testing.runner.CheckoutTestRunner")
        self.assertEqual(checkout.ROOT_URLCONF, "orders.testing.urls")
        self.assertNotEqual(checkout.ROOT_URLCONF, lifecycle.ROOT_URLCONF)
        self.assertIsNot(checkout.TEMPLATES, lifecycle.TEMPLATES)

    def test_runtime_policy_remains_append_only_for_orderitems(self):
        grants = runtime_grants(["orders_order", "orders_orderitem", "catalog_product"])
        self.assertEqual(grants["orders_orderitem"], ("SELECT", "INSERT"))
        self.assertNotIn("DELETE", grants["orders_order"])
        self.assertIn("UPDATE", grants["orders_order"])
        for privileges in grants.values():
            self.assertFalse({"GRANT", "ALL", "DROP", "ALTER"} & set(privileges))
