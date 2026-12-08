"""FR-04/SR-09/SR-10: owned cart operations, never inventory reservations.

Mutation lock order: User -> Cart -> Product -> CartItem. Future checkout must
use the same order, sorting Product IDs when multiple products are involved.
Snapshot values are estimates, never checkout authorization or price snapshots.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, connection, transaction
from django.http import Http404

from catalog.models import Product

from .models import Cart, CartItem
from .validators import parse_object_id, parse_quantity


class CartBusyError(Exception):
    """A known lock conflict rolled back the operation; never auto-retry add."""


@dataclass(frozen=True, slots=True)
class CartLine:
    item_id: int
    public_id: UUID
    product_id: int
    name: str
    slug: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    stock: int
    is_active: bool
    issues: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CartSnapshot:
    cart_id: int | None
    items: tuple[CartLine, ...]
    total: Decimal

    @property
    def has_unavailable_items(self):
        return any(line.issues for line in self.items)


def _object_id(value):
    try:
        return parse_object_id(value)
    except ValidationError as error:
        raise Http404("Không tìm thấy đối tượng.") from error


def _active_user(actor, *, lock=False):
    if not getattr(actor, "is_authenticated", False) or getattr(actor, "pk", None) is None:
        raise PermissionDenied("Vui lòng đăng nhập bằng tài khoản đang hoạt động.")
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
def _mutation():
    try:
        with transaction.atomic():
            yield
    except OperationalError as error:
        if _is_lock_conflict(error):
            raise CartBusyError("Giỏ hàng đang được cập nhật. Vui lòng thử lại.") from error
        raise


def _lock_cart(user, *, create=False):
    cart = Cart.objects.select_for_update().filter(user_id=user.pk).first()
    if cart is None:
        if not create:
            raise Http404("Không tìm thấy dòng giỏ hàng.")
        # The locked User exists even before a Cart does, serializing first-add.
        cart = Cart.objects.create(user=user)
    return cart


def _lock_product(product_id):
    product = Product.objects.select_for_update().filter(pk=product_id).first()
    if product is None:
        raise Http404("Không tìm thấy sản phẩm.")
    return product


def _lock_owned_item(cart, item_id):
    product_id = CartItem.objects.filter(pk=item_id, cart_id=cart.pk).values_list("product_id", flat=True).first()
    if product_id is None:
        raise Http404("Không tìm thấy dòng giỏ hàng.")
    product = _lock_product(product_id)
    item = CartItem.objects.select_for_update().filter(
        pk=item_id, cart_id=cart.pk, product_id=product.pk
    ).first()
    if item is None:
        raise Http404("Không tìm thấy dòng giỏ hàng.")
    return item, product


def _check_stock(product, quantity):
    if quantity > product.stock:
        raise ValidationError("Số lượng vượt tồn kho hiện tại.", code="insufficient_stock")


def _touch_cart(cart):
    # Saving only an Item does not run Cart.updated_at's auto_now.
    cart.save(update_fields=["updated_at"])


def get_cart_snapshot(*, actor, cart_id=None):
    selected_id = None if cart_id is None else _object_id(cart_id)
    user = _active_user(actor)
    carts = Cart.objects.filter(user_id=user.pk)
    if selected_id is not None:
        carts = carts.filter(pk=selected_id)
    cart = carts.first()
    if cart is None:
        if selected_id is not None:
            raise Http404("Không tìm thấy giỏ hàng.")
        return CartSnapshot(None, (), Decimal("0.00"))
    lines = []
    for item in CartItem.objects.filter(cart_id=cart.pk).select_related("product"):
        product = item.product
        issues = []
        if not product.is_active:
            issues.append("inactive")
        if item.quantity > product.stock:
            issues.append("insufficient_stock")
        lines.append(CartLine(
            item_id=item.pk, public_id=item.public_id, product_id=product.pk, name=product.name, slug=product.slug,
            quantity=item.quantity, unit_price=product.price, line_total=product.price * item.quantity,
            stock=product.stock, is_active=product.is_active, issues=tuple(issues),
        ))
    return CartSnapshot(cart.pk, tuple(lines), sum((line.line_total for line in lines), Decimal("0.00")))


def add_item(*, actor, product_id, quantity):
    product_id = _object_id(product_id)
    amount = parse_quantity(quantity)
    with _mutation():
        user = _active_user(actor, lock=True)
        cart = _lock_cart(user, create=True)
        product = _lock_product(product_id)
        if not product.is_active:
            raise ValidationError("Sản phẩm đã ngừng kinh doanh.", code="inactive")
        item = CartItem.objects.select_for_update().filter(cart_id=cart.pk, product_id=product.pk).first()
        target = parse_quantity(amount + (item.quantity if item else 0))
        _check_stock(product, target)
        if item is None:
            item = CartItem.objects.create(cart=cart, product=product, quantity=target)
        else:
            item.quantity = target
            item.save(update_fields=["quantity", "updated_at"])
        _touch_cart(cart)
    return item


def set_quantity(*, actor, item_id, quantity):
    item_id = _object_id(item_id)
    with _mutation():
        user = _active_user(actor, lock=True)
        cart = _lock_cart(user)
        item, product = _lock_owned_item(cart, item_id)
        target = parse_quantity(quantity)
        if not product.is_active and target >= item.quantity:
            raise ValidationError("Sản phẩm ngừng kinh doanh chỉ được giảm số lượng hoặc xóa.", code="inactive")
        _check_stock(product, target)
        item.quantity = target
        item.save(update_fields=["quantity", "updated_at"])
        _touch_cart(cart)
    return item


def remove_item(*, actor, item_id):
    item_id = _object_id(item_id)
    with _mutation():
        user = _active_user(actor, lock=True)
        cart = _lock_cart(user)
        item, _ = _lock_owned_item(cart, item_id)
        item.delete()
        _touch_cart(cart)
