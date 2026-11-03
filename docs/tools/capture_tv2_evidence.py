"""Capture actual local UI using an isolated database and a temporary demo account.

Run from the project root with Playwright installed. Uses Edge on Windows or
Playwright's installed Chromium. Never opens an external site or the user's DB.
"""
import os
import io
import secrets
import sys
import threading
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.dev"


def main():
    import django
    from django.conf import settings

    temporary_db = ROOT / ".venv" / f"tv2-evidence-{secrets.token_hex(8)}.sqlite3"
    temporary_db.parent.mkdir(exist_ok=True)
    settings.DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": temporary_db}}
    settings.TOTP_ENROLLMENT_ENABLED = True
    settings.ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
    django.setup()

    from django.contrib.auth import get_user_model
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.handlers.wsgi import WSGIHandler
    from django.core.management import call_command
    from django.db import connections
    from django.urls import reverse
    from playwright.sync_api import sync_playwright

    from mfa.totp import totp

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, *args):
            return

    output = ROOT / "docs" / "minh-chung" / "tv2"
    output.mkdir(parents=True, exist_ok=True)
    server = None
    try:
        call_command("migrate", verbosity=0, interactive=False)
        password = secrets.token_urlsafe(30)
        user = get_user_model().objects.create_superuser("tv2_demo_staff", password=password)
        authorization_output = io.StringIO()
        call_command("authorize_admin_mfa", str(user.pk), stdout=authorization_output)
        enrollment_token = authorization_output.getvalue().strip()
        server = make_server("127.0.0.1", 0, StaticFilesHandler(WSGIHandler()), handler_class=QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        with sync_playwright() as playwright:
            edge = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
            launch_options = {"headless": True}
            if edge.is_file():
                launch_options["executable_path"] = str(edge)
            browser = playwright.chromium.launch(**launch_options)
            page = browser.new_page(viewport={"width": 1365, "height": 900}, device_scale_factor=1)
            page.goto(base + reverse("admin:login"))
            page.screenshot(path=str(output / "01_dang_nhap_quan_tri.png"), full_page=True)
            page.get_by_role("link", name="Thiết lập thiết bị TOTP lần đầu").click()
            page.get_by_label("Tên đăng nhập").fill("tv2_demo_staff")
            page.get_by_label("Mật khẩu").fill(password)
            page.get_by_label("Mã cho phép đăng ký do người vận hành cấp").fill(enrollment_token)
            page.get_by_role("button", name="Bắt đầu thiết lập").click()
            secret = page.locator("code").first.inner_text()
            page.get_by_label("Mã xác thực 6 số").fill(totp(secret))
            page.get_by_role("button", name="Xác nhận thiết bị và vào quản trị").click()
            page.wait_for_url(base + reverse("admin:index"))
            page.screenshot(path=str(output / "03_trang_quan_tri.png"), full_page=True)
            page.locator("#logout-form button").click()
            page.goto(base + reverse("admin:login"))
            page.get_by_label("Tên đăng nhập").fill("tv2_demo_staff")
            page.get_by_label("Mật khẩu").fill(password)
            import time

            now = time.time()
            valid_codes = {totp(secret, now + offset) for offset in (-30, 0, 30)}
            bad_code = next(f"{i:06d}" for i in range(10) if f"{i:06d}" not in valid_codes)
            page.get_by_label("Mã xác thực 6 số").fill(bad_code)
            page.get_by_role("button", name="Đăng nhập", exact=True).click()
            page.get_by_text("Không thể xác thực.", exact=False).wait_for()
            page.screenshot(path=str(output / "02_sai_totp.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(base + reverse("admin:login"))
            page.screenshot(path=str(output / "04_dang_nhap_390px.png"), full_page=True)
            browser.close()
    finally:
        if server:
            server.shutdown()
            server.server_close()
        connections.close_all()
        # Only the exact isolated file created by this invocation is removed.
        if temporary_db.exists():
            temporary_db.unlink()
    print("Saved four browser screenshots in docs/minh-chung/tv2. No enrollment secret captured.")


if __name__ == "__main__":
    main()
