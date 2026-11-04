"""TV1 functional tests, updated for account-level limits and verified signup."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from audit.models import AuditEvent, AuditMinuteCounter
from .models import LoginThrottle, RegistrationEmailOutbox


class TV1AuthenticationTests(TestCase):
    username = "fruitbuyer"
    correct_password = "G00dPassphrase2026!"

    def setUp(self):
        self.User = get_user_model()
        self.user = self.User.objects.create_user(
            username=self.username, email="fruitbuyer@example.com",
            password=self.correct_password,
        )
        self.ip = "203.0.113.42"
        self.login_url = reverse("accounts:login")

    def attempt(self, username, password, **extra):
        return self.client.post(self.login_url,
                                {"username": username, "password": password},
                                REMOTE_ADDR=self.ip, **extra)

    @override_settings(DEBUG=True, TV1_TURNSTILE_SITE_KEY="",
                       TV1_TURNSTILE_SECRET_KEY="", TV1_REQUIRE_TURNSTILE=False)
    def test_registration_requires_email_activation_and_hashes_password(self):
        response = self.client.post(reverse("accounts:register"), {
            "username": "orangefan", "email": "orangefan@example.com",
            "password1": "DifferentLongP4ssword!", "password2": "DifferentLongP4ssword!",
        }, REMOTE_ADDR="192.0.2.4")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/registration_submitted.html")
        user = self.User.objects.get(username="orangefan")
        self.assertFalse(user.is_active)
        self.assertTrue(user.check_password("DifferentLongP4ssword!"))
        self.assertNotEqual(user.password, "DifferentLongP4ssword!")
        self.assertTrue(RegistrationEmailOutbox.objects.filter(user=user).exists())
        self.assertFalse(AuditEvent.objects.filter(event=AuditEvent.Event.REGISTER, actor=user).exists())
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        activation_url = reverse("accounts:activate", args=[uid, token])
        self.assertEqual(self.client.get(activation_url).status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)  # GET/prefetch must not activate
        self.assertRedirects(self.client.post(activation_url), self.login_url)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.REGISTER, actor=user).exists())

    @override_settings(DEBUG=True, TV1_TURNSTILE_SITE_KEY="",
                       TV1_TURNSTILE_SECRET_KEY="", TV1_REQUIRE_TURNSTILE=False)
    def test_duplicate_username_case_insensitive_is_not_disclosed(self):
        payload = {
            "username": "FRUITBUYER", "email": "new@example.com",
            "password1": "DifferentLongP4ssword!", "password2": "DifferentLongP4ssword!",
        }
        response = self.client.post(reverse("accounts:register"), payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.User.objects.count(), 1)
        self.assertNotContains(response, "đã được sử dụng")
        self.assertTemplateUsed(response, "accounts/registration_submitted.html")

    def test_login_and_logout_audited(self):
        response = self.attempt(self.username, self.correct_password)
        self.assertRedirects(response, reverse("accounts:dashboard"))
        self.assertTrue(AuditEvent.objects.filter(
            event=AuditEvent.Event.LOGIN_SUCCESS, actor=self.user).exists())
        self.assertTrue(self.client.session.get("_auth_user_id"))
        response = self.client.post(reverse("accounts:logout"), REMOTE_ADDR=self.ip)
        self.assertRedirects(response, self.login_url)
        self.assertFalse(self.client.session.get("_auth_user_id"))
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.LOGOUT, actor=self.user).exists())

    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(self.client.session.get("_auth_user_id"))

    def test_failed_attempts_are_hashed_and_never_store_passwords(self):
        response = self.attempt(self.username, "WrongPassword987!", HTTP_USER_AGENT="TV1 test browser")
        self.assertEqual(response.status_code, 200)
        event = AuditEvent.objects.get(event=AuditEvent.Event.LOGIN_FAILED)
        self.assertEqual(event.ip_address, self.ip)
        self.assertIsNone(event.actor)
        self.assertEqual(event.username, "")
        self.assertEqual(len(event.identifier_hash), 64)
        self.assertEqual(event.user_agent, "")
        self.assertNotIn("WrongPassword987!", str(event.__dict__))
        self.assertEqual(LoginThrottle.objects.filter(kind="account").count(), 1)

    def test_five_bad_passwords_lock_account_even_after_ip_change(self):
        for _ in range(5):
            self.assertEqual(self.attempt(self.username, "WrongPassword987!").status_code, 200)
        response = self.client.post(self.login_url,
                                    {"username": self.username, "password": self.correct_password},
                                    REMOTE_ADDR="192.0.2.91")
        self.assertEqual(response.status_code, 200)  # Generic to deter enumeration
        self.assertFalse(self.client.session.get("_auth_user_id"))
        self.assertTrue(AuditMinuteCounter.objects.filter(event="login_blocked").exists())

    def test_lockout_expires_and_legitimate_login_recovers(self):
        for _ in range(5):
            self.attempt(self.username, "WrongPassword987!")
        LoginThrottle.objects.filter(kind="account").update(
            locked_until=timezone.now() - timedelta(minutes=1),
            window_started_at=timezone.now() - timedelta(minutes=20),
        )
        self.assertRedirects(self.attempt(self.username, self.correct_password),
                             reverse("accounts:dashboard"))
        self.assertEqual(LoginThrottle.objects.filter(kind="account").count(), 0)

    def test_many_bad_usernames_same_proxy_do_not_block_customer(self):
        for i in range(20):
            response = self.attempt(f"unknown_user_{i}", "WrongPassword987!")
            self.assertEqual(response.status_code, 200)
        # All requests have the same REMOTE_ADDR (Azure shared proxy), but
        # the unrelated legitimate customer must still be able to login.
        self.assertRedirects(self.attempt(self.username, self.correct_password),
                             reverse("accounts:dashboard"))
        self.assertEqual(LoginThrottle.objects.filter(kind="ip").count(), 0)
        self.assertTrue(AuditMinuteCounter.objects.filter(event="unknown_login_failure").exists())

    def test_forwarded_for_ignored_without_trusted_proxy(self):
        self.attempt(self.username, "WrongPassword987!", HTTP_X_FORWARDED_FOR="8.8.8.8")
        event = AuditEvent.objects.get(event=AuditEvent.Event.LOGIN_FAILED)
        self.assertEqual(event.ip_address, self.ip)

    def test_external_next_redirect_rejected(self):
        response = self.client.post(
            self.login_url + "?next=https://evil.example/path",
            {"username": self.username, "password": self.correct_password,
             "next": "https://evil.example/path"},
        )
        self.assertRedirects(response, reverse("accounts:dashboard"))

    def test_password_change_keeps_session_and_logs(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("accounts:password_change"), {
            "old_password": self.correct_password,
            "new_password1": "ANewGoodPassphrase2026!",
            "new_password2": "ANewGoodPassphrase2026!",
        })
        self.assertRedirects(response, reverse("accounts:dashboard"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("ANewGoodPassphrase2026!"))
        self.assertTrue(self.client.session.get("_auth_user_id"))
        self.assertTrue(AuditEvent.objects.filter(
            event=AuditEvent.Event.PASSWORD_CHANGED, actor=self.user,
        ).exists())

    def test_csrf_required_on_login_and_logout(self):
        strict_client = Client(enforce_csrf_checks=True)
        response = strict_client.post(self.login_url, {
            "username": self.username, "password": self.correct_password,
        })
        self.assertEqual(response.status_code, 403)
        strict_client.force_login(self.user)
        self.assertEqual(strict_client.post(reverse("accounts:logout")).status_code, 403)
