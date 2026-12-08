import base64
import io
import json
import os
import sys
import time
from datetime import timedelta
from types import ModuleType, SimpleNamespace
from unittest import mock

from django.contrib import admin
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.exceptions import ImproperlyConfigured, PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from config.settings.admin_security import admin_url_from_env
from dbsec.crypto import decrypt_text, encrypt_text
from dbsec.privileges import FORBIDDEN, runtime_grants
from mfa.events import record_event
from mfa.forms import CustomerAuthenticationForm, StaffCredentialsForm
from mfa.models import AuthenticationAttempt, TOTPDevice, TOTPEnrollmentGrant
from mfa.services import (MFA_SESSION_KEY, PENDING_SESSION_KEY, bucket_key, consume_code,
                          mark_verified, reserve_attempts)
from mfa.shop_admin import OrderAdmin, register_shop_admin
from mfa.totp import generate_secret, hotp, matching_step, provisioning_uri, totp
from mfa.views import ERROR

User = get_user_model()
PASSWORD = "Local-test-phrase!6048"
SECRET = base64.b32encode(b"12345678901234567890").decode()
NOW = 1234567890


class TOTPAlgorithmTests(SimpleTestCase):
    def test_rfc6238_appendix_b_all_vectors_and_algorithms(self):
        vectors = (
            (59, "94287082", "46119246", "90693936"),
            (1111111109, "07081804", "68084774", "25091201"),
            (1111111111, "14050471", "67062674", "99943326"),
            (1234567890, "89005924", "91819424", "93441116"),
            (2000000000, "69279037", "90698825", "38618901"),
            (20000000000, "65353130", "77737706", "47863826"),
        )
        keys = (b"12345678901234567890", b"12345678901234567890123456789012",
                b"1234567890123456789012345678901234567890123456789012345678901234")
        for timestamp, *expected in vectors:
            for algorithm, key, code in zip(("sha1", "sha256", "sha512"), keys, expected):
                with self.subTest(timestamp=timestamp, algorithm=algorithm):
                    self.assertEqual(totp(base64.b32encode(key).decode(), timestamp, digits=8, algorithm=algorithm), code)

    def test_rfc4226_hotp_vectors(self):
        for counter, code in enumerate(("755224", "287082", "359152", "969429", "338314", "254676",
                                        "287922", "162583", "399871", "520489")):
            self.assertEqual(hotp(SECRET, counter), code)

    def test_accepts_current_step(self):
        self.assertEqual(matching_step(SECRET, totp(SECRET, NOW), timestamp=NOW), NOW // 30)

    def test_accepts_previous_step(self):
        self.assertEqual(matching_step(SECRET, totp(SECRET, NOW - 30), timestamp=NOW), NOW // 30 - 1)

    def test_accepts_next_step(self):
        self.assertEqual(matching_step(SECRET, totp(SECRET, NOW + 30), timestamp=NOW), NOW // 30 + 1)

    def test_rejects_outside_window(self):
        for offset in (-60, 60):
            self.assertIsNone(matching_step(SECRET, totp(SECRET, NOW + offset), timestamp=NOW))

    def test_rejects_used_step(self):
        self.assertIsNone(matching_step(SECRET, totp(SECRET, NOW), timestamp=NOW, last_step=NOW // 30))

    def test_rejects_malformed_or_unicode_codes(self):
        for code in ("", "12345", "1234567", "１２３４５６", "123456\n", 123456, None):
            with self.subTest(code=code):
                self.assertIsNone(matching_step(SECRET, code, timestamp=NOW))

    def test_compares_all_three_steps(self):
        import hmac
        with mock.patch("mfa.totp.hmac.compare_digest", wraps=hmac.compare_digest) as compare:
            matching_step(SECRET, totp(SECRET, NOW), timestamp=NOW)
        self.assertEqual(compare.call_count, 3)

    def test_secret_is_random_160_bit_base32(self):
        first, second = generate_secret(), generate_secret()
        self.assertEqual(len(base64.b32decode(first)), 20)
        self.assertNotEqual(first, second)

    def test_uri_escapes_label_and_has_authenticator_parameters(self):
        uri = provisioning_uri(SECRET, "staff+demo")
        self.assertIn("Vuon%20Qua%20Viet%3Astaff%2Bdemo", uri)
        self.assertIn("issuer=Vuon+Qua+Viet", uri)
        self.assertIn("algorithm=SHA1&digits=6&period=30", uri)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class MFATestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user("staff", password=PASSWORD, is_staff=True)
        cls.other_staff = User.objects.create_user("staff2", password=PASSWORD, is_staff=True)
        cls.customer = User.objects.create_user("customer", password=PASSWORD)
        cls.superuser = User.objects.create_superuser("rootstaff", password=PASSWORD)
        cls.device = TOTPDevice.objects.create(user=cls.staff, encrypted_secret=encrypt_text(SECRET))

    def setUp(self):
        self.login_url = reverse("admin:login")
        self.index_url = reverse("admin:index")
        self.enroll_url = reverse("admin:mfa_enroll")

    def do_login(self, code=None, **extra):
        payload = {"username": self.staff.username, "password": PASSWORD, "code": code or totp(SECRET)}
        payload.update(extra)
        return self.client.post(self.login_url, payload)

    def verified_login(self, user=None, client=None):
        user, client = user or self.staff, client or self.client
        device, _ = TOTPDevice.objects.get_or_create(user=user, defaults={"encrypted_secret": encrypt_text(generate_secret())})
        client.force_login(user)
        request = SimpleNamespace(session=client.session)
        mark_verified(request, user, device)
        request.session.save()


class DeviceTests(MFATestBase):
    def test_device_secret_is_encrypted(self):
        self.assertNotIn(SECRET, self.device.encrypted_secret)
        self.assertEqual(decrypt_text(self.device.encrypted_secret), SECRET)

    def test_correct_code_consumed_once(self):
        self.assertTrue(consume_code(self.device, totp(SECRET, NOW), timestamp=NOW))
        self.assertFalse(consume_code(self.device, totp(SECRET, NOW), timestamp=NOW))

    def test_stale_device_cannot_replay(self):
        stale = TOTPDevice.objects.get(pk=self.device.pk)
        self.assertTrue(consume_code(self.device, totp(SECRET, NOW), timestamp=NOW))
        self.assertFalse(consume_code(stale, totp(SECRET, NOW), timestamp=NOW))

    def test_stale_device_cannot_use_replaced_secret(self):
        TOTPDevice.objects.filter(pk=self.device.pk).update(encrypted_secret=encrypt_text(generate_secret()))
        self.assertFalse(consume_code(self.device, totp(SECRET, NOW), timestamp=NOW))

    def test_later_code_is_accepted(self):
        consume_code(self.device, totp(SECRET, NOW), timestamp=NOW)
        self.assertTrue(consume_code(self.device, totp(SECRET, NOW + 30), timestamp=NOW + 30))

    def test_disabled_device_rejected(self):
        TOTPDevice.objects.filter(pk=self.device.pk).update(is_active=False)
        self.assertFalse(consume_code(self.device, totp(SECRET, NOW), timestamp=NOW))

    def test_corrupted_secret_fails_closed(self):
        self.device.encrypted_secret = "broken-ciphertext"
        self.device.save()
        self.assertFalse(consume_code(self.device, totp(SECRET, NOW), timestamp=NOW))


class AdminLoginTests(MFATestBase):
    def test_valid_login_goes_directly_to_admin_and_rotates_session(self):
        session = self.client.session
        session["prelogin"] = "value"
        session.save()
        old = session.session_key
        self.assertRedirects(self.do_login(), self.index_url)
        self.assertNotEqual(self.client.session.session_key, old)
        self.assertIn(MFA_SESSION_KEY, self.client.session)
        self.assertEqual(self.client.session.get_expiry_age(), 1800)

    def test_bad_code_does_not_authenticate(self):
        response = self.do_login("000000")
        self.assertContains(response, ERROR)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_replay_after_logout_rejected(self):
        with mock.patch("mfa.totp.time.time", return_value=NOW):
            code = totp(SECRET)
            self.do_login(code)
            self.client.post(reverse("admin:logout"))
            self.assertContains(self.do_login(code), ERROR)

    def test_five_failures_block_correct_code(self):
        for _ in range(5):
            self.do_login("000000")
        self.assertContains(self.do_login(), ERROR)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_lock_expires_after_fifteen_minutes(self):
        for _ in range(5):
            self.do_login("000000")
        AuthenticationAttempt.objects.update(window_started=timezone.now() - timedelta(minutes=16))
        self.assertRedirects(self.do_login(), self.index_url)

    def test_forwarded_ip_changes_do_not_bypass_limit(self):
        for i in range(5):
            self.client.post(self.login_url, {"username": "staff", "password": PASSWORD, "code": "000000"},
                             HTTP_X_FORWARDED_FOR=f"192.0.2.{i}", HTTP_X_APPENGINE_USER_IP=f"192.0.2.{i}")
        self.assertContains(self.do_login(), ERROR)

    def test_account_limit_applies_across_source_ips(self):
        for i in range(5):
            self.client.post(self.login_url, {"username": "staff", "password": PASSWORD, "code": "000000"},
                             REMOTE_ADDR=f"192.0.2.{i}")
        self.assertContains(self.do_login(), ERROR)

    def test_unknown_account_wrong_password_and_locked_response_match(self):
        first = self.do_login(username="absent").context["form"].errors
        second = self.do_login(password="wrong").context["form"].errors
        for _ in range(5):
            self.do_login("000000")
        self.assertEqual(first, second)
        self.assertEqual(first, self.do_login().context["form"].errors)

    def test_inactive_staff_rejected(self):
        self.staff.is_active = False
        self.staff.save()
        self.assertContains(self.do_login(), ERROR)

    def test_customer_cannot_use_admin_login(self):
        self.assertContains(self.do_login(username="customer"), ERROR)

    def test_unsafe_next_url_is_ignored(self):
        self.assertRedirects(self.do_login(next="https://example.invalid/steal"), self.index_url)

    def test_login_page_is_never_cached(self):
        self.assertIn("no-store", self.client.get(self.login_url)["Cache-Control"])

    def test_post_without_csrf_rejected(self):
        response = Client(enforce_csrf_checks=True).post(self.login_url, {"username": "staff"})
        self.assertEqual(response.status_code, 403)

    def test_valid_csrf_login_works(self):
        client = Client(enforce_csrf_checks=True)
        client.get(self.login_url)
        response = client.post(self.login_url, {"username": "staff", "password": PASSWORD, "code": totp(SECRET),
                                               "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        self.assertEqual(response.status_code, 302)

    def test_login_rejects_put(self):
        self.assertEqual(self.client.put(self.login_url).status_code, 405)


class SessionGateTests(MFATestBase):
    def test_anonymous_admin_redirects_to_mfa_login(self):
        self.assertRedirects(self.client.get(self.index_url), self.login_url + "?next=" + self.index_url)

    def test_password_only_staff_session_cannot_open_admin(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_superuser_cannot_skip_mfa(self):
        self.client.force_login(self.superuser)
        self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_forged_session_proof_rejected(self):
        self.client.force_login(self.staff)
        session = self.client.session
        session[MFA_SESSION_KEY] = "true"
        session.save()
        self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_proof_bound_to_user(self):
        self.verified_login()
        token = self.client.session[MFA_SESSION_KEY]
        self.client.force_login(self.other_staff)
        session = self.client.session
        session[MFA_SESSION_KEY] = token
        session.save()
        self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_proof_cannot_be_copied_to_another_session_of_same_user(self):
        self.verified_login()
        token = self.client.session[MFA_SESSION_KEY]
        other = Client()
        other.force_login(self.staff)
        session = other.session
        session[MFA_SESSION_KEY] = token
        session.save()
        self.assertEqual(other.get(self.index_url).status_code, 302)

    def test_changed_password_invalidates_existing_session(self):
        self.verified_login()
        self.staff.set_password("Updated-passphrase!6791")
        self.staff.save()
        self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_disabled_device_revokes_existing_session(self):
        self.verified_login()
        self.device.is_active = False
        self.device.save()
        self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_replaced_device_revokes_existing_session(self):
        self.verified_login()
        self.device.encrypted_secret = encrypt_text(generate_secret())
        self.device.save()
        self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_expired_proof_rejected(self):
        self.verified_login()
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 1801):
            self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_admin_password_change_url_requires_mfa(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("admin:password_change")).status_code, 302)

    def test_customer_form_rejects_staff(self):
        for form_type in (AuthenticationForm, CustomerAuthenticationForm):
            form = form_type(RequestFactory().post("/login/"), data={"username": "staff", "password": PASSWORD})
            self.assertFalse(form.is_valid())

    def test_customer_form_allows_customer(self):
        form = CustomerAuthenticationForm(RequestFactory().post("/login/"),
                                          data={"username": "customer", "password": PASSWORD})
        self.assertTrue(form.is_valid(), form.errors)

    def test_staff_authentication_without_request_denied(self):
        self.assertIsNone(authenticate(username="staff", password=PASSWORD))

    def test_old_admin_url_returns_404(self):
        self.assertEqual(self.client.get("/admin/").status_code, 404)

    def test_logout_requires_post_and_clears_proof(self):
        self.verified_login()
        self.assertEqual(self.client.get(reverse("admin:logout")).status_code, 405)
        self.assertEqual(self.client.post(reverse("admin:logout")).status_code, 200)
        self.assertNotIn(MFA_SESSION_KEY, self.client.session)


@override_settings(TOTP_ENROLLMENT_ENABLED=True)
class EnrollmentTests(MFATestBase):
    def setUp(self):
        super().setUp()
        output = io.StringIO()
        call_command("authorize_admin_mfa", str(self.other_staff.pk), stdout=output)
        self.enrollment_token = output.getvalue().strip()

    def start(self):
        return self.client.post(self.enroll_url, {"stage": "start", "username": "staff2", "password": PASSWORD,
                                                 "enrollment_token": self.enrollment_token})

    def confirm(self, code=None):
        pending = self.client.session[PENDING_SESSION_KEY]
        return self.client.post(self.enroll_url, {"stage": "confirm", "code": code or totp(decrypt_text(pending["secret"]))})

    def test_enrollment_disabled_by_flag(self):
        with override_settings(TOTP_ENROLLMENT_ENABLED=False):
            self.assertEqual(self.client.get(self.enroll_url).status_code, 404)
            self.assertEqual(self.client.post(self.enroll_url, {}).status_code, 404)

    def test_password_required_before_secret_is_shown(self):
        response = self.client.get(self.enroll_url)
        self.assertIsNone(response.context["secret"])
        self.assertNotIn(PENDING_SESSION_KEY, self.client.session)

    def test_pending_secret_is_encrypted_and_not_a_login(self):
        self.assertRedirects(self.start(), self.enroll_url)
        pending = self.client.session[PENDING_SESSION_KEY]
        self.assertNotIn(decrypt_text(pending["secret"]), pending["secret"])
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_enrollment_confirms_and_consumes_code(self):
        self.start()
        code = totp(decrypt_text(self.client.session[PENDING_SESSION_KEY]["secret"]))
        self.assertRedirects(self.confirm(code), self.index_url)
        self.assertNotIn(PENDING_SESSION_KEY, self.client.session)
        device = TOTPDevice.objects.get(user=self.other_staff)
        self.assertFalse(consume_code(device, code))

    def test_wrong_code_does_not_create_device(self):
        self.start()
        self.assertContains(self.confirm("000000"), ERROR)
        self.assertFalse(TOTPDevice.objects.filter(user=self.other_staff).exists())

    def test_expires_after_ten_minutes(self):
        self.start()
        session = self.client.session
        pending = session[PENDING_SESSION_KEY]
        pending["started"] -= 601
        session[PENDING_SESSION_KEY] = pending
        session.save()
        self.client.post(self.enroll_url, {"stage": "confirm", "code": "123456"})
        self.assertNotIn(PENDING_SESSION_KEY, self.client.session)
        self.assertFalse(TOTPDevice.objects.filter(user=self.other_staff).exists())

    def test_password_change_invalidates_pending_enrollment(self):
        self.start()
        self.other_staff.set_password("A-new-password!4689")
        self.other_staff.save()
        self.client.get(self.enroll_url)
        self.assertNotIn(PENDING_SESSION_KEY, self.client.session)

    def test_flag_disabled_mid_enrollment_removes_secret(self):
        self.start()
        with override_settings(TOTP_ENROLLMENT_ENABLED=False):
            self.client.get(self.enroll_url)
        self.assertNotIn(PENDING_SESSION_KEY, self.client.session)

    def test_existing_device_cannot_be_replaced_on_web(self):
        response = self.client.post(self.enroll_url, {"stage": "start", "username": "staff", "password": PASSWORD})
        self.assertContains(response, ERROR)
        self.device.refresh_from_db()
        self.assertEqual(decrypt_text(self.device.encrypted_secret), SECRET)

    def test_enrollment_attempts_share_login_limit(self):
        self.start()
        for _ in range(5):
            self.confirm("000000")
        self.assertContains(self.confirm(), ERROR)
        self.assertFalse(TOTPDevice.objects.filter(user=self.other_staff).exists())

    def test_enrollment_requires_csrf(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.enroll_url, {"stage": "start"}).status_code, 403)

    def test_enrollment_no_store(self):
        self.start()
        self.assertIn("no-store", self.client.get(self.enroll_url)["Cache-Control"])


class UserPermissionsTests(MFATestBase):
    def setUp(self):
        super().setUp()
        self.staff.user_permissions.add(*Permission.objects.filter(content_type__app_label="auth",
                                                                    codename__in=["view_user", "change_user", "add_user", "delete_user"]))
        self.verified_login()
        self.change_customer = reverse("admin:auth_user_change", args=[self.customer.pk])

    def test_staff_can_deactivate_customer(self):
        self.assertEqual(self.client.post(self.change_customer, {"_save": "Lưu"}).status_code, 302)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_active)

    def test_forged_privilege_fields_are_ignored(self):
        self.client.post(self.change_customer, {"is_active": "on", "is_staff": "on", "is_superuser": "on",
                                               "groups": [1], "user_permissions": [1], "password": "forged"})
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_staff)
        self.assertFalse(self.customer.is_superuser)
        self.assertTrue(self.customer.check_password(PASSWORD))
        self.assertEqual(self.customer.user_permissions.count(), 0)
        self.assertEqual(self.customer.groups.count(), 0)

    def test_staff_cannot_view_or_edit_other_staff(self):
        url = reverse("admin:auth_user_change", args=[self.other_staff.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.client.post(url, {"is_active": ""}).status_code, 302)
        self.other_staff.refresh_from_db()
        self.assertTrue(self.other_staff.is_active)

    def test_staff_cannot_edit_own_privileges(self):
        url = reverse("admin:auth_user_change", args=[self.staff.pk])
        self.client.post(url, {"is_superuser": "on"})
        self.staff.refresh_from_db()
        self.assertFalse(self.staff.is_superuser)

    def test_staff_cannot_add_users_even_with_add_permission(self):
        self.assertEqual(self.client.get(reverse("admin:auth_user_add")).status_code, 403)

    def test_no_user_can_be_deleted_even_by_superuser(self):
        self.verified_login(self.superuser)
        url = reverse("admin:auth_user_delete", args=[self.customer.pk])
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.customer.pk).exists())

    def test_no_bulk_delete_action(self):
        request = RequestFactory().get("/")
        request.user = self.superuser
        self.assertNotIn("delete_selected", admin.site._registry[User].get_actions(request))

    def test_staff_cannot_reset_customer_password(self):
        url = reverse("admin:auth_user_password_change", args=[self.customer.pk])
        self.assertEqual(self.client.post(url, {"password1": "Forged!123456", "password2": "Forged!123456"}).status_code, 403)

    def test_save_model_also_blocks_direct_escalation(self):
        model_admin = admin.site._registry[User]
        request = SimpleNamespace(user=self.staff)
        self.customer.is_superuser = True
        with self.assertRaises(PermissionDenied):
            model_admin.save_model(request, self.customer, None, True)

    def test_group_and_device_secrets_are_not_registered(self):
        from django.contrib.auth.models import Group
        self.assertNotIn(Group, admin.site._registry)
        self.assertNotIn(TOTPDevice, admin.site._registry)

    def test_user_admin_log_hides_username(self):
        from django.contrib.admin.models import LogEntry
        self.client.post(self.change_customer, {"_save": "Lưu"})
        entry = LogEntry.objects.latest("id")
        self.assertNotIn(self.customer.username, entry.object_repr)
        self.assertNotIn(self.customer.username, entry.change_message)


class OperationalTests(MFATestBase):
    def test_support_role_provisions_least_privilege(self):
        call_command("set_staff_role", str(self.customer.pk), "support", stdout=io.StringIO())
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_staff)
        self.assertFalse(self.customer.is_superuser)
        self.assertEqual(self.customer.get_all_permissions(), {"auth.change_user", "auth.view_user"})

    def test_inventory_role_gets_exactly_catalog_permissions(self):
        call_command("set_staff_role", str(self.customer.pk), "inventory", stdout=io.StringIO())
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_staff)
        self.assertFalse(self.customer.is_superuser)
        self.assertEqual(self.customer.get_all_permissions(), {
            f"catalog.{action}_{model}" for action in ("view", "add", "change", "delete")
            for model in ("category", "product")})

    def test_orders_role_gets_order_permissions(self):
        call_command("set_staff_role", str(self.customer.pk), "orders", stdout=io.StringIO())
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.get_all_permissions(),
                         {"orders.view_order", "orders.change_order", "orders.view_orderitem"})

    def test_missing_permission_prevents_role_assignment(self):
        from django.core.management.base import CommandError
        Permission.objects.filter(content_type__app_label="catalog", codename="add_product").delete()
        with self.assertRaises(CommandError):
            call_command("set_staff_role", str(self.customer.pk), "inventory", stdout=io.StringIO())
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_staff)

    def test_role_assignment_ends_existing_customer_sessions(self):
        client = Client()
        client.force_login(self.customer)
        call_command("set_staff_role", str(self.customer.pk), "orders", stdout=io.StringIO())
        self.assertNotIn("_auth_user_id", client.session)

    def test_integration_report_confirms_tv1_tv3_apps_are_ready(self):
        output = io.StringIO()
        call_command("tv2_integration_report", "--strict", stdout=output)
        self.assertNotIn("PENDING", output.getvalue())

    def test_counter_keys_hide_usernames_and_ips(self):
        reserve_attempts("private_staff", "192.0.2.3")
        for counter in AuthenticationAttempt.objects.all():
            self.assertRegex(counter.key, r"^[a-f0-9]{64}$")
            self.assertNotIn("private_staff", counter.key)
            self.assertNotIn("192.0.2.3", counter.key)

    def test_ip_limit_also_catches_username_rotation(self):
        for i in range(40):
            self.assertIsNotNone(reserve_attempts(f"user{i}", "192.0.2.4"))
        self.assertIsNone(reserve_attempts("another", "192.0.2.4"))

    def test_revocation_command_revokes_existing_session(self):
        self.verified_login()
        call_command("revoke_admin_mfa", str(self.staff.pk), stdout=io.StringIO())
        self.assertFalse(TOTPDevice.objects.filter(user=self.staff).exists())
        self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_cleanup_retains_live_counters(self):
        reservations = reserve_attempts("staff", "192.0.2.5")
        AuthenticationAttempt.objects.filter(key=reservations[-1][0]).update(
            window_started=timezone.now() - timedelta(minutes=16))
        for user, delta in ((self.staff, -1), (self.other_staff, 10)):
            TOTPEnrollmentGrant.objects.create(user=user, expires_at=timezone.now() + timedelta(minutes=delta))
        call_command("cleanup_mfa_attempts", stdout=io.StringIO())
        self.assertEqual(AuthenticationAttempt.objects.count(), len(reservations) - 1)
        self.assertEqual(list(TOTPEnrollmentGrant.objects.values_list('user_id', flat=True)), [self.other_staff.pk])

    def test_audit_logs_do_not_contain_credentials(self):
        with self.assertLogs("security.mfa", level="INFO") as logs:
            self.do_login()
        text = " ".join(logs.output)
        for credential in (PASSWORD, SECRET, totp(SECRET), "username="):
            self.assertNotIn(credential, text)
        self.assertIn("mfa_login_success", text)

    def test_audit_adapter_calls_tv1_contract(self):
        module = ModuleType("audit.services")
        module.record_event = mock.Mock()
        with mock.patch("mfa.events.apps.is_installed", return_value=True), mock.patch.dict(sys.modules, {"audit.services": module}):
            record_event(self.staff, "mfa_test", object_id=self.device.pk)
        module.record_event.assert_called_once_with(None, "mfa_test", actor=self.staff,
                                                    object_type="TOTPDevice", object_id=self.device.pk)

    def test_mfa_runtime_tables_have_no_ddl_or_grant_option(self):
        for privileges in runtime_grants(["mfa_totpdevice", "mfa_authenticationattempt", "mfa_totpenrollmentgrant"]).values():
            self.assertFalse(FORBIDDEN.intersection(privileges))


