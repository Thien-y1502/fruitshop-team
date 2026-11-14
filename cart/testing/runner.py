"""Explicit complete-suite runner: empty, skipped or incomplete is a failure."""
import unittest

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test.runner import DiscoverRunner


class CartTestResult(unittest.TextTestResult):
    passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1


class CartTestRunner(DiscoverRunner):
    required_modules = {
        "cart.tests.test_models", "cart.tests.test_constraints", "cart.tests.test_services",
        "cart.tests.test_views", "cart.tests.test_mysql_settings",
    }

    def build_suite(self, *args, **kwargs):
        if not all(apps.is_installed(label) for label in ("catalog", "cart")):
            raise ImproperlyConfigured("The independent Cart suite requires real Catalog and Cart apps.")
        from catalog.models import Product
        from cart.models import Cart, CartItem

        for label, name, model in (("catalog", "Product", Product), ("cart", "Cart", Cart), ("cart", "CartItem", CartItem)):
            if apps.get_model(label, name) is not model:
                raise ImproperlyConfigured("Cart tests must use the real registered models.")
        suite = super().build_suite(*args, **kwargs)
        if self.test_loader.errors:
            raise ImproperlyConfigured("Cart test discovery failed:\n" + "\n".join(self.test_loader.errors))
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
            required.add("cart.mysql_tests.concurrency")
        elif "cart.mysql_tests.concurrency" in modules:
            raise ImproperlyConfigured("Concurrency tests require MySQL 8.4, never SQLite.")
        missing = required - modules
        if not suite.countTestCases() or missing:
            raise ImproperlyConfigured("Incomplete Cart suite; missing modules: " + ", ".join(sorted(missing)))
        return suite

    def get_resultclass(self):
        return CartTestResult

    def suite_result(self, suite, result, **kwargs):
        self.log(
            f"Cart: RUN={result.testsRun} PASS={result.passed} FAIL={len(result.failures)} "
            f"ERROR={len(result.errors)} SKIP={len(result.skipped)} "
            f"XFAIL={len(result.expectedFailures)} XPASS={len(result.unexpectedSuccesses)}"
        )
        return super().suite_result(suite, result, **kwargs) + len(result.skipped) + len(result.expectedFailures)
