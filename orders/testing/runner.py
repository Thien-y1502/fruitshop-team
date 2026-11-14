"""Fail closed on empty/incomplete suites, skipped tests or wrong concurrency backend."""
import unittest

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test.runner import DiscoverRunner


class CheckoutTestResult(unittest.TextTestResult):
    passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1


class CheckoutTestRunner(DiscoverRunner):
    required_modules = {
        "orders.tests.test_models", "orders.tests.test_constraints", "orders.tests.test_checkout",
        "orders.tests.test_idempotency", "orders.tests.test_http", "orders.tests.test_audit",
        "orders.tests.test_mysql_settings",
    }

    def build_suite(self, *args, **kwargs):
        if not all(apps.is_installed(label) for label in ("catalog", "cart", "orders")):
            raise ImproperlyConfigured("Checkout tests require real Catalog, Cart and Orders apps.")
        from catalog.models import Product
        from cart.models import Cart, CartItem
        from orders.models import Order, OrderItem

        for label, name, model in (
            ("catalog", "Product", Product), ("cart", "Cart", Cart), ("cart", "CartItem", CartItem),
            ("orders", "Order", Order), ("orders", "OrderItem", OrderItem),
        ):
            if apps.get_model(label, name) is not model:
                raise ImproperlyConfigured("Checkout tests must use the real registered models.")
        suite = super().build_suite(*args, **kwargs)
        if self.test_loader.errors:
            raise ImproperlyConfigured("Checkout discovery failed:\n" + "\n".join(self.test_loader.errors))
        modules = set()

        def collect(tests):
            for test in tests:
                if isinstance(test, unittest.TestSuite):
                    collect(test)
                else:
                    modules.add(type(test).__module__)

        collect(suite)
        required = set(self.required_modules)
        if connection.vendor == "mysql":
            required.add("orders.mysql_tests.concurrency")
        elif "orders.mysql_tests.concurrency" in modules:
            raise ImproperlyConfigured("Checkout concurrency tests require MySQL 8.4, never SQLite.")
        missing = required - modules
        if not suite.countTestCases() or missing:
            raise ImproperlyConfigured("Incomplete Checkout suite; missing modules: " + ", ".join(sorted(missing)))
        return suite

    def get_resultclass(self):
        return CheckoutTestResult

    def suite_result(self, suite, result, **kwargs):
        self.log(
            f"Checkout: RUN={result.testsRun} PASS={result.passed} FAIL={len(result.failures)} "
            f"ERROR={len(result.errors)} SKIP={len(result.skipped)} "
            f"XFAIL={len(result.expectedFailures)} XPASS={len(result.unexpectedSuccesses)}"
        )
        return super().suite_result(suite, result, **kwargs) + len(result.skipped) + len(result.expectedFailures)
