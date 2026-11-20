"""Shared account validators with Vietnamese messages (SR-04, SR-08)."""
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.utils.deconstruct import deconstructible

USERNAME_MIN_LENGTH = 3
USERNAME_MAX_LENGTH = 150
USERNAME_HELP = 'Từ 3 đến 150 ký tự: chữ cái không dấu (a-z, A-Z), chữ số và @ . + - _'


@deconstructible
class ASCIIUsernameValidator(RegexValidator):
    """ASCII only, so look-alike names such as Cyrillic 'аdmin' are refused (SR-08)."""

    regex = r'\A[A-Za-z0-9@.+_-]{%d,%d}\Z' % (USERNAME_MIN_LENGTH, USERNAME_MAX_LENGTH)
    message = 'Tên đăng nhập chỉ gồm 3–150 ký tự: chữ cái không dấu, chữ số và @ . + - _'
    code = 'invalid_username'
    flags = 0


validate_username = ASCIIUsernameValidator()


class MinimumLengthValidator:
    """Same rule as Django's validator, with a Vietnamese message."""

    def __init__(self, min_length=12):
        self.min_length = min_length

    def validate(self, password, user=None):
        if len(password) < self.min_length:
            raise ValidationError(
                'Mật khẩu phải có ít nhất %(min_length)d ký tự.',
                code='password_too_short',
                params={'min_length': self.min_length},
            )

    def get_help_text(self):
        return f'Mật khẩu phải có ít nhất {self.min_length} ký tự.'
