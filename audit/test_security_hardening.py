"""Privacy, trusted proxy validation, and retention tests."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from accounts.models import LoginThrottle
from .models import AuditEvent
from .services import client_ip, record_event


class HardenedAuditTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_password_in_username_never_stored_raw(self):
        secret = "MyActualPassword2026!"
        req = self.factory.post("/accounts/login/", REMOTE_ADDR="203.0.113.1")
        event = record_event(req, AuditEvent.Event.LOGIN_FAILED, username=secret)
        event.refresh_from_db()
        self.assertEqual(event.username, "")
        self.assertEqual(len(event.identifier_hash), 64)
        self.assertNotIn(secret, str(event.__dict__))
        self.assertNotIn(secret, str(event))

    def test_untrusted_xff_is_ignored(self):
        req = self.factory.get("/", REMOTE_ADDR="192.0.2.1", HTTP_X_FORWARDED_FOR="8.8.8.8")
        self.assertEqual(client_ip(req), "192.0.2.1")

    @override_settings(TV1_TRUSTED_PROXY_CIDRS=("10.0.0.1/32", "10.0.0.2/32"))
    def test_only_trusted_proxy_chain_is_used(self):
        req = self.factory.get("/", REMOTE_ADDR="10.0.0.1",
                               HTTP_X_FORWARDED_FOR="1.1.1.1, 203.0.113.40, 10.0.0.2")
        self.assertEqual(client_ip(req), "203.0.113.40")

    @override_settings(TV1_TRUSTED_PROXY_CIDRS=("10.0.0.1/32",))
    def test_bad_forwarded_chain_falls_back_to_transport_ip(self):
        req = self.factory.get("/", REMOTE_ADDR="10.0.0.1",
                               HTTP_X_FORWARDED_FOR="not-ip, 8.8.8.8")
        self.assertEqual(client_ip(req), "10.0.0.1")

    def test_purge_expired_audit_and_counters_but_not_active_lock(self):
        req = self.factory.get("/", REMOTE_ADDR="203.0.113.2")
        stale = record_event(req, AuditEvent.Event.LOGIN_FAILED, username="other")
        AuditEvent.objects.filter(pk=stale.pk).update(
            created_at=timezone.now() - timedelta(days=100)
        )
        LoginThrottle.objects.create(
            key_hash="a"*64, kind="account", failures=1,
            window_started_at=timezone.now() - timedelta(days=3),
            locked_until=None,
        )
        old = LoginThrottle.objects.get(key_hash="a"*64)
        LoginThrottle.objects.filter(pk=old.pk).update(updated_at=timezone.now()-timedelta(days=3))
        active = LoginThrottle.objects.create(
            key_hash="b"*64, kind="account", failures=5,
            locked_until=timezone.now()+timedelta(days=1),
        )
        LoginThrottle.objects.filter(pk=active.pk).update(updated_at=timezone.now()-timedelta(days=3))
        call_command("purge_security_data", audit_days=90, throttle_days=2,
                     pending_days=7, verbosity=0)
        self.assertFalse(AuditEvent.objects.filter(pk=stale.pk).exists())
        self.assertFalse(LoginThrottle.objects.filter(pk=old.pk).exists())
        self.assertTrue(LoginThrottle.objects.filter(pk=active.pk).exists())
