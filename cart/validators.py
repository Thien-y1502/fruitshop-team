import re
from uuid import UUID

from django.core.exceptions import ValidationError


MAX_ID = 9223372036854775807


def _positive_integer(value, *, maximum, digits, message, code):
    if isinstance(value, bool):
        raise ValidationError(message, code=code)
    if isinstance(value, str):
        if re.fullmatch(rf"[1-9][0-9]{{0,{digits - 1}}}", value) is None:
            raise ValidationError(message, code=code)
        value = int(value)
    if not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValidationError(message, code=code)
    return value


def parse_object_id(value):
    return _positive_integer(
        value, maximum=MAX_ID, digits=19,
        message="ID không hợp lệ.", code="invalid_id",
    )


def parse_public_uuid(value):
    if isinstance(value, str) and len(value) == 36:
        try:
            parsed = UUID(value)
        except ValueError as error:
            raise ValidationError("Mã dòng giỏ hàng không hợp lệ.", code="invalid_item_id") from error
        if str(parsed) != value:
            raise ValidationError("Mã dòng giỏ hàng không hợp lệ.", code="invalid_item_id")
    elif isinstance(value, UUID):
        parsed = value
    else:
        raise ValidationError("Mã dòng giỏ hàng không hợp lệ.", code="invalid_item_id")
    if parsed.version != 4:
        raise ValidationError("Mã dòng giỏ hàng không hợp lệ.", code="invalid_item_id")
    return parsed


def parse_quantity(value):
    return _positive_integer(
        value, maximum=100, digits=3,
        message="Số lượng phải là số nguyên từ 1 đến 100.", code="invalid_quantity",
    )


def validate_quantity(value):
    parse_quantity(value)
