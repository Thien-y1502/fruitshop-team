
from decimal import Decimal, InvalidOperation

from django import template


register = template.Library()

MAX_VND = Decimal("9999999999")


@register.filter
def vnd(value):
    """Format an integer VND amount for display."""

    if value is None or isinstance(value, bool):
        return "—"

    if not isinstance(value, (Decimal, int, str)):
        return "—"

    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return "—"

    if (
        not amount.is_finite()
        or amount < 0
        or amount > MAX_VND
        or amount != amount.to_integral_value()
    ):
        return "—"

    formatted = f"{int(amount):,}".replace(",", ".")
    return f"{formatted} ₫"