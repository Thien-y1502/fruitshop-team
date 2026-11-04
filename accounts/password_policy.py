"""TV1 customer-specific password policy, without changing TV2 admin policy."""
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


def validate_customer_password(password):
    errors = []
    if len(password) < 15:
        errors.append(_("Mật khẩu phải có ít nhất 15 ký tự."))
    if len(password) > 128:
        errors.append(_("Mật khẩu không được vượt quá 128 ký tự."))
    if not any(ch.isupper() for ch in password):
        errors.append(_("Mật khẩu phải có ít nhất một chữ hoa."))
    if not any(ch.islower() for ch in password):
        errors.append(_("Mật khẩu phải có ít nhất một chữ thường."))
    if not any(ch.isdigit() for ch in password):
        errors.append(_("Mật khẩu phải có ít nhất một chữ số."))
    if not any(not ch.isalnum() and not ch.isspace() for ch in password):
        errors.append(_("Mật khẩu phải có ít nhất một ký tự đặc biệt."))
    if errors:
        raise ValidationError(errors)
