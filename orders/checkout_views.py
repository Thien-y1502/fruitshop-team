from uuid import uuid4

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from cart.services import get_cart_snapshot

from . import services
from .forms import CheckoutForm


def _form_response(request, form, *, status, error=None):
    # No follow-up DB read when handling a failed/uncertain transaction.
    return TemplateResponse(request, "orders/checkout_review.html", {
        "form": form, "snapshot": None, "error": error,
    }, status=status)


@require_safe
@login_required
def review(request):
    snapshot = get_cart_snapshot(actor=request.user)
    return TemplateResponse(request, "orders/checkout_review.html", {
        "snapshot": snapshot,
        "form": CheckoutForm(initial={
            "checkout_key": uuid4(), "cart_version": services.cart_fingerprint(snapshot.items),
        }),
    })


@require_POST
@login_required
def place(request):
    form = CheckoutForm(request.POST)
    if not form.is_valid():
        return _form_response(request, form, status=400)
    try:
        result = services.checkout(
            actor=request.user, checkout_key=form.cleaned_data["checkout_key"], request=request,
            cart_version=form.cleaned_data.get("cart_version", ""),
            require_cart_version=True,
        )
    except services.CheckoutBusyError as error:
        return _form_response(request, form, status=409, error=str(error))
    except ValidationError as error:
        form.add_error(None, error)
        return _form_response(request, form, status=400)
    except DatabaseError:
        # Commit may be uncertain. Never claim the order was not created, never
        # expose driver details, and preserve the same key for safe recovery.
        return _form_response(request, form, status=503, error=(
            "Chưa xác nhận được kết quả đặt hàng. Vui lòng thử lại cùng mã Checkout."
        ))
    return HttpResponse(status=303, headers={
        "Location": reverse("checkout:receipt", args=[result.public_id]),
    })


@require_safe
@login_required
def receipt(request, order_ref):
    return TemplateResponse(request, "orders/checkout_receipt.html", {
        "receipt": services.get_receipt_by_public_id(actor=request.user, public_id=order_ref),
    })
