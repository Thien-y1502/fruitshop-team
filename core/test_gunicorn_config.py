
import runpy
from pathlib import Path

from django.test import SimpleTestCase


class TV4GunicornConfigTests(SimpleTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        config_path = (
            Path(__file__).resolve().parents[1]
            / "gunicorn.conf.py"
        )

        cls.config = runpy.run_path(str(config_path))

    def test_request_line_limit(self):
        self.assertEqual(
            self.config["limit_request_line"],
            4094,
        )

    def test_request_fields_limit(self):
        self.assertEqual(
            self.config["limit_request_fields"],
            100,
        )

    def test_request_field_size_limit(self):
        self.assertEqual(
            self.config["limit_request_field_size"],
            8190,
        )
