from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from catalog.models import Category, Product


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