class AdminSettingsTests(SimpleTestCase):
    def test_shop_models_registered(self):
        for label in ("catalog.Category", "catalog.Product", "orders.Order"):
            with self.subTest(model=label):
                self.assertIn(label, {model._meta.label for model in admin.site._registry})

    def test_production_requires_admin_path(self):
        with self.assertRaises(ImproperlyConfigured):
            admin_url_from_env({}, production=True)

    def test_rejects_public_or_malformed_admin_paths(self):
        for value in ("admin/", "ADMIN/", "", "admin", "/private-room/", "a/b/", "https://example.com/", "../private/", "x" * 65 + "/"):
            with self.subTest(value=value), self.assertRaises(ImproperlyConfigured):
                admin_url_from_env({"DJANGO_ADMIN_URL": value}, production=True)

    def test_accepts_private_path_from_environment(self):
        self.assertEqual(admin_url_from_env({"DJANGO_ADMIN_URL": "private-console-749a/"}, production=True), "private-console-749a/")

    def test_register_shop_admin_registers_real_models(self):
        site = admin.AdminSite()
        register_shop_admin(site)
        self.assertEqual({model._meta.label for model in site._registry},
                         {"catalog.Category", "catalog.Product", "orders.Order"})

    def test_missing_tv3_apps_does_not_register_fake_models(self):
        site = admin.AdminSite()
        with mock.patch("mfa.shop_admin.apps.is_installed", return_value=False):
            register_shop_admin(site)
        self.assertEqual(site._registry, {})


