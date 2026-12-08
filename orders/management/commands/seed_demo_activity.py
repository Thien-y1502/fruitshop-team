"""Create realistic demo customers and orders across all lifecycle statuses."""
import os
import secrets
import string
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from cart import services as cart_services
from cart.models import CartItem
from catalog.models import Product
from orders import services as order_services
from orders.models import Order


BASE_SLUGS = ("xoai", "tao", "nho", "thanh-long", "chuoi", "kiwi")

DEMO_CUSTOMERS = (
    ("khach_minhanh", "DEMO_CUSTOMER_1_PASSWORD"),
    ("khach_quochuy", "DEMO_CUSTOMER_2_PASSWORD"),
)

# 5 orders spanning all 5 statuses across the 2 demo customers.
DEMO_ORDER_PLAN = (
    (0, Order.Status.COMPLETED, 2),
    (0, Order.Status.SHIPPED, 1),
    (0, Order.Status.PENDING, 1),
    (1, Order.Status.CONFIRMED, 2),
    (1, Order.Status.CANCELLED, 1),
)

TRANSITION_STEPS = {
    Order.Status.PENDING: (),
    Order.Status.CONFIRMED: (Order.Status.CONFIRMED,),
    Order.Status.SHIPPED: (Order.Status.CONFIRMED, Order.Status.SHIPPED),
    Order.Status.COMPLETED: (Order.Status.CONFIRMED, Order.Status.SHIPPED, Order.Status.COMPLETED),
}


def _generate_strong_password():
    rng = secrets.SystemRandom()
    chars = (
        [secrets.choice(string.ascii_lowercase) for _ in range(6)]
        + [secrets.choice(string.ascii_uppercase) for _ in range(4)]
        + [secrets.choice(string.digits) for _ in range(4)]
        + [secrets.choice("!@#$%&*") for _ in range(2)]
    )
    rng.shuffle(chars)
    return "".join(chars)


def _resolve_staff_actor(staff_username):
    User = get_user_model()
    if staff_username:
        actor = User.objects.filter(username=staff_username, is_active=True, is_staff=True).first()
        if actor is None or not actor.has_perm("orders.change_order"):
            raise CommandError(
                f"Nhân viên '{staff_username}' không tồn tại, không hoạt động hoặc thiếu quyền orders.change_order."
            )
        return actor
    for candidate in User.objects.filter(is_active=True, is_staff=True).order_by("pk"):
        if candidate.has_perm("orders.change_order"):
            return candidate
    raise CommandError("Cần ít nhất một tài khoản quản trị/nhân viên đang hoạt động có quyền orders.change_order.")


def _available_products():
    active = list(Product.objects.filter(is_active=True, stock__gte=1).order_by("pk"))
    if not active:
        raise CommandError("Không có sản phẩm đang kinh doanh và còn tồn kho để tạo đơn hàng mẫu.")
    by_slug = {product.slug: product for product in active}
    preferred = [by_slug[slug] for slug in BASE_SLUGS if slug in by_slug]
    others = [product for product in active if product.slug not in BASE_SLUGS]
    return preferred + others


def _ensure_customer(username, password_env):
    User = get_user_model()
    existing = User.objects.filter(username=username).first()
    if existing is not None:
        if existing.is_staff or existing.is_superuser:
            raise CommandError(f"Tài khoản '{username}' đang là tài khoản quản trị; không thể dùng làm khách demo.")
        if not existing.is_active:
            raise CommandError(f"Tài khoản khách '{username}' đang bị vô hiệu hóa.")
        return existing, False

    raw_password = os.environ.get(password_env, "").strip()
    if not raw_password:
        raw_password = _generate_strong_password()

    candidate = User(username=username, is_active=True, is_staff=False, is_superuser=False)
    try:
        validate_password(raw_password, user=candidate)
    except ValidationError as error:
        raise CommandError(f"Mật khẩu của '{username}' không đạt chính sách mật khẩu.") from error

    user = User.objects.create_user(username=username, password=raw_password)
    return user, True


class Command(BaseCommand):
    help = "Tạo tài khoản khách hàng demo và 5 đơn hàng mẫu ở đủ trạng thái (chỉ chạy thủ công)."
    requires_migrations_checks = True

    def add_arguments(self, parser):
        parser.add_argument(
            "--staff-username",
            help="Tên đăng nhập nhân viên/admin dùng để chuyển trạng thái đơn hàng mẫu.",
        )

    def handle(self, *args, **options):
        staff_actor = _resolve_staff_actor(options.get("staff_username"))
        products = _available_products()

        created_users = 0
        created_orders = 0
        kept_orders = 0

        try:
            with transaction.atomic():
                customers = []
                for username, password_env in DEMO_CUSTOMERS:
                    user, created = _ensure_customer(username, password_env)
                    if created:
                        created_users += 1
                    customers.append(user)

                product_cursor = 0
                for customer_index, target_status, item_count in DEMO_ORDER_PLAN:
                    customer = customers[customer_index]
                    if Order.objects.filter(user=customer, status=target_status).exists():
                        kept_orders += 1
                        continue
                    if CartItem.objects.filter(cart__user=customer).exists():
                        raise CommandError(
                            f"Giỏ hàng của '{customer.username}' đang có sản phẩm; không ghi đè để tạo đơn mẫu."
                        )

                    added = 0
                    for _ in range(len(products)):
                        candidate = products[product_cursor % len(products)]
                        product_cursor += 1
                        candidate.refresh_from_db()
                        if not candidate.is_active or candidate.stock < 1:
                            continue
                        qty = min(2, candidate.stock)
                        cart_services.add_item(actor=customer, product_id=candidate.pk, quantity=qty)
                        added += 1
                        if added >= item_count:
                            break

                    if added == 0:
                        raise CommandError("Không đủ tồn kho sản phẩm để tạo thêm đơn hàng mẫu.")

                    placed = order_services.checkout(actor=customer, checkout_key=uuid4())
                    if target_status == Order.Status.CANCELLED:
                        order_services.cancel_order(order_id=placed.order_id, actor=customer)
                    else:
                        for step in TRANSITION_STEPS[target_status]:
                            order_services.transition_order(
                                order_id=placed.order_id, actor=staff_actor, target_status=step
                            )
                    created_orders += 1
        except (ValidationError, IntegrityError) as error:
            raise CommandError("Không thể tạo dữ liệu hoạt động mẫu; giao dịch đã được hoàn tác.") from error

        self.stdout.write(self.style.SUCCESS(
            f"Demo customers: created={created_users}, kept={len(DEMO_CUSTOMERS) - created_users}; "
            f"Demo orders: created={created_orders}, kept={kept_orders}."
        ))
