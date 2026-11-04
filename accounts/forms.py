"""Registration deliberately doesn't expose duplicate username/email status."""
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError

from .password_policy import validate_customer_password


class RegistrationForm(forms.Form):
    username = forms.CharField(
        label="Tên đăng nhập", max_length=150, min_length=3,
        validators=[UnicodeUsernameValidator()],
    )
    email = forms.EmailField(label="Email", max_length=254)
    password1 = forms.CharField(label="Mật khẩu", strip=False, widget=forms.PasswordInput)
    password2 = forms.CharField(label="Nhập lại mật khẩu", strip=False, widget=forms.PasswordInput)

    def clean_username(self):
        # In contrast to UserCreationForm, never raise "username exists" here.
        return self.cleaned_data["username"].strip()

    def clean_email(self):
        return self.cleaned_data["email"].strip().casefold()

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password1")
        confirm = cleaned.get("password2")
        if password and confirm is not None and password != confirm:
            self.add_error("password2", "Hai mật khẩu không trùng khớp.")
        if password:
            user = get_user_model()(
                username=cleaned.get("username", ""),
                email=cleaned.get("email", ""),
            )
            for validator in (lambda: validate_customer_password(password),
                              lambda: validate_password(password, user)):
                try:
                    validator()
                except ValidationError as exc:
                    self.add_error("password1", exc)
        return cleaned



class CustomerPasswordChangeForm(PasswordChangeForm):
    def clean_new_password2(self):
        password = self.cleaned_data.get("new_password2")

        if password:
            validate_customer_password(password)

        return password
def __init__(self, *args, **kwargs):
    super().__init__(*args, **kwargs)
    self.fields["new_password1"].help_text = (
        "Mật khẩu phải có từ 15 đến 128 ký tự, "
        "bao gồm ít nhất 1 chữ hoa, 1 chữ thường, "
        "1 chữ số và 1 ký tự đặc biệt. "
        "Không sử dụng mật khẩu phổ biến."
    )