class OrderAdminContractTests(SimpleTestCase):
    def setUp(self):
        self.model = SimpleNamespace(_meta=SimpleNamespace(app_label="orders", model_name="order"))
        self.model_admin = OrderAdmin(self.model, admin.AdminSite())
        self.request = SimpleNamespace(user=SimpleNamespace(has_perm=lambda permission: True))
        self.queryset = mock.Mock()
        self.queryset.order_by.return_value.iterator.return_value = iter([SimpleNamespace(pk=7)])
        self.module = ModuleType("orders.services")
        self.module.transition_order = mock.Mock()

    def test_status_actions_call_tv3_service_with_actor(self):
        for action, status in (("confirm_orders", "confirmed"), ("ship_orders", "shipped"), ("complete_orders", "completed")):
            self.queryset.order_by.return_value.iterator.return_value = iter([SimpleNamespace(pk=7)])
            with mock.patch.dict(sys.modules, {"orders.services": self.module}), mock.patch.object(self.model_admin, "message_user"):
                getattr(self.model_admin, action)(self.request, self.queryset)
            self.module.transition_order.assert_called_with(order_id=7, actor=self.request.user, target_status=status,
                                                            request=self.request)

    def test_invalid_transition_reported_without_direct_update(self):
        self.module.transition_order.side_effect = ValidationError("Invalid transition")
        with mock.patch.dict(sys.modules, {"orders.services": self.module}), mock.patch.object(self.model_admin, "message_user") as message:
            self.model_admin.confirm_orders(self.request, self.queryset)
        self.assertIn("không thể chuyển", message.call_args.args[1])
        self.queryset.update.assert_not_called()

    def test_action_checks_change_permission(self):
        self.request.user.has_perm = lambda permission: False
        with self.assertRaises(PermissionDenied):
            self.model_admin.confirm_orders(self.request, self.queryset)

    def test_manual_order_save_and_delete_rejected(self):
        for method, args in (("save_model", (self.request, None, None, True)),
                             ("delete_model", (self.request, None)), ("delete_queryset", (self.request, None))):
            with self.subTest(method=method), self.assertRaises(PermissionDenied):
                getattr(self.model_admin, method)(*args)

    def test_order_admin_exposes_public_code_and_search_fields(self):
        self.assertIn("public_code_display", OrderAdmin.list_display)
        self.assertEqual(OrderAdmin.search_fields, ("public_id", "user__username"))
        self.assertEqual(self.model_admin.public_code_display(SimpleNamespace(pk=7)), "#7")
        self.assertEqual(
            self.model_admin.public_code_display(SimpleNamespace(pk=7, public_code="ORD-1234ABCD")),
            "ORD-1234ABCD",
        )


