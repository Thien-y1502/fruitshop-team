from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from .models import AuditEvent
from .services import client_ip, record_event


class AuditServiceTests(TestCase):
    def test_event_contains_minimal_expected_fields(self):
        request = RequestFactory().post('/accounts/login/', REMOTE_ADDR='2001:db8::1')
        user = get_user_model().objects.create_user('customer', password='ManyWordsStrongP4ss!')
        event = record_event(request, AuditEvent.Event.LOGIN_SUCCESS, actor=user)
        self.assertEqual(event.username, 'customer')
        self.assertEqual(event.actor_id, user.pk)
        self.assertEqual(event.ip_address, '2001:db8::1')

    def test_untrusted_forwarded_for_does_not_override_ip(self):
        request = RequestFactory().get('/', REMOTE_ADDR='192.0.2.7', HTTP_X_FORWARDED_FOR='1.1.1.1')
        self.assertEqual(client_ip(request), '192.0.2.7')

    def test_invalid_ip_not_recorded(self):
        request = RequestFactory().get('/', REMOTE_ADDR='not-an-ip')
        event = record_event(request, AuditEvent.Event.LOGIN_BLOCKED, username='alice')
        self.assertIsNone(event.ip_address)
