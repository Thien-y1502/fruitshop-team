import os
from django.http import JsonResponse
from django.shortcuts import render
from django.http import HttpResponse
from django.views.decorators.http import require_safe

def home(request):
    return render(request, "home.html", {"version": os.environ.get("APP_VERSION", "dev")})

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