class AdminBrandingAndContextTests(SimpleTestCase):
    def test_admin_site_header_and_each_context_site_url(self):
        self.assertEqual(admin.site.site_header, "Quản trị Vườn Quả Việt")
        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        with override_settings(ADMIN_HOSTS=()):
            self.assertEqual(admin.site.each_context(request)["site_url"], admin.site.site_url)
        with override_settings(ADMIN_HOSTS=("ops-gate-123456.vercel.app",)):
            self.assertIsNone(admin.site.each_context(request)["site_url"])

    def test_staff_credentials_form_username_label(self):
        form = StaffCredentialsForm()
        self.assertEqual(form.fields["username"].label, "Tên đăng nhập hoặc email quản trị")


class EmailMFAAuthenticationTests(MFATestBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.staff.email = "admin.chinh@vuonquaviet.test"
        cls.staff.save(update_fields=["email"])
        cls.customer.email = "khach@vuonquaviet.test"
        cls.customer.save(update_fields=["email"])

    def test_email_login_success_and_case_insensitive(self):
        for offset, submitted in enumerate(("admin.chinh@vuonquaviet.test", "ADMIN.CHINH@VUONQUAVIET.TEST")):
            ts = NOW + offset * 30
            with self.subTest(submitted=submitted):
                client = Client()
                with (
                    mock.patch("mfa.totp.time.time", return_value=ts),
                    mock.patch("django.core.signing.time.time", return_value=ts),
                ):
                    response = client.post(self.login_url, {
                        "username": submitted,
                        "password": PASSWORD,
                        "code": totp(SECRET, ts),
                    })
                    self.assertRedirects(response, self.index_url)
                self.assertIn(MFA_SESSION_KEY, client.session)

    def test_email_login_invalid_password_or_totp_rejected(self):
        for payload in (
            {"username": self.staff.email, "password": "wrong-password-123", "code": totp(SECRET)},
            {"username": self.staff.email, "password": PASSWORD, "code": "000000"},
        ):
            with self.subTest(payload=payload):
                response = self.client.post(self.login_url, payload)
                self.assertContains(response, ERROR)
                self.assertNotIn("_auth_user_id", self.client.session)

    def test_duplicate_staff_email_rejected_with_dummy_hash(self):
        self.other_staff.email = self.staff.email.upper()
        self.other_staff.save(update_fields=["email"])
        with mock.patch.object(User, "set_password", autospec=True) as dummy_hash:
            response = self.do_login(username=self.staff.email)
        self.assertContains(response, ERROR)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertGreaterEqual(dummy_hash.call_count, 1)

    def test_customer_cannot_login_via_email_on_admin_or_customer_endpoint(self):
        self.assertContains(self.do_login(username=self.customer.email), ERROR)
        self.assertNotIn("_auth_user_id", self.client.session)

        # SR-12: customer login path must block staff even if email is supplied.
        request = RequestFactory().post("/accounts/login/")
        self.assertIsNone(authenticate(request, username=self.staff.email, password=PASSWORD))
        customer_login_url = reverse("accounts:login")
        for identifier in (self.staff.username, self.staff.email):
            with self.subTest(identifier=identifier):
                response = self.client.post(customer_login_url, {"username": identifier, "password": PASSWORD})
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("_auth_user_id", self.client.session)


class ProvisionAndDeactivateCommandTests(MFATestBase):
    def test_provision_admin_creates_superuser_with_generated_password_and_totp(self):
        from audit.models import AuditEvent

        out = io.StringIO()
        call_command(
            "provision_admin",
            "--username", "admin_chinh",
            "--email", "admin.chinh@vuonquaviet.test",
            "--superuser",
            "--generate-password",
            "--provision-totp",
            stdout=out,
        )
        data = json.loads(out.getvalue())
        self.assertEqual(data["username"], "admin_chinh")
        self.assertEqual(data["email"], "admin.chinh@vuonquaviet.test")
        self.assertIn("password", data)
        self.assertGreaterEqual(len(data["password"]), 12)
        self.assertEqual(len(base64.b32decode(data["totp_secret"])), 20)
        self.assertIn("Vuon%20Qua%20Viet%3Aadmin_chinh", data["provisioning_uri"])

        created_user = User.objects.get(username="admin_chinh")
        self.assertTrue(created_user.is_staff)
        self.assertTrue(created_user.is_superuser)
        self.assertTrue(created_user.is_active)
        self.assertTrue(created_user.check_password(data["password"]))
        self.assertTrue(TOTPDevice.objects.filter(user=created_user, is_active=True).exists())
        self.assertTrue(AuditEvent.objects.filter(event="admin_user_added", object_id=str(created_user.pk)).exists())
        self.assertTrue(AuditEvent.objects.filter(event="mfa_enrollment_success").exists())

        # End-to-end admin login using email + generated password + generated TOTP secret.
        client = Client()
        response = client.post(self.login_url, {
            "username": data["email"],
            "password": data["password"],
            "code": totp(data["totp_secret"]),
        })
        self.assertRedirects(response, self.index_url)

    def test_provision_admin_creates_role_staff_from_env_password(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"PROVISION_ADMIN_PASSWORD": "Strong-Role-Pass!9021"}):
            call_command(
                "provision_admin",
                "--username", "order_ops",
                "--email", "orders@vuonquaviet.test",
                "--role", "orders",
                stdout=out,
            )
        data = json.loads(out.getvalue())
        self.assertEqual(set(data.keys()), {"username", "email"})
        user = User.objects.get(username="order_ops")
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(user.get_all_permissions(), {"orders.view_order", "orders.change_order", "orders.view_orderitem"})

    def test_provision_admin_update_revokes_sessions_and_clears_enrollment_grant(self):
        from audit.models import AuditEvent

        self.verified_login()
        TOTPEnrollmentGrant.objects.create(
            user=self.staff,
            token_digest="a" * 64,
            auth_hash="b" * 64,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        out = io.StringIO()
        call_command(
            "provision_admin",
            "--username", self.staff.username,
            "--email", "staff.updated@vuonquaviet.test",
            "--provision-totp",
            stdout=out,
        )
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.email, "staff.updated@vuonquaviet.test")
        self.assertTrue(self.staff.check_password(PASSWORD))
        self.assertFalse(TOTPEnrollmentGrant.objects.filter(user=self.staff).exists())
        self.assertEqual(self.client.get(self.index_url).status_code, 302)
        self.assertTrue(AuditEvent.objects.filter(event="admin_user_changed", object_id=str(self.staff.pk)).exists())

    def test_provision_admin_validation_errors(self):
        from django.core.management.base import CommandError

        self.customer.email = "taken@vuonquaviet.test"
        self.customer.save(update_fields=["email"])

        with self.assertRaises(CommandError):
            call_command(
                "provision_admin",
                "--username", "badcombo",
                "--email", "badcombo@vuonquaviet.test",
                "--superuser",
                "--role", "orders",
                "--generate-password",
            )
        with self.assertRaises(CommandError):
            call_command(
                "provision_admin",
                "--username", "аdmin",
                "--email", "lookalike@vuonquaviet.test",
                "--superuser",
                "--generate-password",
            )
        with self.assertRaises(CommandError):
            call_command(
                "provision_admin",
                "--username", "validuser",
                "--email", "not-an-email",
                "--superuser",
                "--generate-password",
            )
        with self.assertRaises(CommandError):
            call_command(
                "provision_admin",
                "--username", "dupemail",
                "--email", "TAKEN@vuonquaviet.test",
                "--superuser",
                "--generate-password",
            )
        with mock.patch.dict(os.environ, {"PROVISION_ADMIN_PASSWORD": ""}):
            with self.assertRaises(CommandError):
                call_command(
                    "provision_admin",
                    "--username", "nopass",
                    "--email", "nopass@vuonquaviet.test",
                    "--superuser",
                )
        with self.assertRaises(CommandError):
            call_command(
                "provision_admin",
                "--username", self.staff.username.upper(),
                "--email", "casecollision@vuonquaviet.test",
                "--superuser",
                "--generate-password",
            )
        with mock.patch.dict(os.environ, {"PROVISION_ADMIN_PASSWORD": "short"}):
            with self.assertRaises(CommandError):
                call_command(
                    "provision_admin",
                    "--username", "weakpass",
                    "--email", "weakpass@vuonquaviet.test",
                    "--superuser",
                )

    def test_deactivate_staff_by_id_and_username_revokes_device_and_sessions(self):
        from audit.models import AuditEvent

        self.verified_login(self.staff)
        call_command("deactivate_staff", str(self.staff.pk), stdout=io.StringIO())
        self.staff.refresh_from_db()
        self.assertFalse(self.staff.is_active)
        self.assertTrue(User.objects.filter(pk=self.staff.pk).exists())
        self.assertFalse(TOTPDevice.objects.filter(user=self.staff).exists())
        self.assertEqual(self.client.get(self.index_url).status_code, 302)
        self.assertTrue(AuditEvent.objects.filter(event="mfa_device_revoked", object_id=str(self.staff.pk)).exists())
        self.assertTrue(AuditEvent.objects.filter(event="admin_user_changed", object_id=str(self.staff.pk)).exists())

        # Deactivate superuser without TOTPDevice by --username: should not record mfa_device_revoked.
        AuditEvent.objects.all().delete()
        call_command("deactivate_staff", "--username", self.superuser.username, stdout=io.StringIO())
        self.superuser.refresh_from_db()
        self.assertFalse(self.superuser.is_active)
        self.assertFalse(AuditEvent.objects.filter(event="mfa_device_revoked").exists())
        self.assertTrue(AuditEvent.objects.filter(event="admin_user_changed", object_id=str(self.superuser.pk)).exists())

    def test_deactivate_staff_rejects_customers_and_invalid_arguments(self):
        from django.core.management.base import CommandError

        for args, kwargs in (
            ((), {}),
            ((str(self.staff.pk),), {"username": self.staff.username}),
            ((str(self.customer.pk),), {}),
            ((), {"username": self.customer.username}),
            ((), {"username": "nonexistent_staff"}),
        ):
            with self.subTest(args=args, kwargs=kwargs), self.assertRaises(CommandError):
                call_command("deactivate_staff", *args, stdout=io.StringIO(), **kwargs)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_active)
