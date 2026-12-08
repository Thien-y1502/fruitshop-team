from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from catalog.models import Category, Product


@require_safe
def home(request):
    categories = (
        Category.objects.filter(products__is_active=True)
        .annotate(
            active_product_count=Count(
                "products",
                filter=Q(products__is_active=True),
                distinct=True,
            )
        )
        .order_by("name", "id")
    )
    featured_products = (
        Product.objects.active()
        .filter(stock__gt=0)
        .select_related("category")
        .order_by("id")[:8]
    )
    return render(
        request,
        "home.html",
        {
            "categories": categories,
            "featured_products": featured_products,
        },
    )


@require_safe
def health(request):
    return JsonResponse({"status": "ok"})


def csrf_failure(request, reason=""):
    return render(
        request,
        "csrf_failure.html",
        status=403,
    )


@require_safe
def robots_txt(request):
    return HttpResponse(
        "User-agent: *\nDisallow: /\n",
        content_type="text/plain; charset=utf-8",
    )
