
from decimal import Decimal

from django.template import Context, Template
from django.test import SimpleTestCase

from core.templatetags.money import vnd


class TV4MoneyFormatTests(SimpleTestCase):

    def test_decimal_vnd(self):
        self.assertEqual(
            vnd(Decimal("65000.00")),
            "65.000 ₫",
        )

    def test_large_amount(self):
        self.assertEqual(
            vnd(Decimal("123456789.00")),
            "123.456.789 ₫",
        )

    def test_zero_amount(self):
        self.assertEqual(vnd(Decimal("0.00")), "0 ₫")

    def test_numeric_string(self):
        self.assertEqual(vnd("65000"), "65.000 ₫")

    def test_maximum_amount(self):
        self.assertEqual(
            vnd(Decimal("9999999999.00")),
            "9.999.999.999 ₫",
        )

    def test_fractional_amount_rejected(self):
        self.assertEqual(
            vnd(Decimal("65000.50")), "—"
        )

    def test_invalid_amounts_rejected(self):
        invalid_values = [
            None,
            True,
            "",
            "abc",
            -1000,
            Decimal("NaN"),
            Decimal("Infinity"),
            Decimal("10000000000"),
        ]

        for value in invalid_values:
            with self.subTest(value=value):
                self.assertEqual(vnd(value), "—")

    def test_django_template_filter(self):
        source = "{% load money %}{{ price|vnd }}"
        rendered = Template(source).render(
            Context({"price": Decimal("65000.00")})
        )
        self.assertEqual(rendered, "65.000 ₫")
