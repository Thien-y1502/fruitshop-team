"""Orders reads and atomic lifecycle mutations; never rewrite order snapshots.

Lock order: distinct Users by PK, Products by PK (cancellation only), Order.
OrderItems are append-only: read them without a locking clause (DR-03).
The User mutex is shared with Checkout and Cart.
Actor-only APIs enforce current permissions; session MFA belongs to TV2 Admin.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import EmptyPage, Paginator
from django.db import OperationalError, connection, models, transaction
from django.http import Http404
from django.utils import timezone

from cart.validators import parse_object_id, parse_quantity
from catalog.models import Product
from catalog.validators import MAX_STOCK

from . import events
from .models import Order, OrderItem
from .validators import parse_public_order_id


class OrderBusyError(ValidationError):
    """Recognized lock failure; transaction has rolled back before this escapes."""


class OrderConflictError(ValidationError):
    """The owner, lines or conditional write changed outside the lock protocol."""


@dataclass(frozen=True, slots=True)
class TransitionResult:
    order_id: int
    public_id: UUID
    status: str
    changed: bool


@dataclass(frozen=True, slots=True)
class OrderSummary:
    order_id: int
    public_id: UUID
    status: str
    status_label: str
    created_at: datetime
    total: Decimal

    @property
    def public_code(self) -> str:
        return f"ORD-{str(self.public_id).split('-', 1)[0].upper()}"


def _active_actor(actor):
    if not getattr(actor, "is_authenticated", False) or getattr(actor, "pk", None) is None:
        raise PermissionDenied("Vui lòng đăng nhập bằng tài khoản đang hoạt động.")
    user = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if user is None:
        raise PermissionDenied("Tài khoản không còn hoạt động.")
    return user


def _staff_permission(actor):
    # Call only on a fresh DB instance: never reuse caller's permission caches.
    if not actor.is_active or not actor.is_staff or not actor.has_perm("orders.change_order"):
        raise PermissionDenied("Bạn không có quyền xử lý đơn hàng.")


def _customer_id(value):
    try:
        return parse_object_id(value)
    except ValidationError as error:
        raise Http404("Không tìm thấy đơn hàng.") from error


def _public_order_id(value):
    try:
        return parse_public_order_id(value)
    except ValidationError as error:
        raise Http404("Không tìm thấy đơn hàng.") from error


def _lock_users(actor_id, owner_id):
    users = {}
    for pk in sorted({actor_id, owner_id}):
        user = get_user_model().objects.select_for_update().filter(pk=pk).first()
        if user is None:
            raise OrderConflictError("Người dùng của đơn hàng đã thay đổi.")
        users[pk] = user
    actor = users[actor_id]
    if not actor.is_active:
        raise PermissionDenied("Tài khoản không còn hoạt động.")
    return actor


@contextmanager
def _lifecycle_transaction():
    try:
        with transaction.atomic():
            yield
    except OperationalError as error:
        code = getattr(error.__cause__, "sqlite_errorcode", None)
        locked = (
            connection.vendor == "sqlite" and isinstance(code, int) and (code & 255) in (5, 6)
        ) or (connection.vendor == "mysql" and bool(error.args) and error.args[0] in (1205, 1213))
        if locked:
            raise OrderBusyError("Đơn hàng đang được xử lý. Vui lòng tải lại hoặc thử lại thao tác.") from error
        raise


def _lock_order(order_id, owner_id):
    order = Order.objects.select_for_update().filter(pk=order_id).first()
    if order is None or order.user_id != owner_id:
        raise OrderConflictError("Chủ sở hữu hoặc đơn hàng đã thay đổi.")
    return order


def _change_status(order, target):
    changed = Order.objects.filter(pk=order.pk, user_id=order.user_id, status=order.status).update(
        status=target, updated_at=timezone.now(),
    )
    if changed != 1:
        raise OrderConflictError("Trạng thái đơn hàng đã thay đổi.")
    order.status = target


def list_orders(*, actor, page=1):
    user = _active_actor(actor)
    number = _customer_id(page)
    # Explicit projection prevents checkout keys from leaking into presentation.
    orders = Order.objects.filter(user_id=user.pk).order_by("-created_at", "-id").values(
        "id", "public_id", "status", "created_at", "total",
    )
    try:
        result = Paginator(orders, 20).page(number)
    except EmptyPage as error:
        raise Http404("Không tìm thấy trang đơn hàng.") from error
    labels = dict(Order.Status.choices)
    result.object_list = [OrderSummary(
        row["id"], row["public_id"], row["status"], labels[row["status"]], row["created_at"], row["total"],
    ) for row in result.object_list]
    return result


def transition_order(*, order_id, actor, target_status, request=None):
    user = _active_actor(actor)
    _staff_permission(user)  # Unauthorized staff must not probe order existence.
    selected_id = parse_object_id(order_id)
    sources = {"confirmed": "pending", "shipped": "confirmed", "completed": "shipped"}
    if not isinstance(target_status, str) or target_status not in sources:
        raise ValidationError("Trạng thái đích không hợp lệ.")
    owner_id = Order.objects.filter(pk=selected_id).values_list("user_id", flat=True).first()
    if owner_id is None:
        raise ValidationError("Không tìm thấy đơn hàng.")
    with _lifecycle_transaction():
        current_actor = _lock_users(user.pk, owner_id)
        order = _lock_order(selected_id, owner_id)
        _staff_permission(current_actor)
        if order.status == target_status:
            return TransitionResult(order.pk, order.public_id, order.status, False)
        if order.status != sources[target_status]:
            raise ValidationError("Không thể chuyển đơn hàng theo quy trình này.")
        _change_status(order, target_status)
        events.record_order_transition(actor=current_actor, order=order, **events.request_kwargs(request))
    return TransitionResult(order.pk, order.public_id, order.status, True)


def _line_set(order_id):
    # Runtime grants are SELECT/INSERT only. MySQL locking reads would require
    # extra privileges. The locked owner/Order serialize lifecycle operations;
    # compare immutable lines again to reject changes outside that protocol.
    query = OrderItem.objects.filter(order_id=order_id).order_by("pk")
    return list(query.values_list("pk", "product_id", "quantity"))


def _refund(quantities):
    for product_id in sorted(quantities):
        quantity = quantities[product_id]
        changed = Product.objects.filter(pk=product_id, stock__lte=MAX_STOCK - quantity).update(
            stock=models.F("stock") + quantity, updated_at=timezone.now(),
        )
        if changed != 1:
            raise OrderConflictError("Tồn kho đã thay đổi, chưa thể xác nhận kết quả hủy.")


def _cancel_owned_order(*, user, selected_id, owner_id, request=None):
    with _lifecycle_transaction():
        current_actor = _lock_users(user.pk, owner_id)
        initial = Order.objects.filter(pk=selected_id).first()
        if initial is None or initial.user_id != owner_id:
            raise OrderConflictError("Chủ sở hữu hoặc đơn hàng đã thay đổi.")
        if initial.status == Order.Status.CANCELLED:
            order = _lock_order(selected_id, owner_id)
            if order.status != Order.Status.CANCELLED:
                raise OrderConflictError("Trạng thái đơn hàng đã thay đổi.")
            return TransitionResult(order.pk, order.public_id, order.status, False)
        if initial.status not in {Order.Status.PENDING, Order.Status.CONFIRMED}:
            raise ValidationError("Chỉ có thể hủy đơn đang chờ hoặc đã xác nhận.")
        before = _line_set(selected_id)
        if not before:
            raise ValidationError("Đơn hàng không có dòng sản phẩm hợp lệ.")
        quantities = {}
        for _, product_id, quantity in before:
            quantities[product_id] = quantities.get(product_id, 0) + parse_quantity(quantity)
        products = {}
        for product_id in sorted(quantities):
            product = Product.objects.select_for_update().filter(pk=product_id).first()
            if product is None:
                raise OrderConflictError("Sản phẩm của đơn hàng đã thay đổi.")
            products[product_id] = product
        order = _lock_order(selected_id, owner_id)
        if order.status != initial.status or _line_set(selected_id) != before:
            raise OrderConflictError("Trạng thái hoặc các dòng đơn hàng đã thay đổi.")
        for product_id, product in products.items():
            if (isinstance(product.stock, bool) or not isinstance(product.stock, int)
                    or not 0 <= product.stock <= MAX_STOCK
                    or product.stock + quantities[product_id] > MAX_STOCK):
                raise ValidationError("Tồn kho sau hoàn vượt giới hạn cho phép.")
        _refund(quantities)
        _change_status(order, Order.Status.CANCELLED)
        events.record_order_transition(actor=current_actor, order=order, **events.request_kwargs(request))
    return TransitionResult(order.pk, order.public_id, order.status, True)


def cancel_order(*, order_id, actor, request=None):
    user = _active_actor(actor)
    selected_id = _customer_id(order_id)
    owner_id = Order.objects.filter(pk=selected_id, user_id=user.pk).values_list("user_id", flat=True).first()
    if owner_id is None:
        raise Http404("Không tìm thấy đơn hàng.")
    return _cancel_owned_order(user=user, selected_id=selected_id, owner_id=owner_id, request=request)


def cancel_order_by_public_id(*, public_id, actor, request=None):
    user = _active_actor(actor)
    selected_public_id = _public_order_id(public_id)
    row = Order.objects.filter(public_id=selected_public_id, user_id=user.pk).values_list("pk", "user_id").first()
    if row is None:
        raise Http404("Không tìm thấy đơn hàng.")
    selected_id, owner_id = row
    return _cancel_owned_order(user=user, selected_id=selected_id, owner_id=owner_id, request=request)
