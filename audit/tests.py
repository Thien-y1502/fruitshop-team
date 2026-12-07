from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from core.request_ip import client_ip
from .models import AuditEvent
from .services import record_event, subject_hmac


class AuditServiceTests(TestCase):
    def test_event_keeps_actor_id_and_no_username(self):
        request = RequestFactory().post('/accounts/login/', REMOTE_ADDR='2001:db8::1')
        user = get_user_model().objects.create_user('customer', password='ManyWordsStrongP4ss!')
        event = record_event(request, AuditEvent.Event.LOGIN_SUCCESS, actor=user)
        self.assertEqual(event.actor_id, user.pk)
        self.assertEqual(event.subject_hmac, '')
        self.assertEqual(event.ip_address, '2001:db8::1')
        self.assertNotIn('customer', str(event))

    def test_anonymous_event_stores_keyed_hash(self):
        event = record_event(None, AuditEvent.Event.LOGIN_BLOCKED, username=' Alice ')
        self.assertEqual(event.subject_hmac, subject_hmac('alice'))
        self.assertEqual(len(event.subject_hmac), 64)
        self.assertNotIn('alice', event.subject_hmac)

    def test_legacy_tv2_call_form(self):
        user = get_user_model().objects.create_user('staffer', password='ManyWordsStrongP4ss!')
        event = record_event(user, 'mfa_device_revoked', 'User', user.pk)
        self.assertEqual((event.actor_id, event.object_type, event.object_id), (user.pk, 'User', str(user.pk)))

    def test_untrusted_forwarded_for_does_not_override_ip(self):
        request = RequestFactory().get('/', REMOTE_ADDR='192.0.2.7', HTTP_X_FORWARDED_FOR='1.1.1.1')
        self.assertEqual(client_ip(request), '192.0.2.7')

    def test_invalid_ip_not_recorded(self):
        request = RequestFactory().get('/', REMOTE_ADDR='not-an-ip')
        event = record_event(request, AuditEvent.Event.LOGIN_BLOCKED, username='alice')
        self.assertIsNone(event.ip_address)

    def test_log_line_cannot_be_forged(self):
        with self.assertLogs('security.audit', level='INFO') as logs:
            record_event(None, 'login_failed\nINFO security.audit event="login_success"', object_type='x\ny')
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn('\n', logs.output[0])
