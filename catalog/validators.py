import re
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator


MAX_PRICE = Decimal("9999999999.00")
MAX_STOCK = 2147483647

validate_catalog_slug = RegexValidator(
    regex=r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z",
    message="Slug chỉ gồm chữ thường ASCII và số, ngăn cách bằng một dấu gạch nối.",
    code="invalid_slug",
)


def validate_no_nul(value):
    if "\x00" in value:
        raise ValidationError("Văn bản không được chứa ký tự NUL.", code="nul_character")


def validate_whole_vnd(value):
    if not value.is_finite() or value != value.to_integral_value():
        raise ValidationError("Giá phải là số VND nguyên hữu hạn.", code="whole_vnd")


def validate_stock_input(value):
    """Run before IntegerField.to_python() can truncate a fractional input."""
    if isinstance(value, bool) or not (
        isinstance(value, int)
        or (isinstance(value, str) and re.fullmatch(r"-?[0-9]+", value))
    ):
        raise ValidationError("Tồn kho phải là số nguyên.", code="invalid_stock")
