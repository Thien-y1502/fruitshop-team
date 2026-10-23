from django.core.exceptions import ValidationError


class MaximumLengthValidator:
    """Keep password creation/change/reset compatible with the MFA login form."""

    def __init__(self, max_length=128):
        self.max_length = max_length

    def validate(self, password, user=None):
        if len(password) > self.max_length:
            raise ValidationError(
                "Mật khẩu chỉ được có tối đa %(max_length)d ký tự.",
                code="password_too_long",
                params={"max_length": self.max_length},
            )

    def get_help_text(self):
        return f"Mật khẩu chỉ được có tối đa {self.max_length} ký tự."
