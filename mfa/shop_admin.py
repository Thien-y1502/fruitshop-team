"""TV2 admin adapters; register automatically when TV3's apps become available.

The order service contract is orders.services.transition_order(order_id=..., actor=...,
target_status=...). It owns validation, row locks, inventory and audit events.
"""
from django import forms
from django.apps import apps
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F

from catalog.validators import MAX_STOCK
from core.templatetags.money import vnd

# Largest single stock adjustment accepted from the admin form.
MAX_STOCK_DELTA = 1_000_000


class ProductChangeForm(forms.ModelForm):
    """Stock is changed by a delta applied to the locked row, never by overwriting it.

    Overwriting would undo sales made between opening and saving the page (FR-04, SR-09).
    """

    stock_delta = forms.IntegerField(
        label="Điều chỉnh tồn kho (+/-)", required=False, initial=0,
        min_value=-MAX_STOCK_DELTA, max_value=MAX_STOCK_DELTA,
        help_text="Nhập số dương để nhập thêm hàng, số âm để giảm. Để 0 nếu không đổi.",
    )

    def clean_stock_delta(self):
        delta = self.cleaned_data.get("stock_delta") or 0
        if self.instance.pk is not None:
            if self.instance.stock + delta < 0:
                raise forms.ValidationError("Tồn kho sau điều chỉnh không thể âm.")
            if self.instance.stock + delta > MAX_STOCK:
                raise forms.ValidationError(f"Tồn kho sau điều chỉnh không thể vượt quá {MAX_STOCK}.")
        return delta


class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name",)


class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "price_vnd", "stock", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("name",)
    list_select_related = ("category",)
    list_per_page = 50

    @admin.display(description="Giá bán", ordering="price")
    def price_vnd(self, obj):
        return vnd(obj.price)

    def get_form(self, request, obj=None, **kwargs):
        if obj is not None:
            kwargs["form"] = type("ProductChangeAdminForm", (ProductChangeForm,), {
                "Meta": type("Meta", (), {"model": self.model, "fields": "__all__"}),
            })
        return super().get_form(request, obj, **kwargs)

    def get_readonly_fields(self, request, obj=None):
        readonly = tuple(super().get_readonly_fields(request, obj))
        return readonly + ("stock",) if obj is not None else readonly

    def get_fields(self, request, obj=None):
        fields = list(super().get_fields(request, obj))
        if obj is not None and "stock_delta" not in fields:
            fields.insert(fields.index("stock") + 1 if "stock" in fields else len(fields), "stock_delta")
        return fields

    def save_model(self, request, obj, form, change):
        if not change:
            return super().save_model(request, obj, form, change)
        delta = form.cleaned_data.get("stock_delta") or 0
        model = type(obj)
        with transaction.atomic():
            # Lock the row and keep the stock written by checkouts since the page was opened.
            obj.stock = model.objects.select_for_update().values_list("stock", flat=True).get(pk=obj.pk)
            obj.save()
            if delta:
                filters = {"pk": obj.pk}
                if delta < 0:
                    filters["stock__gte"] = -delta
                else:
                    filters["stock__lte"] = MAX_STOCK - delta
                changed = model.objects.filter(**filters).update(stock=F("stock") + delta)
                if not changed:
                    message = (
                        "Không điều chỉnh tồn kho vì kết quả sẽ âm."
                        if delta < 0
                        else f"Không điều chỉnh tồn kho vì kết quả sẽ vượt quá {MAX_STOCK}."
                    )
                    self.message_user(request, message, messages.ERROR)
            obj.refresh_from_db(fields=["stock"])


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
    list_display = ("id", "public_code_display", "user", "status", "total_vnd", "created_at")
    list_filter = ("status",)
    search_fields = ("public_id", "user__username")
    list_select_related = ("user",)
    list_per_page = 50
    actions = ("confirm_orders", "ship_orders", "complete_orders")

    @admin.display(description="Mã đơn")
    def public_code_display(self, obj):
        return getattr(obj, "public_code", f"#{obj.pk}")

    @admin.display(description="Tổng tiền", ordering="total")
    def total_vnd(self, obj):
        return vnd(obj.total)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        # The detail page is read-only (no Save button that would end in 403);
        # status changes go through the list actions, which check without obj.
        if obj is not None:
            return False
        return super().has_change_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields) + ("total_vnd",)

    def get_fields(self, request, obj=None):
        # Show the total as "130.000 ₫" (FR-09) instead of the raw decimal.
        return [("total_vnd" if name == "total" else name) for name in super().get_fields(request, obj)
                if name != "total_vnd"]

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
                transition_order(order_id=order.pk, actor=request.user, target_status=target, request=request)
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
