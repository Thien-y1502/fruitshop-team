import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Floor

from .validators import validate_quantity


class Cart(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="carts", verbose_name="Người dùng",
    )
    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)
    updated_at = models.DateTimeField("Lần thay đổi giỏ gần nhất", auto_now=True)

    class Meta:
        verbose_name = "Giỏ hàng"
        verbose_name_plural = "Giỏ hàng"
        constraints = [models.UniqueConstraint(fields=["user"], name="cart_user_uq")]

    def __str__(self):
        return f"Giỏ hàng #{self.pk}"


class CartItem(models.Model):
    cart = models.ForeignKey(
        Cart, on_delete=models.PROTECT, related_name="items", verbose_name="Giỏ hàng"
    )
    public_id = models.UUIDField("Mã dòng giỏ hàng", default=uuid.uuid4, editable=False, unique=True)
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT,
        related_name="cart_items", verbose_name="Sản phẩm",
    )
    quantity = models.PositiveSmallIntegerField(
        "Số lượng", default=1, validators=[MinValueValidator(1), MaxValueValidator(100)]
    )
    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)
    updated_at = models.DateTimeField("Ngày cập nhật", auto_now=True)

    class Meta:
        verbose_name = "Dòng giỏ hàng"
        verbose_name_plural = "Dòng giỏ hàng"
        ordering = ("id",)
        constraints = [
            models.UniqueConstraint(fields=["cart", "product"], name="cart_item_product_uq"),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1, quantity__lte=100),
                name="cart_item_quantity_range",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity=Floor(models.F("quantity"))),
                name="cart_item_quantity_whole",
            ),
        ]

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
        return f"Dòng giỏ hàng #{self.pk}"
