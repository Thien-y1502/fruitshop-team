"""Independent suite contract; never count discovery skips as lifecycle evidence."""
from .runner import CheckoutTestRunner


class OrdersTestRunner(CheckoutTestRunner):
    required_modules = {
        "orders.lifecycle_tests.test_reads", "orders.lifecycle_tests.test_transition",
        "orders.lifecycle_tests.test_cancellation", "orders.lifecycle_tests.test_http",
        "orders.lifecycle_tests.test_admin_integration", "orders.lifecycle_tests.test_audit",
        "orders.lifecycle_tests.test_mysql_settings", "orders.lifecycle_tests.test_runner",
    }

    def build_suite(self, *args, **kwargs):
        # Reuse the proven real-model/discovery/result checks without changing
        # the old runner. MySQL's required module differs for lifecycle tests.
        from django.core.exceptions import ImproperlyConfigured
        from django.db import connection
        from django.test.runner import DiscoverRunner

        suite = DiscoverRunner.build_suite(self, *args, **kwargs)
        modules = set()

        def collect(tests):
            import unittest
            for test in tests:
                if isinstance(test, unittest.TestSuite):
                    collect(test)
                else:
                    modules.add(type(test).__module__)

        collect(suite)
        from django.apps import apps
        from cart.models import Cart, CartItem
        from catalog.models import Product
        from orders.models import Order, OrderItem
        for model in (Cart, CartItem, Product, Order, OrderItem):
            if apps.get_model(model._meta.app_label, model.__name__) is not model:
                raise ImproperlyConfigured("Orders tests require real registered models.")
        if self.test_loader.errors:
            raise ImproperlyConfigured("Orders discovery failed: " + "\n".join(self.test_loader.errors))
        required = set(self.required_modules)
        concurrency = "orders.mysql_tests.lifecycle_concurrency"
        if connection.vendor == "mysql":
            required.add(concurrency)
        elif concurrency in modules:
            raise ImproperlyConfigured("Orders concurrency requires MySQL 8.4, never SQLite.")
        missing = required - modules
        if not suite.countTestCases() or missing:
            raise ImproperlyConfigured("Incomplete Orders suite: " + ", ".join(sorted(missing)))
        return suite

    def suite_result(self, suite, result, **kwargs):
        self.log(
            f"Orders lifecycle: RUN={result.testsRun} PASS={result.passed} FAIL={len(result.failures)} "
            f"ERROR={len(result.errors)} SKIP={len(result.skipped)} "
            f"XFAIL={len(result.expectedFailures)} XPASS={len(result.unexpectedSuccesses)}"
        )
        from django.test.runner import DiscoverRunner
        return DiscoverRunner.suite_result(self, suite, result, **kwargs) + len(result.skipped) + len(result.expectedFailures)
