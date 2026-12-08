from decimal import Decimal
from uuid import UUID

from django.core.exceptions import ValidationError

from catalog.validators import MAX_PRICE


MAX_ORDER_TOTAL = Decimal("9999999999.99")


def parse_checkout_key(value):
    if isinstance(value, str) and len(value) == 36:
        try:
            parsed = UUID(value)
        except ValueError as error:
            raise ValidationError("Mã Checkout không hợp lệ.", code="invalid_checkout_key") from error
        if str(parsed) != value:
            raise ValidationError("Mã Checkout không hợp lệ.", code="invalid_checkout_key")
    elif isinstance(value, UUID):
        parsed = value
    else:
        raise ValidationError("Mã Checkout không hợp lệ.", code="invalid_checkout_key")
    if parsed.version != 4:
        raise ValidationError("Mã Checkout phải là UUIDv4.", code="invalid_checkout_key")
    return parsed


def validate_checkout_key(value):
    parse_checkout_key(value)


def parse_public_order_id(value):
    if isinstance(value, str) and len(value) == 36:
        try:
            parsed = UUID(value)
        except ValueError as error:
            raise ValidationError("Mã đơn hàng không hợp lệ.", code="invalid_order_id") from error
        if str(parsed) != value:
            raise ValidationError("Mã đơn hàng không hợp lệ.", code="invalid_order_id")
    elif isinstance(value, UUID):
        parsed = value
    else:
        raise ValidationError("Mã đơn hàng không hợp lệ.", code="invalid_order_id")
    if parsed.version != 4:
        raise ValidationError("Mã đơn hàng không hợp lệ.", code="invalid_order_id")
    return parsed


def _validate_money(value, maximum):
    if (
        not isinstance(value, Decimal) or not value.is_finite()
        or value < 0 or value > maximum or value != value.to_integral_value()
    ):
        raise ValidationError("Số tiền phải là VND nguyên, không âm và trong giới hạn.", code="invalid_money")


def validate_total(value):
    _validate_money(value, MAX_ORDER_TOTAL)


def validate_unit_price(value):
    _validate_money(value, MAX_PRICE)


def validate_product_name(value):
    if not value.strip():
        raise ValidationError("Tên sản phẩm không được để trống.", code="blank_product_name")
