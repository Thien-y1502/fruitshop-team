"""Only an uninstalled Catalog may skip package discovery under shared settings."""
import unittest

from django.apps import apps


if not apps.is_installed("catalog"):
    raise unittest.SkipTest(
        "Catalog is not installed in shared settings. Run catalog.tests with "
        "--settings=catalog.testing.settings; this skip does not validate Catalog."
    )
