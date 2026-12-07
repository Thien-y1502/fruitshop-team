"""Customer registration: username and password only (FR-02)."""
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from .validators import USERNAME_HELP, validate_username

DUPLICATE_USERNAME = 'Tên đăng nhập đã được sử dụng.'


class RegistrationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ('username',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields['username']
        field.label = 'Tên đăng nhập'
        field.help_text = USERNAME_HELP
        # Replace Django's UnicodeUsernameValidator: ASCII only, at least 3 characters (SR-08).
        field.validators = [validate_username]
        self.fields['password1'].label = 'Mật khẩu'
        self.fields['password2'].label = 'Nhập lại mật khẩu'
        self.fields['password2'].help_text = 'Nhập lại đúng mật khẩu ở trên.'

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        validate_username(username)
        # Case-only duplicates are refused here; on MySQL the case-insensitive
        # collation of the unique index also stops concurrent duplicates.
        if get_user_model().objects.filter(username__iexact=username).exists():
            raise forms.ValidationError(DUPLICATE_USERNAME, code='duplicate_username')
        return username
