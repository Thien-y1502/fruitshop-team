"""Checkout and the public Orders service facade.

Lock order shared with Cart: User -> Cart -> Products in PK order -> CartItems
in PK order. Never use a CartSnapshot to authorize stock/prices. A committed
user/key pair always replays before reading the cart or counting pending orders.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import hmac
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, connection, models, transaction
from django.http import Http404
from django.utils import timezone

from cart.models import Cart, CartItem
from cart.validators import parse_object_id, parse_quantity
from catalog.models import Product
from catalog.validators import MAX_STOCK

from . import events
from .models import Order, OrderItem
from .validators import parse_checkout_key, parse_public_order_id, validate_total, validate_unit_price
from .lifecycle import (OrderBusyError, OrderConflictError, TransitionResult,
                        cancel_order, cancel_order_by_public_id, list_orders, transition_order)


class CheckoutBusyError(Exception):
    """A known lock conflict rolled back the operation; retry the same key."""


@dataclass(frozen=True, slots=True)
class CheckoutResult:
    order_id: int
    created: bool
    public_id: UUID


@dataclass(frozen=True, slots=True)
class ReceiptLine:
    product_id: int
    product_name: str
    product_slug: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal


@dataclass(frozen=True, slots=True)
class Receipt:
    order_id: int
    public_id: UUID
    status: str
    status_label: str
    created_at: datetime
    total: Decimal
    items: tuple[ReceiptLine, ...]

    @property
    def public_code(self) -> str:
        return f"ORD-{str(self.public_id).split('-', 1)[0].upper()}"


def _authenticated(actor):
    if not getattr(actor, "is_authenticated", False) or getattr(actor, "pk", None) is None:
        raise PermissionDenied("Vui lòng đăng nhập bằng tài khoản đang hoạt động.")


def _active_user(actor, *, lock=False):
    _authenticated(actor)
    users = get_user_model().objects.all()
    if lock:
        users = users.select_for_update()
    user = users.filter(pk=actor.pk, is_active=True).first()
    if user is None:
        raise PermissionDenied("Vui lòng đăng nhập bằng tài khoản đang hoạt động.")
    return user


def _is_lock_conflict(error):
    if connection.vendor == "sqlite":
        code = getattr(error.__cause__, "sqlite_errorcode", None)
        return isinstance(code, int) and (code & 255) in (5, 6)
    if connection.vendor == "mysql":
        return bool(error.args) and error.args[0] in (1205, 1213)
    return False


@contextmanager
def _checkout_transaction():
    try:
        with transaction.atomic():
            yield
    except OperationalError as error:
        if _is_lock_conflict(error):
            raise CheckoutBusyError("Checkout đang được xử lý. Vui lòng thử lại cùng mã Checkout.") from error
        raise


def _lock_cart(user):
    cart = Cart.objects.select_for_update().filter(user_id=user.pk).first()
    if cart is None:
        raise ValidationError("Giỏ hàng đang trống.", code="empty_cart")
    return cart


def _lock_cart_lines(cart):
    before = list(CartItem.objects.filter(cart_id=cart.pk).order_by("pk").values_list("pk", "product_id"))
    if not before:
        raise ValidationError("Giỏ hàng đang trống.", code="empty_cart")
    products = {}
    for product_id in sorted({product_id for _, product_id in before}):
        product = Product.objects.select_for_update().filter(pk=product_id).first()
        if product is None:
            raise ValidationError("Sản phẩm trong giỏ không còn khả dụng.", code="unavailable_product")
        products[product_id] = product
    items = []
    for item_id, product_id in before:
        item = CartItem.objects.select_for_update().filter(pk=item_id, cart_id=cart.pk, product_id=product_id).first()
        if item is None:
            raise ValidationError("Giỏ hàng đã thay đổi. Vui lòng kiểm tra lại.", code="cart_changed")
        items.append(item)
    after = list(CartItem.objects.filter(cart_id=cart.pk).order_by("pk").values_list("pk", "product_id"))
    if after != before:
        raise ValidationError("Giỏ hàng đã thay đổi. Vui lòng kiểm tra lại.", code="cart_changed")
    return items, products


def _prepare_lines(items, products):
    lines = []
    for item in items:
        product = products[item.product_id]
        quantity = parse_quantity(item.quantity)
        if not product.is_active:
            raise ValidationError("Có sản phẩm đã ngừng kinh doanh trong giỏ.", code="inactive")
        if isinstance(product.stock, bool) or not isinstance(product.stock, int) or not 0 <= product.stock <= MAX_STOCK:
            raise ValidationError("Tồn kho sản phẩm không hợp lệ.", code="invalid_stock")
        if quantity > product.stock:
            raise ValidationError("Có sản phẩm không đủ tồn kho.", code="insufficient_stock")
        validate_unit_price(product.price)
        line = OrderItem(
            product=product, product_name=product.name, product_slug=product.slug,
            unit_price=product.price, quantity=quantity,
        )
        # Validate every snapshot before the first order write. The Order FK is
        # assigned after creating the real parent inside this same transaction.
        line.full_clean(exclude={"order"})
        lines.append(line)
    return lines


def _save_order_items(order, lines):
    for line in lines:
        line.order = order
    OrderItem.objects.bulk_create(lines)


def _deduct_stock(lines):
    for line in sorted(lines, key=lambda line: line.product_id):
        changed = Product.objects.filter(
            pk=line.product_id, is_active=True, stock__gte=line.quantity
        ).update(stock=models.F("stock") - line.quantity, updated_at=timezone.now())
        if changed != 1:
            raise ValidationError("Sản phẩm không còn đủ điều kiện đặt hàng.", code="inventory_changed")


def _clear_cart(cart, items):
    _, deleted = CartItem.objects.filter(cart_id=cart.pk, pk__in=[item.pk for item in items]).delete()
    if deleted.get(CartItem._meta.label, 0) != len(items):
        raise ValidationError("Giỏ hàng đã thay đổi. Vui lòng kiểm tra lại.", code="cart_changed")
    cart.save(update_fields=["updated_at"])


def cart_fingerprint(lines):
    """HMAC of (product, quantity, unit price) for every line: what the customer saw on review."""
    from django.utils.crypto import salted_hmac

    parts = sorted(f"{line.product_id}:{int(line.quantity)}:{Decimal(line.unit_price):.2f}" for line in lines)
    return salted_hmac("orders.cart_version", ";".join(parts), algorithm="sha256").hexdigest()


def checkout(*, actor, checkout_key, request=None, cart_version="", require_cart_version=False):
    _authenticated(actor)
    key = parse_checkout_key(checkout_key)
    with _checkout_transaction():
        user = _active_user(actor, lock=True)
        existing = Order.objects.filter(user_id=user.pk, checkout_key=key).first()
        if existing is not None:
            return CheckoutResult(existing.pk, False, existing.public_id)
        cart = _lock_cart(user)
        items, products = _lock_cart_lines(cart)
        lines = _prepare_lines(items, products)
        if require_cart_version and not cart_version:
            raise ValidationError("Vui lòng xem lại giỏ hàng trước khi đặt.", code="missing_cart_version")
        if cart_version and not (
            isinstance(cart_version, str)
            and cart_version.isascii()
            and hmac.compare_digest(cart_fingerprint(lines), cart_version)
        ):
            # Prices or lines changed after the review page: nothing is written (FR-05).
            raise ValidationError("Giá hoặc giỏ hàng đã thay đổi. Vui lòng kiểm tra lại trước khi đặt.",
                                  code="cart_changed")
        if Order.objects.filter(user_id=user.pk, status=Order.Status.PENDING).count() >= 5:
            raise ValidationError("Bạn đã có tối đa 5 đơn đang chờ xác nhận.", code="pending_limit")
        total = sum((line.line_total for line in lines), Decimal("0.00"))
        validate_total(total)
        order = Order(user=user, checkout_key=key, status=Order.Status.PENDING, total=total)
        order.full_clean()
        order.save(force_insert=True)
        _save_order_items(order, lines)
        _deduct_stock(lines)
        _clear_cart(cart, items)
        events.record_order_placed(actor=user, order=order, **events.request_kwargs(request))
    return CheckoutResult(order.pk, True, order.public_id)


def _build_receipt(order):
    lines = tuple(ReceiptLine(
        product_id=line.product_id, product_name=line.product_name, product_slug=line.product_slug,
        unit_price=line.unit_price, quantity=line.quantity, line_total=line.line_total,
    ) for line in order.items.all())
    return Receipt(
        order.pk, order.public_id, order.status, order.get_status_display(),
        order.created_at, order.total, lines,
    )


def get_receipt(*, actor, order_id):
    _authenticated(actor)
    try:
        selected_id = parse_object_id(order_id)
    except ValidationError as error:
        raise Http404("Không tìm thấy đơn hàng.") from error
    user = _active_user(actor)
    order = Order.objects.filter(pk=selected_id, user_id=user.pk).prefetch_related("items").first()
    if order is None:
        raise Http404("Không tìm thấy đơn hàng.")
    return _build_receipt(order)


def get_receipt_by_public_id(*, actor, public_id):
    _authenticated(actor)
    try:
        selected_id = parse_public_order_id(public_id)
    except ValidationError as error:
        raise Http404("Không tìm thấy đơn hàng.") from error
    user = _active_user(actor)
    order = Order.objects.filter(public_id=selected_id, user_id=user.pk).prefetch_related("items").first()
    if order is None:
        raise Http404("Không tìm thấy đơn hàng.")
    return _build_receipt(order)
