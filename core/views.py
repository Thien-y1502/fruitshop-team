import os

from django.http import JsonResponse
from django.shortcuts import render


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
