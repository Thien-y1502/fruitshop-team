import io
import os
import secrets
from decimal import Decimal
from unittest import mock
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase

from cart.models import CartItem
from cart.validators import parse_public_uuid
from catalog.models import Category, Product
from orders.models import Order
from orders.validators import parse_public_order_id


class PublicUuidValidationTests(SimpleTestCase):
    def test_public_order_and_cart_uuid_validators_accept_only_lowercase_uuidv4(self):
        valid = uuid4()
        for parser in (parse_public_order_id, parse_public_uuid):
            self.assertEqual(parser(valid), valid)
            self.assertEqual(parser(str(valid)), valid)
            for bad in (
                None,
                "",
                "1",
                str(valid).upper(),
                valid.hex,
                f" {valid}",
                f"{valid} ",
                "00000000-0000-1000-8000-000000000000",
                "00000000-0000-0000-0000-000000000000",
                UUID("00000000-0000-1000-8000-000000000000"),
                "not-a-uuid",
                True,
            ):
                with self.subTest(parser=parser.__name__, bad=bad), self.assertRaises(ValidationError):
                    parser(bad)


class SeedDemoActivityCommandTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Trái cây trong nước", slug="trai-cay-trong-nuoc")
        cls.products = [
            Product.objects.create(
                category=cls.category,
                name="Xoài cát",
                slug="xoai",
                price=Decimal("65000.00"),
                stock=30,
                is_active=True,
            ),
            Product.objects.create(
                category=cls.category,
                name="Táo giòn",
                slug="tao",
                price=Decimal("90000.00"),
                stock=25,
                is_active=True,
            ),
            Product.objects.create(
                category=cls.category,
                name="Nho xanh",
                slug="nho",
                price=Decimal("120000.00"),
                stock=20,
                is_active=True,
            ),
        ]

    def _create_staff(self, username="demo_staff", *, with_perm=True, superuser=False):
        User = get_user_model()
        if superuser:
            return User.objects.create_superuser(username=username, password=None)
        user = User.objects.create_user(username=username, password=None, is_staff=True)
        if with_perm:
            perm = Permission.objects.get(content_type__app_label="orders", codename="change_order")
            user.user_permissions.add(perm)
        return user

    def test_requires_active_staff_with_change_order_permission(self):
        self._create_staff("no_perm_staff", with_perm=False)
        with self.assertRaises(CommandError):
            call_command("seed_demo_activity", stdout=io.StringIO())
        with self.assertRaises(CommandError):
            call_command("seed_demo_activity", "--staff-username", "no_perm_staff", stdout=io.StringIO())
        with self.assertRaises(CommandError):
            call_command("seed_demo_activity", "--staff-username", "missing_staff", stdout=io.StringIO())

    def test_requires_active_in_stock_products(self):
        self._create_staff("orders_admin", superuser=True)
        Product.objects.update(stock=0)
        with self.assertRaises(CommandError):
            call_command("seed_demo_activity", stdout=io.StringIO())

    def test_creates_customers_and_five_orders_idempotently(self):
        staff = self._create_staff("orders_operator", with_perm=True)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DEMO_CUSTOMER_1_PASSWORD", None)
            os.environ.pop("DEMO_CUSTOMER_2_PASSWORD", None)
            call_command("seed_demo_activity", "--staff-username", staff.username, stdout=out)

        User = get_user_model()
        c1 = User.objects.get(username="khach_minhanh")
        c2 = User.objects.get(username="khach_quochuy")
        self.assertFalse(c1.is_staff)
        self.assertFalse(c2.is_staff)
        self.assertTrue(c1.has_usable_password())
        self.assertTrue(c2.has_usable_password())

        orders = list(Order.objects.filter(user__in=[c1, c2]).order_by("pk"))
        self.assertEqual(len(orders), 5)
        self.assertEqual(
            {order.status for order in orders},
            {"pending", "confirmed", "shipped", "completed", "cancelled"},
        )
        for order in orders:
            self.assertEqual(order.public_id.version, 4)
            self.assertRegex(order.public_code, r"^ORD-[0-9A-F]{8}$")
            self.assertGreaterEqual(order.items.count(), 1)
        self.assertEqual(CartItem.objects.filter(cart__user__in=[c1, c2]).count(), 0)

        stock_before = list(Product.objects.order_by("pk").values_list("stock", flat=True))
        out_again = io.StringIO()
        call_command("seed_demo_activity", "--staff-username", staff.username, stdout=out_again)
        self.assertEqual(Order.objects.filter(user__in=[c1, c2]).count(), 5)
        self.assertEqual(list(Product.objects.order_by("pk").values_list("stock", flat=True)), stock_before)
        self.assertIn("created=0, kept=5", out_again.getvalue())

    def test_env_passwords_are_used_and_validated(self):
        self._create_staff("orders_super", superuser=True)
        weak_value = "a" * 4
        with mock.patch.dict(os.environ, {"DEMO_CUSTOMER_1_PASSWORD": weak_value}):
            with self.assertRaises(CommandError):
                call_command("seed_demo_activity", stdout=io.StringIO())

        strong_1 = secrets.token_urlsafe(18) + "!Aa1"
        strong_2 = secrets.token_urlsafe(18) + "!Bb2"
        with mock.patch.dict(
            os.environ,
            {"DEMO_CUSTOMER_1_PASSWORD": strong_1, "DEMO_CUSTOMER_2_PASSWORD": strong_2},
        ):
            call_command("seed_demo_activity", stdout=io.StringIO())
        User = get_user_model()
        self.assertTrue(User.objects.get(username="khach_minhanh").check_password(strong_1))
        self.assertTrue(User.objects.get(username="khach_quochuy").check_password(strong_2))
