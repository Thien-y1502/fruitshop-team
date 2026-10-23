"""TV2 admin adapters; register automatically when TV3's apps become available.

The order service contract is orders.services.transition_order(order_id=..., actor=...,
target_status=...). It owns validation, row locks, inventory and audit events.
"""
from django.apps import apps
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError


class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name",)


class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "price", "stock", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("name",)
    list_select_related = ("category",)
    list_per_page = 50


class OrderItemInline(admin.TabularInline):
    extra = 0
    can_delete = False
    max_num = 0

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)


class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "status", "total", "created_at")
    list_filter = ("status",)
    list_select_related = ("user",)
    list_per_page = 50
    actions = ("confirm_orders", "ship_orders", "complete_orders")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def save_model(self, request, obj, form, change):
        raise PermissionDenied("Use the order transition actions")

    def delete_model(self, request, obj):
        raise PermissionDenied

    def delete_queryset(self, request, queryset):
        raise PermissionDenied

    def _transition(self, request, queryset, target):
        if not self.has_change_permission(request):
            raise PermissionDenied
        # Fail closed if the TV3 service is absent. Never assign status in admin code.
        from orders.services import transition_order

        succeeded = failed = 0
        for order in queryset.order_by("pk").iterator():
            try:
                transition_order(order_id=order.pk, actor=request.user, target_status=target)
                succeeded += 1
            except ValidationError:
                failed += 1
        if succeeded:
            self.message_user(request, f"Đã xử lý {succeeded} đơn hàng.", messages.SUCCESS)
        if failed:
            self.message_user(request, f"{failed} đơn không thể chuyển theo quy trình hiện tại.", messages.WARNING)

    @admin.action(description="Xác nhận đơn đang chờ", permissions=["change"])
    def confirm_orders(self, request, queryset):
        self._transition(request, queryset, "confirmed")

    @admin.action(description="Giao đơn đã xác nhận", permissions=["change"])
    def ship_orders(self, request, queryset):
        self._transition(request, queryset, "shipped")

    @admin.action(description="Hoàn tất đơn đã giao", permissions=["change"])
    def complete_orders(self, request, queryset):
        self._transition(request, queryset, "completed")


def register_shop_admin(site=None):
    site = admin.site if site is None else site
    for label, name, admin_class, vi_name in (
        ("catalog", "Category", CategoryAdmin, "Danh mục"),
        ("catalog", "Product", ProductAdmin, "Sản phẩm"),
        ("orders", "Order", OrderAdmin, "Đơn hàng"),
    ):
        if not apps.is_installed(label):
            continue
        model = apps.get_model(label, name)
        model._meta.verbose_name = vi_name
        model._meta.verbose_name_plural = vi_name
        apps.get_app_config(label).verbose_name = "Sản phẩm" if label == "catalog" else "Đơn hàng"
        model_admin = admin_class
        if name == "Order":
            item = apps.get_model("orders", "OrderItem")
            inline = type("ReadOnlyOrderItemInline", (OrderItemInline,), {"model": item})
            model_admin = type("ShopOrderAdmin", (OrderAdmin,), {"inlines": (inline,)})
        if site.is_registered(model):
            site.unregister(model)
        site.register(model, model_admin)
