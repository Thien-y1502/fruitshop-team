from django import forms
from django.contrib import admin
from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied

from accounts.validators import USERNAME_HELP, validate_username

from .events import record_event


class _ASCIIUsernameMixin:
    """SR-08 also applies to accounts created or renamed in the admin."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "username" in self.fields:
            self.fields["username"].validators = [validate_username]
            self.fields["username"].help_text = USERNAME_HELP

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        validate_username(username)
        others = get_user_model().objects.filter(username__iexact=username)
        if self.instance.pk is not None:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise forms.ValidationError("Tên đăng nhập đã được sử dụng.", code="duplicate_username")
        return username


class SecureUserCreationForm(_ASCIIUsernameMixin, AdminUserCreationForm):
    pass


class SecureUserChangeForm(_ASCIIUsernameMixin, UserChangeForm):
    pass


class SecureUserAdmin(UserAdmin):
    actions = None
    add_form = SecureUserCreationForm
    form = SecureUserChangeForm

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if request.user.is_superuser:
            return queryset
        return queryset.filter(is_staff=False, is_superuser=False)

    def has_add_permission(self, request):
        return request.user.is_superuser and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        if obj and not request.user.is_superuser and (obj.is_staff or obj.is_superuser):
            return False
        return super().has_change_permission(request, obj)

    def get_fieldsets(self, request, obj=None):
        if request.user.is_superuser:
            return super().get_fieldsets(request, obj)
        return ((None, {"fields": ("username",)}), ("Trạng thái tài khoản", {"fields": ("is_active",)}))

    def get_readonly_fields(self, request, obj=None):
        if not request.user.is_superuser:
            return ("username",)
        return super().get_readonly_fields(request, obj)

    def user_change_password(self, request, id, form_url=""):
        if not request.user.is_superuser:
            raise PermissionDenied
        return super().user_change_password(request, id, form_url)

    def save_model(self, request, obj, form, change):
        if not request.user.is_superuser:
            user_model = get_user_model()
            original = user_model.objects.filter(pk=obj.pk).first() if change else None
            if not original or original.is_staff or original.is_superuser:
                raise PermissionDenied
            # Enforce the same policy when a caller bypasses the form.
            allowed = {"is_active"}
            for field in obj._meta.concrete_fields:
                if field.name not in allowed and getattr(obj, field.attname) != getattr(original, field.attname):
                    raise PermissionDenied
        super().save_model(request, obj, form, change)

    def delete_model(self, request, obj):
        raise PermissionDenied

    def delete_queryset(self, request, queryset):
        raise PermissionDenied

    def _log_user_event(self, request, obj, flag, message):
        entry = LogEntry.objects.create(
            user_id=request.user.pk, content_type_id=ContentType.objects.get_for_model(obj).pk,
            object_id=str(obj.pk), object_repr=f"Tài khoản #{obj.pk}", action_flag=flag, change_message=message,
        )
        record_event(request.user, "admin_user_added" if flag == ADDITION else "admin_user_changed", "User", obj.pk, request=request)
        return entry

    def log_addition(self, request, obj, message):
        return self._log_user_event(request, obj, ADDITION, "Tạo tài khoản")

    def log_change(self, request, obj, message):
        return self._log_user_event(request, obj, CHANGE, "Cập nhật tài khoản")


user_model = get_user_model()
if admin.site.is_registered(user_model):
    admin.site.unregister(user_model)
admin.site.register(user_model, SecureUserAdmin)
# Group permissions are security configuration; provision them with a reviewed command.
if admin.site.is_registered(Group):
    admin.site.unregister(Group)
