from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from catalog.models import AVAILABLE_PRODUCT_IMAGE_SLUGS, Category, Product


class PublicCatalogTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.domestic = Category.objects.create(
            name="Trái cây trong nước",
            slug="trong-nuoc",
        )
        cls.imported = Category.objects.create(
            name="Trái cây nhập khẩu",
            slug="nhap-khau",
        )

        cls.mango = Product.objects.create(
            category=cls.domestic,
            name="Xoài",
            slug="xoai",
            description="Xoài cát ngọt",
            price=Decimal("65000.00"),
            stock=60,
            is_active=True,
        )

        cls.kiwi = Product.objects.create(
            category=cls.imported,
            name="Kiwi",
            slug="kiwi",
            description="Trái cây nhập khẩu",
            price=Decimal("110000.00"),
            stock=0,
            is_active=True,
        )

        cls.hidden = Product.objects.create(
            category=cls.domestic,
            name="Sản phẩm ẩn",
            slug="san-pham-an",
            price=Decimal("50000.00"),
            stock=10,
            is_active=False,
        )

        cls.list_url = reverse("catalog:list")

    def test_list_only_active_products(self):
        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Xoài")
        self.assertContains(response, "Kiwi")
        self.assertNotContains(response, "Sản phẩm ẩn")

    def test_search_by_name(self):
        response = self.client.get(
            self.list_url, {"q": "Xoài"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Xoài")
        self.assertNotContains(response, "Kiwi")

    def test_search_by_description(self):
        response = self.client.get(
            self.list_url, {"q": "cát ngọt"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Xoài")
        self.assertNotContains(response, "Kiwi")

    def test_filter_by_category(self):
        response = self.client.get(
            self.list_url, {"category": "nhap-khau"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Kiwi")
        self.assertNotContains(response, "Xoài")

    def test_search_and_category_together(self):
        response = self.client.get(
            self.list_url,
            {"q": "Xoài", "category": "nhap-khau"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, "Không tìm thấy sản phẩm phù hợp."
        )

    def test_unknown_search(self):
        response = self.client.get(
            self.list_url, {"q": "abcxyz123"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, "Không tìm thấy sản phẩm phù hợp."
        )

    def test_xss_search_is_escaped(self):
        payload = "<script>alert(1)</script>"

        response = self.client.get(
            self.list_url, {"q": payload}
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, payload)
        self.assertContains(
            response,
            "&lt;script&gt;alert(1)&lt;/script&gt;",
        )

    def test_sql_injection_search_as_text(self):
        payload = "' OR '1'='1"

        response = self.client.get(
            self.list_url, {"q": payload}
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Xoài")
        self.assertNotContains(response, "Kiwi")

    def test_search_over_100_characters(self):
        response = self.client.get(
            self.list_url, {"q": "a" * 101}
        )

        self.assertEqual(response.status_code, 400)

    def test_category_over_100_characters(self):
        response = self.client.get(
            self.list_url, {"category": "a" * 101}
        )

        self.assertEqual(response.status_code, 400)

    def test_list_maximum_100_results(self):
        products = [
            Product(
                category=self.domestic,
                name=f"Test product {i}",
                slug=f"test-product-{i}",
                price=Decimal("10000.00"),
                stock=10,
                is_active=True,
            )
            for i in range(110)
        ]
        Product.objects.bulk_create(products)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(response.context["products"]), 100
        )

    def test_detail_valid_product(self):
        url = reverse(
            "catalog:detail", kwargs={"slug": "xoai"}
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Xoài")
        self.assertContains(response, "65.000 ₫")

    def test_detail_unknown_slug_returns_404(self):
        url = reverse(
            "catalog:detail",
            kwargs={"slug": "khong-ton-tai"},
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_inactive_product_returns_404(self):
        url = reverse(
            "catalog:detail",
            kwargs={"slug": "san-pham-an"},
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_active_out_of_stock_still_visible(self):
        url = reverse(
            "catalog:detail", kwargs={"slug": "kiwi"}
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, "Sản phẩm hiện đã hết hàng."
        )

    def test_static_image_path_and_local_webp_assets(self):
        image_dir = Path(settings.BASE_DIR) / "static" / "images" / "products"
        self.assertEqual(len(AVAILABLE_PRODUCT_IMAGE_SLUGS), 18)
        for slug in AVAILABLE_PRODUCT_IMAGE_SLUGS:
            asset = image_dir / f"{slug}.webp"
            self.assertTrue(asset.is_file(), f"Missing image: {asset}")
            self.assertLessEqual(asset.stat().st_size, 100 * 1024)
        fallback = image_dir / "default-fruit.webp"
        self.assertTrue(fallback.is_file())
        self.assertLessEqual(fallback.stat().st_size, 100 * 1024)

        self.assertEqual(self.mango.static_image_path, "images/products/xoai.webp")
        unknown = Product(category=self.domestic, name="Khác", slug="khong-co-anh", price=Decimal("1000.00"))
        self.assertEqual(unknown.static_image_path, "images/products/default-fruit.webp")
        traversal = Product(category=self.domestic, name="X", slug="../etc", price=Decimal("1000.00"))
        self.assertEqual(traversal.static_image_path, "images/products/default-fruit.webp")

    def test_list_renders_product_images_and_stock_badges(self):
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "/static/images/products/xoai.webp")
        self.assertContains(response, "/static/images/products/kiwi.webp")
        self.assertContains(response, "Còn hàng")
        self.assertContains(response, "Hết hàng")

    def test_detail_hides_product_pk_label_and_renders_image(self):
        url = reverse("catalog:detail", kwargs={"slug": "xoai"})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Vườn Quả Việt")
        self.assertContains(response, "/static/images/products/xoai.webp")
        self.assertNotContains(response, "Mã sản phẩm:")