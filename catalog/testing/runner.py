"""Fail closed when the independent Catalog suite is empty or incomplete."""
import unittest

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.test.runner import DiscoverRunner


class CatalogTestResult(unittest.TextTestResult):
    passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1


class CatalogTestRunner(DiscoverRunner):
    required_modules = {
        "catalog.tests.test_models",
        "catalog.tests.test_mysql_settings",
        "catalog.tests.test_constraints",
        "catalog.tests.test_seed",
        "catalog.tests.test_admin_integration",
    }

    def build_suite(self, *args, **kwargs):
        if not apps.is_installed("catalog"):
            raise ImproperlyConfigured("Catalog must be installed for the independent test suite.")
        from catalog.models import Category, Product

        if apps.get_model("catalog", "Category") is not Category or apps.get_model("catalog", "Product") is not Product:
            raise ImproperlyConfigured("Catalog tests must use the real registered models.")
        suite = super().build_suite(*args, **kwargs)
        if self.test_loader.errors:
            raise ImproperlyConfigured("Catalog test discovery failed:\n" + "\n".join(self.test_loader.errors))
        modules = set()

        def collect(tests):
            for test in tests:
                if isinstance(test, unittest.TestSuite):
                    collect(test)
                else:
                    modules.add(type(test).__module__)

        collect(suite)
        missing = self.required_modules - modules
        if not suite.countTestCases() or missing:
            raise ImproperlyConfigured("Incomplete Catalog suite; missing modules: " + ", ".join(sorted(missing)))
        return suite

    def get_resultclass(self):
        return CatalogTestResult

    def suite_result(self, suite, result, **kwargs):
        self.log(
            f"Catalog: RUN={result.testsRun} PASS={result.passed} "
            f"FAIL={len(result.failures)} ERROR={len(result.errors)} "
            f"SKIP={len(result.skipped)} XFAIL={len(result.expectedFailures)} "
            f"XPASS={len(result.unexpectedSuccesses)}"
        )
        return (
            super().suite_result(suite, result, **kwargs)
            + len(result.skipped) + len(result.expectedFailures)
        )
