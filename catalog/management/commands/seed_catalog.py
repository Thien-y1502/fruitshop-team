"""FR-08: create missing demo records without resetting operational data."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from catalog.models import Category, Product


CATEGORIES = (
    ("trai-cay-trong-nuoc", "Trái cây trong nước"),
    ("trai-cay-nhap-khau", "Trái cây nhập khẩu"),
)
PRODUCTS = (
    ("chuoi", "Chuối", 0, "25000.00", 100),
    ("thanh-long", "Thanh long", 0, "35000.00", 80),
    ("xoai", "Xoài", 0, "65000.00", 60),
    ("tao", "Táo", 1, "90000.00", 50),
    ("nho", "Nho", 1, "120000.00", 40),
    ("kiwi", "Kiwi", 1, "110000.00", 30),
)


class Command(BaseCommand):
    help = "Tạo dữ liệu Catalog còn thiếu; giữ nguyên mọi bản ghi đã có (FR-08)."
    requires_migrations_checks = True

    def handle(self, *args, **options):
        created_categories = created_products = 0
        try:
            with transaction.atomic():
                categories = []
                for slug, name in CATEGORIES:
                    category = Category.objects.filter(slug=slug).first()
                    if category is None:
                        category = Category(slug=slug, name=name)
                        category.full_clean()
                        category.save()
                        created_categories += 1
                    categories.append(category)
                for slug, name, category_index, price, stock in PRODUCTS:
                    category = categories[category_index]
                    product = Product.objects.filter(slug=slug).first()
                    if product is not None:
                        if product.category_id != category.pk:
                            raise CommandError(f"Sản phẩm mẫu '{slug}' đang thuộc danh mục khác.")
                        continue
                    product = Product(
                        slug=slug, name=name, category=category,
                        price=Decimal(price), stock=stock, is_active=True,
                    )
                    product.full_clean()
                    product.save()
                    created_products += 1
        except (ValidationError, IntegrityError) as error:
            raise CommandError("Không thể tạo dữ liệu mẫu hợp lệ; giao dịch đã được hoàn tác.") from error
        self.stdout.write(self.style.SUCCESS(
            f"Category: created={created_categories}, kept={len(CATEGORIES) - created_categories}; "
            f"Product: created={created_products}, kept={len(PRODUCTS) - created_products}."
        ))
