import re
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Floor, Length
from django.db.models.lookups import GreaterThanOrEqual, LessThanOrEqual

from .validators import (
    MAX_PRICE,
    MAX_STOCK,
    validate_catalog_slug,
    validate_no_nul,
    validate_stock_input,
    validate_whole_vnd,
)


def _length_between(field, minimum, maximum):
    return GreaterThanOrEqual(Length(field), models.Value(minimum)) & LessThanOrEqual(
        Length(field), models.Value(maximum)
    )


class Category(models.Model):
    name = models.CharField("Tên danh mục", max_length=100, validators=[validate_no_nul])
    slug = models.SlugField(
        "Slug", max_length=100, db_index=False, validators=[validate_catalog_slug]
    )
    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)
    updated_at = models.DateTimeField("Ngày cập nhật", auto_now=True)

    class Meta:
        verbose_name = "Danh mục"
        verbose_name_plural = "Danh mục"
        ordering = ("name", "id")
        constraints = [
            models.UniqueConstraint(fields=["slug"], name="cat_category_slug_uq"),
            models.CheckConstraint(
                condition=_length_between("name", 1, 100), name="cat_category_name_len"
            ),
            models.CheckConstraint(
                condition=_length_between("slug", 1, 100), name="cat_category_slug_len"
            ),
        ]

    def clean_fields(self, exclude=None):
        if "name" not in (exclude or ()) and isinstance(self.name, str):
            self.name = self.name.strip()
        super().clean_fields(exclude=exclude)

    def __str__(self):
        return self.name


class ProductQuerySet(models.QuerySet):
    def active(self):
        """Public catalog selection; the unfiltered manager also serves carts."""
        return self.filter(is_active=True)


AVAILABLE_PRODUCT_IMAGE_SLUGS = frozenset({
    "xoai",
    "sau-rieng-ri6",
    "thanh-long",
    "chuoi",
    "buoi-da-xanh",
    "vai-thieu-luc-ngan",
    "tao",
    "nho",
    "kiwi",
    "cherry-do-my",
    "le-sua-han-quoc",
    "cam-navel-uc",
    "dau-tay-da-lat",
    "bo-034-lam-dong",
    "oi-ruby-huu-co",
    "dua-luoi-ichiba",
    "hop-qua-nhap-khau",
    "combo-gia-dinh-5-ngay",
})


class Product(models.Model):
    category = models.ForeignKey(
        Category, verbose_name="Danh mục", on_delete=models.PROTECT, related_name="products"
    )
    name = models.CharField("Tên sản phẩm", max_length=200, validators=[validate_no_nul])
    slug = models.SlugField(
        "Slug", max_length=160, db_index=False, validators=[validate_catalog_slug]
    )
    description = models.TextField(
        "Mô tả", max_length=2000, blank=True, default="",
        validators=[MaxLengthValidator(2000), validate_no_nul],
    )
    price = models.DecimalField(
        "Giá bán", max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(MAX_PRICE), validate_whole_vnd],
    )
    stock = models.PositiveIntegerField(
        "Tồn kho", default=0, validators=[MinValueValidator(0), MaxValueValidator(MAX_STOCK)]
    )
    is_active = models.BooleanField("Đang kinh doanh", default=False)
    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)
    updated_at = models.DateTimeField("Ngày cập nhật", auto_now=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        verbose_name = "Sản phẩm"
        verbose_name_plural = "Sản phẩm"
        ordering = ("name", "id")
        constraints = [
            models.UniqueConstraint(fields=["slug"], name="cat_product_slug_uq"),
            models.CheckConstraint(
                condition=models.Q(price__gte=Decimal("0.00"), price__lte=MAX_PRICE),
                name="cat_product_price_range",
            ),
            models.CheckConstraint(
                condition=models.Q(price=Floor(models.F("price"))), name="cat_product_price_whole"
            ),
            models.CheckConstraint(
                condition=models.Q(stock__gte=0, stock__lte=MAX_STOCK),
                name="cat_product_stock_range",
            ),
            models.CheckConstraint(
                condition=models.Q(stock=Floor(models.F("stock"))), name="cat_product_stock_whole"
            ),
            models.CheckConstraint(
                condition=_length_between("name", 1, 200), name="cat_product_name_len"
            ),
            models.CheckConstraint(
                condition=_length_between("slug", 1, 160), name="cat_product_slug_len"
            ),
            models.CheckConstraint(
                condition=LessThanOrEqual(Length("description"), models.Value(2000)),
                name="cat_product_description_len",
            ),
        ]

    def clean_fields(self, exclude=None):
        excluded = set(exclude or ())
        errors = {}
        if "name" not in excluded and isinstance(self.name, str):
            self.name = self.name.strip()
        if "stock" not in excluded:
            try:
                validate_stock_input(self.stock)
            except ValidationError as error:
                errors["stock"] = error.error_list
                excluded.add("stock")
        try:
            super().clean_fields(exclude=excluded)
        except ValidationError as error:
            errors.update(error.error_dict)
        if errors:
            raise ValidationError(errors)

    @property
    def static_image_path(self) -> str:
        slug = self.slug or ""
        if re.fullmatch(r"[a-z0-9-]+", slug) and slug in AVAILABLE_PRODUCT_IMAGE_SLUGS:
            return f"images/products/{slug}.webp"
        return "images/products/default-fruit.webp"

    def __str__(self):
        return self.name
