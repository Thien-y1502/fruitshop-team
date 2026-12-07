"""Regressions for enrollment takeover, shared throttles and missing audit context."""
import io
from datetime import timedelta
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, RequestFactory, SimpleTestCase, override_settings
from django.utils import timezone

from audit.models import AuditEvent
from config.settings.admin_security import trusted_proxy_cidrs_from_env
from core.request_ip import client_ip
from dbsec.crypto import decrypt_text
from mfa.enrollment import token_digest
from mfa.models import AuthenticationAttempt, TOTPDevice, TOTPEnrollmentGrant
from mfa.services import (MFA_SESSION_KEY, PENDING_SESSION_KEY, bucket_key,
                          release_attempt, reserve_attempts)
from mfa.tests import MFATestBase, NOW, PASSWORD, SECRET
from mfa.totp import totp
from mfa.views import ERROR


@override_settings(TOTP_ENROLLMENT_ENABLED=True)
class EnrollmentAuthorizationTests(MFATestBase):
    def authorize(self, user=None):
        output = io.StringIO()
        call_command("authorize_admin_mfa", str((user or self.other_staff).pk), stdout=output)
        return output.getvalue().strip()

    def start(self, token="", user=None, client=None):
        return (client or self.client).post(self.enroll_url, {
            "stage": "start", "username": (user or self.other_staff).username,
            "password": PASSWORD, "enrollment_token": token,
        })

    def confirm(self, client=None):
        client = client or self.client
        pending = client.session[PENDING_SESSION_KEY]
        return client.post(self.enroll_url, {
            "stage": "confirm", "code": totp(decrypt_text(pending["secret"])),
        })

    def test_password_alone_cannot_enroll_staff_or_superuser(self):
        for user in (self.other_staff, self.superuser):
            with self.subTest(user=user.username):
                self.assertContains(self.start(user=user), ERROR)
                self.assertNotIn(PENDING_SESSION_KEY, self.client.session)
                self.assertNotIn(MFA_SESSION_KEY, self.client.session)
                self.assertFalse(TOTPDevice.objects.filter(user=user).exists())
                self.assertEqual(self.client.get(self.index_url).status_code, 302)

    def test_token_is_hashed_in_database_and_never_logged(self):
        with self.assertLogs("security.mfa", level="INFO") as logs:
            token = self.authorize()
            self.start(token)
        grant = TOTPEnrollmentGrant.objects.get(user=self.other_staff)
        self.assertEqual(grant.token_digest, token_digest(token))
        self.assertNotIn(token, str(grant.__dict__))
        self.assertNotIn(token, str(dict(self.client.session)))
        self.assertNotIn(token, " ".join(logs.output))

    def test_token_for_another_user_and_invented_token_rejected(self):
        token = self.authorize(self.superuser)
        for value in (token, "attacker-made-code"):
            self.assertContains(self.start(value), ERROR)
            self.assertNotIn(PENDING_SESSION_KEY, self.client.session)

    def test_expired_token_rejected(self):
        token = self.authorize()
        TOTPEnrollmentGrant.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertContains(self.start(token), ERROR)
        self.assertNotIn(PENDING_SESSION_KEY, self.client.session)

    def test_password_change_invalidates_unused_token(self):
        token = self.authorize()
        self.other_staff.set_password("New-password-test!67489")
        self.other_staff.save()
        response = self.client.post(self.enroll_url, {
            "stage": "start", "username": self.other_staff.username,
            "password": "New-password-test!67489", "enrollment_token": token,
        })
        self.assertContains(response, ERROR)
        self.assertNotIn(PENDING_SESSION_KEY, self.client.session)

    def test_reissued_token_invalidates_old_token_and_pending_session(self):
        old = self.authorize()
        self.start(old)
        new = self.authorize()
        self.assertIsNone(self.client.get(self.enroll_url).context["secret"])
        self.assertNotIn(PENDING_SESSION_KEY, self.client.session)
        self.assertContains(self.start(old), ERROR)
        self.assertRedirects(self.start(new), self.enroll_url)

    def test_expiry_mid_enrollment_hides_secret_and_blocks_confirmation(self):
        self.start(self.authorize())
        pending = self.client.session[PENDING_SESSION_KEY]
        code = totp(decrypt_text(pending["secret"]))
        TOTPEnrollmentGrant.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertIsNone(self.client.get(self.enroll_url).context["secret"])
        self.client.post(self.enroll_url, {"stage": "confirm", "code": code})
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(TOTPDevice.objects.filter(user=self.other_staff).exists())

    def test_grant_rechecked_in_confirmation_transaction(self):
        self.start(self.authorize())
        from mfa.enrollment import valid_grant
        grant = valid_grant(self.other_staff, self.client.session[PENDING_SESSION_KEY]["grant_digest"])
        with mock.patch("mfa.views.valid_grant", side_effect=[grant, None]):
            response = self.confirm()
        self.assertRedirects(response, self.login_url)
        self.assertFalse(TOTPDevice.objects.filter(user=self.other_staff).exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_token_single_use_across_sessions_and_after_device_revocation(self):
        token = self.authorize()
        other = Client()
        self.start(token)
        self.start(token, client=other)
        self.assertRedirects(self.confirm(), self.index_url)
        self.assertFalse(TOTPEnrollmentGrant.objects.filter(user=self.other_staff).exists())
        self.assertEqual(self.confirm(client=other).status_code, 200)
        self.assertNotIn("_auth_user_id", other.session)
        call_command("revoke_admin_mfa", str(self.other_staff.pk), stdout=io.StringIO())
        self.assertContains(self.start(token, client=other), ERROR)
        self.assertNotIn(PENDING_SESSION_KEY, other.session)

    def test_command_rejects_customers_disabled_staff_and_existing_devices(self):
        self.other_staff.is_active = False
        self.other_staff.save()
        for user in (self.customer, self.other_staff, self.staff):
            with self.subTest(user=user.username), self.assertRaises(CommandError):
                self.authorize(user)

    def test_successful_enrollment_starts_do_not_accumulate_ip_failures(self):
        token = self.authorize()
        for _ in range(41):
            self.assertEqual(self.start(token).status_code, 302)
        self.assertEqual(AuthenticationAttempt.objects.get(key=bucket_key("ip:127.0.0.1")).attempts, 0)
        self.assertRedirects(self.confirm(), self.index_url)

    def test_invalid_token_start_is_audited_with_request_context(self):
        self.start("wrong-token")
        event = AuditEvent.objects.filter(event="mfa_enrollment_failed").latest("pk")
        self.assertEqual(event.subject_hmac, "")
        self.assertEqual(event.ip_address, "127.0.0.1")


@override_settings(TRUSTED_PROXY_CIDRS=["10.20.0.0/24"])
class TrustedProxyTests(SimpleTestCase):
    def resolve(self, peer="10.20.0.5", forwarded="203.0.113.8"):
        return client_ip(RequestFactory().get("/", REMOTE_ADDR=peer, HTTP_X_FORWARDED_FOR=forwarded))

    def test_trusted_proxy_uses_observed_rightmost_client_not_spoofed_leftmost(self):
        self.assertEqual(self.resolve(forwarded="192.0.2.99, 203.0.113.8"), "203.0.113.8")

    def test_untrusted_peer_cannot_spoof_client_address(self):
        self.assertEqual(self.resolve(peer="192.0.2.8"), "192.0.2.8")

    def test_multiple_known_proxies_are_walked_right_to_left(self):
        self.assertEqual(self.resolve(forwarded="192.0.2.99, 203.0.113.8, 10.20.0.7"), "203.0.113.8")

    def test_ipv6_client_normalized(self):
        self.assertEqual(self.resolve(forwarded="2001:db8:0::1"), "2001:db8::1")

    def test_missing_malformed_or_all_trusted_chain_is_not_a_client_identity(self):
        for header in ("", "not-an-ip", "203.0.113.8, bad", "10.20.0.7", "x" * 4097):
            with self.subTest(header=header[:50]):
                self.assertIsNone(self.resolve(forwarded=header))

    def test_proxy_setting_rejects_invalid_and_universal_networks(self):
        for value in ("0.0.0.0/0", "::/0", "bad", "10.1.0.7/24"):
            with self.assertRaises(ImproperlyConfigured):
                trusted_proxy_cidrs_from_env({"DJANGO_TRUSTED_PROXY_CIDRS": value})
        self.assertEqual(trusted_proxy_cidrs_from_env({}), [])


class ThrottleReviewTests(MFATestBase):
    def attempt(self, ip="192.0.2.1", username="staff", password=PASSWORD, code=None, **headers):
        return self.client.post(self.login_url, {
            "username": username, "password": password, "code": code or totp(SECRET),
        }, REMOTE_ADDR=ip, **headers)

    def test_wrong_password_cannot_lock_victim_on_another_ip(self):
        for _ in range(5):
            self.attempt(password="wrong-password")
        self.assertContains(self.attempt(), ERROR)
        self.assertFalse(AuthenticationAttempt.objects.filter(key=bucket_key("totp-user:" + str(self.staff.pk))).exists())
        self.assertRedirects(self.attempt(ip="192.0.2.2"), self.index_url)

    def test_rotating_ips_with_wrong_password_cannot_lock_victim(self):
        for i in range(8):
            self.attempt(ip=f"192.0.2.{i + 1}", password="wrong-password")
        self.assertRedirects(self.attempt(ip="192.0.2.20"), self.index_url)

    def test_totp_guesses_after_correct_password_are_limited_across_ips(self):
        for i in range(5):
            self.attempt(ip=f"192.0.2.{i + 1}", code="000000")
        self.assertContains(self.attempt(ip="192.0.2.20"), ERROR)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_forty_one_successful_logins_do_not_lock_shared_ip(self):
        # Advance TOTP steps while the throttle's wall clock stays in one window.
        for i in range(41):
            timestamp = NOW + i * 30
            with mock.patch("mfa.totp.time.time", return_value=timestamp):
                self.assertEqual(self.attempt(code=totp(SECRET, timestamp)).status_code, 302)
            self.client.logout()
        self.assertTrue(all(value == 0 for value in AuthenticationAttempt.objects.values_list("attempts", flat=True)))

    @override_settings(TRUSTED_PROXY_CIDRS=["10.20.0.0/24"])
    def test_forty_failures_behind_proxy_do_not_block_another_client(self):
        for i in range(40):
            self.attempt(ip="10.20.0.5", username=f"unknown{i}", HTTP_X_FORWARDED_FOR="192.0.2.1")
        self.assertContains(self.attempt(ip="10.20.0.5", HTTP_X_FORWARDED_FOR="192.0.2.1"), ERROR)
        self.assertRedirects(self.attempt(ip="10.20.0.5", HTTP_X_FORWARDED_FOR="192.0.2.2"), self.index_url)

    @override_settings(TRUSTED_PROXY_CIDRS=["10.20.0.0/24"])
    def test_spoofing_forwarded_prefix_cannot_evade_proxy_limit(self):
        for i in range(5):
            self.attempt(ip="10.20.0.5", password="wrong", HTTP_X_FORWARDED_FOR=f"203.0.113.{i}, 192.0.2.1")
        self.assertContains(self.attempt(ip="10.20.0.5", HTTP_X_FORWARDED_FOR="203.0.113.99, 192.0.2.1"), ERROR)

    @override_settings(TRUSTED_PROXY_CIDRS=["10.20.0.0/24"])
    def test_missing_proxy_client_ip_rejects_without_shared_bucket(self):
        self.assertContains(self.attempt(ip="10.20.0.5"), ERROR)
        self.assertEqual(AuthenticationAttempt.objects.count(), 0)

    def test_success_refunds_only_own_slots_and_preserves_prior_failures(self):
        self.attempt(code="000000")
        self.assertRedirects(self.attempt(), self.index_url)
        # ip, identity-ip, account (password step) and totp-user: each keeps the one earlier failure.
        self.assertEqual(list(AuthenticationAttempt.objects.values_list("attempts", flat=True)), [1, 1, 1, 1])

    def test_partial_reservation_does_not_leak_an_ip_slot_when_identity_blocked(self):
        for _ in range(5):
            reserve_attempts("staff", "192.0.2.1")
        for _ in range(45):
            self.assertIsNone(reserve_attempts("staff", "192.0.2.1"))
        self.assertEqual(AuthenticationAttempt.objects.get(key=bucket_key("ip:192.0.2.1")).attempts, 5)
        self.assertIsNotNone(reserve_attempts("different-user", "192.0.2.1"))

    def test_old_inflight_success_cannot_refund_a_new_window(self):
        now = timezone.now()
        with mock.patch("mfa.services.timezone.now", return_value=now):
            old = reserve_attempts("staff", "192.0.2.1")
        with mock.patch("mfa.services.timezone.now", return_value=now + timedelta(minutes=16)):
            reserve_attempts("staff", "192.0.2.1")
        release_attempt(old)
        self.assertEqual(list(AuthenticationAttempt.objects.values_list("attempts", flat=True)), [1, 1, 1])

    def test_account_limit_holds_across_rotating_ips(self):
        for i in range(30):
            self.assertIsNotNone(reserve_attempts("staff", f"198.18.0.{i + 1}"))
        self.assertIsNone(reserve_attempts("staff", "198.18.1.1"))
        self.assertIsNotNone(reserve_attempts("other-staff", "198.18.1.1"))

    def test_correct_password_and_code_refused_after_distributed_failures(self):
        for i in range(30):
            self.attempt(password="WrongPassword-123!", ip=f"198.18.2.{i + 1}")
        self.assertContains(self.attempt(ip="198.18.3.1"), ERROR)


class AuditContextReviewTests(MFATestBase):
    def test_failed_and_blocked_login_record_identity_ip_browser_without_secrets(self):
        for _ in range(6):
            self.client.post(self.login_url, {
                "username": "staff", "password": "incorrect-password", "code": "123456",
            }, REMOTE_ADDR="192.0.2.8", HTTP_USER_AGENT="ReviewBrowser/1.0")
        events = AuditEvent.objects.filter(event__in=["mfa_login_failed", "mfa_login_blocked"])
        self.assertEqual(events.count(), 6)
        self.assertEqual(events.filter(event="mfa_login_blocked").count(), 1)
        for event in events:
            self.assertEqual(event.subject_hmac, "")
            self.assertEqual(event.ip_address, "192.0.2.8")
            self.assertEqual(event.user_agent, "ReviewBrowser/1.0")
            self.assertIsNone(event.actor_id)
            for secret in (PASSWORD, "incorrect-password", "123456", SECRET):
                self.assertNotIn(secret, str(event.__dict__))

    @override_settings(TRUSTED_PROXY_CIDRS=["10.20.0.0/24"])
    def test_audit_and_throttle_use_same_trusted_client_ip(self):
        self.client.post(self.login_url, {"username": "absent", "password": "wrong", "code": "123456"},
                         REMOTE_ADDR="10.20.0.5", HTTP_X_FORWARDED_FOR="203.0.113.99, 192.0.2.8")
        self.assertEqual(AuditEvent.objects.latest("pk").ip_address, "192.0.2.8")
        self.assertTrue(AuthenticationAttempt.objects.filter(key=bucket_key("ip:192.0.2.8")).exists())

    def test_console_escapes_untrusted_fields_and_limits_length(self):
        with self.assertLogs("security.mfa", level="INFO") as logs:
            self.client.post(self.login_url, {
                "username": "fake\nINFO forged", "password": PASSWORD, "code": "123456",
            }, HTTP_USER_AGENT="Browser\r\nforged" + "x" * 600)
        message = logs.records[0].getMessage()
        self.assertNotIn("fake", message)
        self.assertNotIn("\n", message)
        self.assertNotIn("\r", message)
        self.assertNotIn(PASSWORD, message)
        self.assertNotIn("123456", message)
        self.assertEqual(len(AuditEvent.objects.latest("pk").user_agent), 512)
