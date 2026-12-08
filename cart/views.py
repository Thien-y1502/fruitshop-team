from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.views.decorators.http import require_POST, require_safe

from . import services
from .forms import QuantityForm
from .models import CartItem
from .validators import parse_object_id, parse_public_uuid


def _object_id(value):
    try:
        return parse_object_id(value)
    except ValidationError as error:
        raise Http404("Không tìm thấy đối tượng.") from error


def _public_uuid(value):
    try:
        return parse_public_uuid(value)
    except ValidationError as error:
        raise Http404("Không tìm thấy đối tượng.") from error


def _owned_item(request, item_ref):
    return get_object_or_404(CartItem, public_id=_public_uuid(item_ref), cart__user_id=request.user.pk)


def _render(request, *, form=None, item_public_id=None, status=200):
    return TemplateResponse(request, "cart/detail.html", {
        "snapshot": services.get_cart_snapshot(actor=request.user),
        "form": form if form is not None else QuantityForm(initial={"quantity": 1}),
        "item_public_id": item_public_id,
    }, status=status)


def _busy_response(error):
    # Do not make another database query while handling a lock failure.
    return HttpResponse(str(error), status=409, content_type="text/plain; charset=utf-8")


@require_safe
@login_required
def detail(request):
    return _render(request)


@require_POST
@login_required
def add(request):
    product_id = _object_id(request.POST.get("product_id"))
    form = QuantityForm(request.POST)
    if not form.is_valid():
        return _render(request, form=form, status=400)
    try:
        services.add_item(actor=request.user, product_id=product_id, quantity=form.cleaned_data["quantity"])
    except services.CartBusyError as error:
        return _busy_response(error)
    except ValidationError as error:
        form.add_error(None, error)
        return _render(request, form=form, status=400)
    return redirect("cart:detail")


@require_POST
@login_required
def update(request, item_ref):
    item = _owned_item(request, item_ref)
    form = QuantityForm(request.POST)
    if not form.is_valid():
        return _render(request, form=form, item_public_id=item.public_id, status=400)
    try:
        services.set_quantity(actor=request.user, item_id=item.pk, quantity=form.cleaned_data["quantity"])
    except services.CartBusyError as error:
        return _busy_response(error)
    except ValidationError as error:
        form.add_error(None, error)
        return _render(request, form=form, item_public_id=item.public_id, status=400)
    return redirect("cart:detail")


@require_POST
@login_required
def remove(request, item_ref):
    item = _owned_item(request, item_ref)
    try:
        services.remove_item(actor=request.user, item_id=item.pk)
    except services.CartBusyError as error:
        return _busy_response(error)
    return redirect("cart:detail")
