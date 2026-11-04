"""Regression cases for reviewer findings and 15-character customer policy."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .forms import RegistrationForm
from .models import LoginThrottle, RegistrationEmailOutbox
from .password_policy import validate_customer_password


class CustomerPasswordPolicyTests(TestCase):
    def test_minimum_length_and_four_character_groups(self):
        valid = "Abcdefghij123!x"  # length 15
        validate_customer_password(valid)
        for invalid in ("Abcdefghij12!", "abcdefghijk123!", "ABCDEFGHIJK123!",
                        "Abcdefghijklmno!", "Abcdefghijk12345"):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                validate_customer_password(invalid)

    def test_registration_form_applies_tv1_policy(self):
        form = RegistrationForm({
            "username": "sampleuser", "email": "sample@example.com",
            "password1": "abc123", "password2": "abc123",
        })
        self.assertFalse(form.is_valid())
        self.assertIn("password1", form.errors)

    def test_password_change_form_uses_same_policy(self):
        user = get_user_model().objects.create_user(
            username="pwduser", password="GoodOldPass2026!",
        )
        from .forms import CustomerPasswordChangeForm
        form = CustomerPasswordChangeForm(user, {
            "old_password": "GoodOldPass2026!",
            "new_password1": "alllowercase12345!",
            "new_password2": "alllowercase12345!",
        })
        self.assertFalse(form.is_valid())
        self.assertIn("new_password2", form.errors)


@override_settings(DEBUG=True, TV1_TURNSTILE_SITE_KEY="", TV1_TURNSTILE_SECRET_KEY="",
                   TV1_REQUIRE_TURNSTILE=False)
class RegistrationPrivacyTests(TestCase):
    password = "Abcdefgh12345!xyz"

    def payload(self, username="distinct", email="distinct@example.com"):
        return {
            "username": username, "email": email,
            "password1": self.password, "password2": self.password,
        }

    def test_new_and_existing_username_email_get_same_template_and_status(self):
        User = get_user_model()
        User.objects.create_user(username="already", email="known@example.com", password="ExistingPwd12345!")
        url = reverse("accounts:register")
        first = self.client.post(url, self.payload("fresh", "fresh@example.com"))
        duplicate_name = self.client.post(url, self.payload("ALREADY", "other@example.com"))
        duplicate_email = self.client.post(url, self.payload("other", "KNOWN@example.com"))
        for response in (first, duplicate_name, duplicate_email):
            self.assertEqual(response.status_code, 200)
            self.assertTemplateUsed(response, "accounts/registration_submitted.html")
        self.assertEqual(User.objects.filter(username__iexact="already").count(), 1)
        self.assertEqual(User.objects.filter(email__iexact="known@example.com").count(), 1)
        self.assertEqual(first.context["notice"], duplicate_name.context["notice"])
        self.assertEqual(first.context["notice"], duplicate_email.context["notice"])

    def test_same_registration_identifier_has_a_limit(self):
        url = reverse("accounts:register")
        for _ in range(5):
            self.client.post(url, self.payload("same", "same@example.com"))
        self.assertEqual(get_user_model().objects.filter(username="same").count(), 1)
        self.assertTrue(LoginThrottle.objects.filter(kind="signup_email", locked_until__gt=timezone.now()).exists())

    def test_unverified_user_cannot_authenticate(self):
        self.client.post(reverse("accounts:register"), self.payload())
        user = get_user_model().objects.get(username="distinct")
        self.assertFalse(user.is_active)
        self.assertTrue(RegistrationEmailOutbox.objects.filter(user=user).exists())
        response = self.client.post(reverse("accounts:login"), {
            "username": user.username, "password": self.password,
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_activation_link_cannot_enable_staff(self):
        self.client.post(reverse("accounts:register"), self.payload())
        user = get_user_model().objects.get(username="distinct")
        user.is_staff = True
        user.save(update_fields=["is_staff"])
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        response = self.client.get(reverse("accounts:activate", args=[uid, token]))
        self.assertEqual(response.status_code, 400)
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    @override_settings(DEBUG=False)
    def test_production_registration_fails_closed_without_bot_service(self):
        response = self.client.post(reverse("accounts:register"), self.payload("prod", "prod@example.com"),
                                    HTTP_HOST="testserver")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(get_user_model().objects.filter(username="prod").exists())


@override_settings(DEBUG=True, TV1_TURNSTILE_SITE_KEY="", TV1_TURNSTILE_SECRET_KEY="",
                   TV1_REQUIRE_TURNSTILE=False)
class ActivationEmailWorkerTests(TestCase):
    def test_queued_activation_is_sent_outside_registration_request(self):
        from django.core import mail
        from django.core.management import call_command
        self.client.post(reverse("accounts:register"), {
            "username": "mailnew", "email": "mailnew@example.com",
            "password1": "Abcdefghijk123!", "password2": "Abcdefghijk123!",
        })
        self.assertEqual(RegistrationEmailOutbox.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 0)
        with override_settings(
            TV1_PUBLIC_BASE_URL="http://127.0.0.1:8000",
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        ):
            call_command("send_verification_emails", limit=10, verbosity=0)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("http://127.0.0.1:8000/accounts/activate/", mail.outbox[0].body)

    def test_locked_and_invalid_logins_are_publicly_indistinguishable(self):
        User = get_user_model()
        User.objects.create_user(username="locked", password="GoodPassword12345!")
        url = reverse("accounts:login")
        for _ in range(5):
            self.client.post(url, {"username": "locked", "password": "wrong"})
        locked = self.client.post(url, {"username": "locked", "password": "GoodPassword12345!"})
        missing = self.client.post(url, {"username": "no_such_user", "password": "wrong"})
        self.assertEqual(locked.status_code, missing.status_code)
        self.assertEqual(locked.status_code, 200)
        self.assertContains(locked, "Thông tin đăng nhập không hợp lệ")
        self.assertContains(missing, "Thông tin đăng nhập không hợp lệ")
