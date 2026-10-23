from django.contrib.auth.backends import ModelBackend


class StaffMFAAuthenticationBackend(ModelBackend):
    """Password-only customer authentication must never create a staff session."""
    def authenticate(self, request, username=None, password=None, **kwargs):
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user and (user.is_staff or user.is_superuser):
            if request is None or not getattr(request, "_admin_mfa_authentication", False):
                return None
        return user
