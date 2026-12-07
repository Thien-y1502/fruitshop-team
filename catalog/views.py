
from django.core.exceptions import BadRequest
from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from .models import Category, Product


@require_safe
def product_list(request):
    keyword = request.GET.get("q", "").strip()
    category_slug = request.GET.get("category", "").strip()

    if (
        len(keyword) > 100
        or len(category_slug) > 100
        or "\x00" in keyword
        or "\x00" in category_slug
    ):
        # Rendered by the custom 400 page (FR-10).
        raise BadRequest("Tham số tìm kiếm không hợp lệ.")

    products = Product.objects.active().select_related(
        "category"
    )

    if keyword:
        products = products.filter(
            Q(name__icontains=keyword)
            | Q(description__icontains=keyword)
        )

    if category_slug:
        products = products.filter(
            category__slug=category_slug
        )

    products = products.order_by("id")[:100]

    categories = (
        Category.objects
        .filter(products__is_active=True)
        .distinct()
        .order_by("name", "id")
    )

    return render(
        request,
        "catalog/product_list.html",
        {
            "products": products,
            "categories": categories,
            "keyword": keyword,
            "selected_category": category_slug,
        },
    )

@require_safe
def product_detail(request, slug):
    product = get_object_or_404(
        Product.objects.active().select_related("category"),
        slug=slug,
    )

    return render(
        request,
        "catalog/product_detail.html",
        {
            "product": product,
        },
    )