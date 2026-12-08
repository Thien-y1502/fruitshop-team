"""Customer-only Orders adapters. Staff mutations remain behind TV2 MFA Admin."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from . import services


def _unavailable(request):
    return TemplateResponse(request, "orders/error.html", {
        "error": "Chưa xác nhận được kết quả xử lý đơn. Vui lòng tải lại hoặc thử lại thao tác.",
    }, status=503)


@require_safe
@login_required
def index(request):
    try:
        page = services.list_orders(actor=request.user, page=request.GET.get("page", "1"))
    except DatabaseError:
        return _unavailable(request)
    return TemplateResponse(request, "orders/list.html", {
        "page": page,
    })


@require_safe
@login_required
def detail(request, order_ref):
    try:
        receipt = services.get_receipt_by_public_id(actor=request.user, public_id=order_ref)
    except DatabaseError:
        return _unavailable(request)
    return TemplateResponse(request, "orders/detail.html", {
        "receipt": receipt, "can_cancel": receipt.status in {"pending", "confirmed"},
    })


@require_POST
@login_required
def cancel(request, order_ref):
    try:
        result = services.cancel_order_by_public_id(actor=request.user, public_id=order_ref, request=request)
    except (services.OrderBusyError, services.OrderConflictError) as error:
        return TemplateResponse(request, "orders/error.html", {"error": error.messages}, status=409)
    except ValidationError as error:
        return TemplateResponse(request, "orders/error.html", {"error": error.messages}, status=400)
    except DatabaseError:
        # Commit acknowledgement may be lost: never promise that stock/status
        # remained unchanged, and do not perform another DB read on this path.
        return _unavailable(request)
    return HttpResponse(status=303, headers={"Location": reverse("orders:detail", args=[result.public_id])})
