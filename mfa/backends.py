from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class StaffMFAAuthenticationBackend(ModelBackend):
    """Password-only customer authentication must never create a staff session."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        is_admin_mfa = request is not None and getattr(request, "_admin_mfa_authentication", False)
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is None and is_admin_mfa and isinstance(username, str) and "@" in username and password is not None:
            user_model = get_user_model()
            matches = list(
                user_model._default_manager.filter(email__iexact=username.strip(), is_staff=True)[:2]
            )
            if len(matches) == 1:
                candidate = matches[0]
                if candidate.check_password(password) and self.user_can_authenticate(candidate):
                    user = candidate
            else:
                # Equalize timing when 0 or 2+ staff accounts share the submitted email (SR-07).
                user_model().set_password(password)
        if user and (user.is_staff or user.is_superuser):
            if not is_admin_mfa:
                return None
        return user
