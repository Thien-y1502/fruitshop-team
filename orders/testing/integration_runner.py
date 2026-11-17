"""Explicit acceptance suites: missing apps/routes/templates are errors, not skips."""
import unittest

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.template.loader import get_template
from django.test.runner import DiscoverRunner
from django.urls import reverse

from .runner import CheckoutTestResult


class AuditIntegrationRunner(DiscoverRunner):
    required_module = "orders.testing.audit_integration"

    def build_suite(self, *args, **kwargs):
        missing = {label for label in ("catalog", "cart", "orders", "audit") if not apps.is_installed(label)}
        if missing:
            raise ImproperlyConfigured("TV4 integration required: install " + ", ".join(sorted(missing)))
        suite = super().build_suite(*args, **kwargs)
        def flatten(group):
            for test in group:
                if isinstance(test, unittest.TestSuite):
                    yield from flatten(test)
                else:
                    yield test
        tests = list(flatten(suite))
        if self.test_loader.errors or not tests or not any(type(t).__module__ == self.required_module for t in tests):
            raise ImproperlyConfigured("Acceptance suite is empty, incomplete or has import errors")
        return suite

    def get_resultclass(self):
        return CheckoutTestResult

    def suite_result(self, suite, result, **kwargs):
        self.log(f"Acceptance: RUN={result.testsRun} PASS={result.passed} FAIL={len(result.failures)} "
                 f"ERROR={len(result.errors)} SKIP={len(result.skipped)}")
        return super().suite_result(suite, result, **kwargs) + len(result.skipped) + len(result.expectedFailures)


class SharedIntegrationRunner(AuditIntegrationRunner):
    required_module = "orders.testing.shared_integration"

    def build_suite(self, *args, **kwargs):
        if any(not apps.is_installed(label) for label in ("catalog", "cart", "orders", "audit")):
            raise ImproperlyConfigured("Shared acceptance is BLOCKED until TV4 registers the real apps")
        for name in ("home", "cart:detail", "checkout:review", "orders:list", "admin:index"):
            reverse(name)
        for name in ("cart/detail.html", "orders/list.html", "orders/detail.html", "orders/error.html",
                     "orders/checkout_review.html", "orders/checkout_receipt.html"):
            get_template(name)
        return super().build_suite(*args, **kwargs)
