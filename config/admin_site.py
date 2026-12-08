from django.conf import settings
from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig
from django.urls import path, reverse


class SecureAdminConfig(AdminConfig):
    default_site = "config.admin_site.SecureAdminSite"

    def ready(self):
        super().ready()
        from mfa.shop_admin import register_shop_admin

        register_shop_admin()


class SecureAdminSite(AdminSite):
    site_header = "Quản trị Vườn Quả Việt"
    site_title = "Quản trị cửa hàng"
    index_title = "Quản lý cửa hàng"

    def each_context(self, request):
        context = super().each_context(request)
        context["site_url"] = None if getattr(settings, "ADMIN_HOSTS", ()) else self.site_url
        return context

    def has_permission(self, request):
        from mfa.services import is_verified

        return is_verified(request)

    def login(self, request, extra_context=None):
        from mfa.views import admin_login

        return admin_login(request, self, extra_context=extra_context)

    def get_urls(self):
        return [path("mfa/enroll/", self._enroll, name="mfa_enroll")] + super().get_urls()

    def _enroll(self, request):
        from mfa.views import enroll

        return enroll(request, self)

    def password_change(self, request, extra_context=None):
        from django.contrib.admin.forms import AdminPasswordChangeForm
        from mfa.views import AdminPasswordChangeView

        request.current_app = self.name
        return AdminPasswordChangeView.as_view(
            form_class=AdminPasswordChangeForm,
            template_name=self.password_change_template or "registration/password_change_form.html",
            success_url=reverse("admin:password_change_done", current_app=self.name),
            extra_context={**self.each_context(request), **(extra_context or {})},
        )(request)

    def logout(self, request, extra_context=None):
        actor = request.user
        response = super().logout(request, extra_context)
        if request.method == "POST":
            from mfa.events import record_event

            record_event(actor, "mfa_logout", request=request)
        return response
