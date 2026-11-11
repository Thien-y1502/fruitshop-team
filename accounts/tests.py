from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from .models import LoginThrottle


class TV1AuthenticationTests(TestCase):
    username = 'fruitbuyer'
    correct_password = 'G00dPassphrase2026!'

    def setUp(self):
        self.User = get_user_model()
        self.user = self.User.objects.create_user(
            username=self.username,
            email='fruitbuyer@example.com',
            password=self.correct_password,
        )
        self.ip = '203.0.113.42'
        self.login_url = reverse('accounts:login')

    def attempt(self, username, password, **extra):
        return self.client.post(
            self.login_url,
            {'username': username, 'password': password},
            REMOTE_ADDR=self.ip, **extra,
        )

    def test_registration_hashes_password_and_logs_event(self):
        response = self.client.post(reverse('accounts:register'), {
            'username': 'orangefan', 'email': 'orangefan@example.com',
            'password1': 'DifferentLongP4ssword!',
            'password2': 'DifferentLongP4ssword!',
        }, REMOTE_ADDR='192.0.2.4')
        self.assertRedirects(response, self.login_url)
        user = self.User.objects.get(username='orangefan')
        self.assertTrue(user.check_password('DifferentLongP4ssword!'))
        self.assertNotEqual(user.password, 'DifferentLongP4ssword!')
        event = AuditEvent.objects.get(event=AuditEvent.Event.REGISTER)
        self.assertEqual(event.actor_id, user.pk)
        self.assertEqual(event.ip_address, '192.0.2.4')

    def test_duplicate_username_case_insensitive_is_rejected(self):
        response = self.client.post(reverse('accounts:register'), {
            'username': 'FRUITBUYER', 'email': 'new@example.com',
            'password1': 'DifferentLongP4ssword!',
            'password2': 'DifferentLongP4ssword!',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.User.objects.count(), 1)

    def test_login_and_logout_audited(self):
        response = self.attempt(self.username, self.correct_password)
        self.assertRedirects(response, reverse('accounts:dashboard'))
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.LOGIN_SUCCESS, actor=self.user).exists())
        self.assertTrue(self.client.session.get('_auth_user_id'))
        response = self.client.post(reverse('accounts:logout'), REMOTE_ADDR=self.ip)
        self.assertRedirects(response, self.login_url)
        self.assertFalse(self.client.session.get('_auth_user_id'))
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.LOGOUT, actor=self.user).exists())

    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('accounts:logout'))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(self.client.session.get('_auth_user_id'))

    def test_failed_attempts_are_logged_without_passwords(self):
        response = self.attempt(self.username, 'WrongPassword987!', HTTP_USER_AGENT='TV1 test browser')
        self.assertEqual(response.status_code, 200)
        event = AuditEvent.objects.get(event=AuditEvent.Event.LOGIN_FAILED)
        self.assertEqual(event.ip_address, self.ip)
        self.assertIsNone(event.actor)
        self.assertEqual(event.username, self.username)
        self.assertEqual(event.user_agent, 'TV1 test browser')
        self.assertNotIn('WrongPassword987!', str(event.__dict__))
        self.assertEqual(LoginThrottle.objects.count(), 2)

    def test_five_bad_passwords_lock_identity_for_same_ip(self):
        for _ in range(5):
            self.assertEqual(self.attempt(self.username, 'WrongPassword987!').status_code, 200)
        # Even a correct password must not bypass an active lockout.
        response = self.attempt(self.username, self.correct_password)
        self.assertEqual(response.status_code, 429)
        self.assertFalse(self.client.session.get('_auth_user_id'))
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.LOGIN_BLOCKED).exists())

    def test_lockout_expires_and_legitimate_login_recovers(self):
        for _ in range(5):
            self.attempt(self.username, 'WrongPassword987!')
        LoginThrottle.objects.update(
            locked_until=timezone.now() - timedelta(minutes=1),
            window_started_at=timezone.now() - timedelta(minutes=20),
        )
        response = self.attempt(self.username, self.correct_password)
        self.assertRedirects(response, reverse('accounts:dashboard'))
        # Successful login clears identity-specific failure bucket.
        self.assertEqual(LoginThrottle.objects.filter(kind='identity_ip').count(), 0)

    def test_ip_wide_limit_helps_against_username_spraying(self):
        for i in range(20):
            response = self.attempt(f'unknown_user_{i}', 'WrongPassword987!')
            self.assertEqual(response.status_code, 200)
        response = self.attempt('another_user', 'WrongPassword987!')
        self.assertEqual(response.status_code, 429)

    def test_forwarded_for_is_ignored_without_trusted_proxy(self):
        self.attempt(self.username, 'WrongPassword987!', HTTP_X_FORWARDED_FOR='8.8.8.8')
        event = AuditEvent.objects.get(event=AuditEvent.Event.LOGIN_FAILED)
        self.assertEqual(event.ip_address, self.ip)

    def test_external_next_redirect_rejected(self):
        response = self.client.post(
            self.login_url + '?next=https://evil.example/path',
            {'username': self.username, 'password': self.correct_password,
             'next': 'https://evil.example/path'},
        )
        self.assertRedirects(response, reverse('accounts:dashboard'))

    def test_password_change_keeps_session_and_logs(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('accounts:password_change'), {
            'old_password': self.correct_password,
            'new_password1': 'ANewGoodPassphrase2026!',
            'new_password2': 'ANewGoodPassphrase2026!',
        })
        self.assertRedirects(response, reverse('accounts:dashboard'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('ANewGoodPassphrase2026!'))
        self.assertTrue(self.client.session.get('_auth_user_id'))
        self.assertTrue(AuditEvent.objects.filter(
            event=AuditEvent.Event.PASSWORD_CHANGED, actor=self.user,
        ).exists())

    def test_csrf_required_on_login_and_logout(self):
        strict_client = Client(enforce_csrf_checks=True)
        response = strict_client.post(self.login_url, {
            'username': self.username, 'password': self.correct_password,
        })
        self.assertEqual(response.status_code, 403)
        strict_client.force_login(self.user)
        response = strict_client.post(reverse('accounts:logout'))
        self.assertEqual(response.status_code, 403)
