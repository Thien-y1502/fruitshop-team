from decimal import Decimal
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Floor, Length
from django.db.models.lookups import GreaterThanOrEqual, LessThanOrEqual

from cart.validators import validate_quantity
from catalog.validators import MAX_PRICE, validate_catalog_slug, validate_no_nul

from .validators import validate_checkout_key, validate_product_name, validate_total, validate_unit_price


class OrderStatus(models.TextChoices):
    PENDING = "pending", "Chờ xác nhận"
    CONFIRMED = "confirmed", "Đã xác nhận"
    SHIPPED = "shipped", "Đang giao"
    COMPLETED = "completed", "Hoàn tất"
    CANCELLED = "cancelled", "Đã hủy"


def _length_between(field, maximum):
    return GreaterThanOrEqual(Length(field), models.Value(1)) & LessThanOrEqual(
        Length(field), models.Value(maximum)
    )


class Order(models.Model):
    Status = OrderStatus

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders", verbose_name="Người dùng"
    )
    public_id = models.UUIDField("Mã đơn công khai", default=uuid.uuid4, editable=False, unique=True)
    checkout_key = models.UUIDField("Mã Checkout", editable=False, validators=[validate_checkout_key])
    status = models.CharField("Trạng thái", max_length=10, choices=OrderStatus.choices, default=OrderStatus.PENDING)
    total = models.DecimalField("Tổng tiền", max_digits=12, decimal_places=2, validators=[validate_total])
    created_at = models.DateTimeField("Ngày đặt", auto_now_add=True)
    updated_at = models.DateTimeField("Ngày cập nhật", auto_now=True)

    class Meta:
        verbose_name = "Đơn hàng"
        verbose_name_plural = "Đơn hàng"
        ordering = ("-created_at", "-id")
        indexes = [models.Index(fields=["user", "status"], name="orders_user_status_idx")]
        constraints = [
            models.UniqueConstraint(fields=["user", "checkout_key"], name="orders_user_checkout_key_uq"),
            models.CheckConstraint(condition=models.Q(status__in=OrderStatus.values), name="orders_status_allowed"),
            models.CheckConstraint(
                condition=models.Q(total__gte=Decimal("0.00"), total__lte=Decimal("9999999999.99")),
                name="orders_total_range",
            ),
            models.CheckConstraint(condition=models.Q(total=Floor(models.F("total"))), name="orders_total_whole"),
        ]

    def clean_fields(self, exclude=None):
        # editable=False intentionally hides the key from ModelForms, but also
        # bypasses Field.validate's required check. Enforce the domain contract
        # before UUID coercion, including missing/noncanonical/v4 validation.
        excluded = set(exclude or ())
        errors = {}
        if "checkout_key" not in excluded:
            try:
                validate_checkout_key(self.checkout_key)
            except ValidationError as error:
                errors["checkout_key"] = error.error_list
                excluded.add("checkout_key")
        try:
            super().clean_fields(exclude=excluded)
        except ValidationError as error:
            errors.update(error.error_dict)
        if errors:
            raise ValidationError(errors)

    @property
    def public_code(self) -> str:
        return f"ORD-{str(self.public_id).split('-', 1)[0].upper()}"

    def __str__(self):
        return f"Đơn hàng #{self.pk}"


class OrderItem(models.Model):
    """Append-only purchase snapshot; never refreshed from live Product data."""
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="items", verbose_name="Đơn hàng")
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, related_name="order_items", verbose_name="Sản phẩm"
    )
    product_name = models.CharField(
        "Tên sản phẩm khi đặt", max_length=200, validators=[validate_product_name, validate_no_nul]
    )
    product_slug = models.SlugField(
        "Slug khi đặt", max_length=160, db_index=False, validators=[validate_catalog_slug]
    )
    unit_price = models.DecimalField("Đơn giá khi đặt", max_digits=12, decimal_places=2, validators=[validate_unit_price])
    quantity = models.PositiveSmallIntegerField("Số lượng")
    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)

    class Meta:
        verbose_name = "Dòng đơn hàng"
        verbose_name_plural = "Dòng đơn hàng"
        ordering = ("id",)
        constraints = [
            models.UniqueConstraint(fields=["order", "product"], name="orders_item_product_uq"),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1, quantity__lte=100), name="orders_item_quantity_range"
            ),
            models.CheckConstraint(
                condition=models.Q(quantity=Floor(models.F("quantity"))), name="orders_item_quantity_whole"
            ),
            models.CheckConstraint(
                condition=models.Q(unit_price__gte=Decimal("0.00"), unit_price__lte=MAX_PRICE),
                name="orders_item_price_range",
            ),
            models.CheckConstraint(
                condition=models.Q(unit_price=Floor(models.F("unit_price"))), name="orders_item_price_whole"
            ),
            models.CheckConstraint(condition=_length_between("product_name", 200), name="orders_item_name_length"),
            models.CheckConstraint(condition=_length_between("product_slug", 160), name="orders_item_slug_length"),
        ]

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    def clean_fields(self, exclude=None):
        excluded = set(exclude or ())
        errors = {}
        if "quantity" not in excluded:
            try:
                validate_quantity(self.quantity)
            except ValidationError as error:
                errors["quantity"] = error.error_list
                excluded.add("quantity")
        try:
            super().clean_fields(exclude=excluded)
        except ValidationError as error:
            errors.update(error.error_dict)
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"Dòng đơn hàng #{self.pk}"
