from django import forms
from django.contrib.auth.forms import AuthenticationForm


class StaffCredentialsForm(forms.Form):
    username = forms.RegexField(r"\A[A-Za-z0-9_@.+-]+\Z", label="Tên đăng nhập hoặc email quản trị", max_length=150,
                               widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}))
    password = forms.CharField(label="Mật khẩu", max_length=128, strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class AdminLoginForm(StaffCredentialsForm):
    code = forms.RegexField(r"\A[0-9]{6}\Z", label="Mã xác thực 6 số", max_length=6,
                           widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}))


class EnrollmentCredentialsForm(StaffCredentialsForm):
    enrollment_token = forms.CharField(
        label="Mã cho phép đăng ký do người vận hành cấp", max_length=128, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
    )


class EnrollmentCodeForm(forms.Form):
    code = forms.RegexField(r"\A[0-9]{6}\Z", label="Mã xác thực 6 số", max_length=6,
                           widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}))


class CustomerAuthenticationForm(AuthenticationForm):
    """TV1 must use this form at the customer login endpoint."""
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user.is_staff or user.is_superuser:
            raise forms.ValidationError(self.error_messages["invalid_login"], code="invalid_login",
                                        params={"username": self.username_field.verbose_name})
