"""TV1 acceptance tests: FR-02, FR-03, SR-04..SR-08, SR-15, SR-19, DR-08."""
import logging
import re
from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.db.models import ProtectedError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from audit.services import subject_hmac
from .models import LoginThrottle

PASSWORD = 'G00dPassphrase2026!'
WRONG = 'WrongPassword987!'
CSRF_INPUT = re.compile(rb'<input type="hidden" name="csrfmiddlewaretoken" value="[^"]+">')


def strip_csrf(content):
    return CSRF_INPUT.sub(b'', content)


class AccountTestBase(TestCase):
    username = 'fruitbuyer'
    ip = '203.0.113.42'

    def setUp(self):
        self.User = get_user_model()
        self.user = self.User.objects.create_user(username=self.username, password=PASSWORD)
        self.login_url = reverse('accounts:login')
        self.register_url = reverse('accounts:register')

    def attempt(self, username, password, client=None, ip=None, **extra):
        return (client or self.client).post(
            self.login_url,
            {'username': username, 'password': password},
            REMOTE_ADDR=ip or self.ip, **extra,
        )

    def register(self, username, password='DifferentLongP4ssword!', ip='192.0.2.4', **data):
        return self.client.post(self.register_url, {
            'username': username, 'password1': password, 'password2': password, **data,
        }, REMOTE_ADDR=ip)


class RegistrationTests(AccountTestBase):
    """FR-02, SR-04, SR-08."""

    def test_username_and_password_are_enough(self):
        response = self.register('orangefan')
        self.assertRedirects(response, self.login_url)
        user = self.User.objects.get(username='orangefan')
        self.assertTrue(user.is_active)
        self.assertEqual(user.email, '')
        self.assertTrue(user.check_password('DifferentLongP4ssword!'))
        event = AuditEvent.objects.get(event=AuditEvent.Event.REGISTER)
        self.assertEqual(event.actor_id, user.pk)
        self.assertEqual(event.ip_address, '192.0.2.4')

    def test_registration_form_does_not_ask_for_email(self):
        response = self.client.get(self.register_url)
        self.assertNotContains(response, 'name="email"')
        self.assertNotContains(response, 'Email')
        self.assertEqual(list(response.context['form'].fields), ['username', 'password1', 'password2'])

    def test_submitted_email_is_ignored(self):
        self.register('peachfan', email='peach@example.com')
        self.assertEqual(self.User.objects.get(username='peachfan').email, '')

    def test_password_is_hashed_with_argon2(self):
        self.register('kiwifan')
        self.assertTrue(self.User.objects.get(username='kiwifan').password.startswith('argon2$argon2id$'))

    def test_cyrillic_lookalike_username_rejected(self):
        response = self.register('аdmin')  # first letter is Cyrillic
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'chữ cái không dấu')
        self.assertFalse(self.User.objects.filter(username='аdmin').exists())

    def test_accented_username_rejected(self):
        self.register('nguyễn')
        self.assertEqual(self.User.objects.count(), 1)

    def test_username_minimum_three_characters(self):
        self.assertEqual(self.register('ab').status_code, 200)
        self.assertFalse(self.User.objects.filter(username='ab').exists())
        self.assertRedirects(self.register('abc'), self.login_url)

    def test_duplicate_username_case_insensitive_is_rejected(self):
        response = self.register('FRUITBUYER')
        self.assertContains(response, 'Tên đăng nhập đã được sử dụng.')
        self.assertEqual(self.User.objects.count(), 1)

    def test_password_rules_in_vietnamese(self):
        cases = {
            'Ab1!' + 'x' * 7: 'ít nhất 12 ký tự',       # 11 characters
            'Ab1!' + 'x' * 125: '128',                   # 129 characters
            '123123123123': None,                        # common
            '845902384756129': None,                     # numeric only
        }
        for index, (password, message) in enumerate(cases.items()):
            with self.subTest(length=len(password)):
                response = self.register(f'rule{index}', password=password)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(self.User.objects.filter(username=f'rule{index}').exists())
                self.assertNotContains(response, 'This password')
                if message:
                    self.assertContains(response, message)

    def test_password_of_twelve_characters_accepted(self):
        self.assertRedirects(self.register('twelve', password='Xk9#mQ2!vL7p'), self.login_url)

    def test_eight_registrations_per_ip_per_hour(self):
        for i in range(8):
            self.register(f'buyer{i}', ip='198.51.100.9')
        response = self.register('buyer8', ip='198.51.100.9')
        self.assertEqual(response.status_code, 429)
        self.assertFalse(self.User.objects.filter(username='buyer8').exists())
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.REGISTER_BLOCKED).exists())
        # Another IP is not affected.
        self.assertRedirects(self.register('buyer9', ip='198.51.100.10'), self.login_url)

    def test_registration_limit_expires_after_an_hour(self):
        for i in range(8):
            self.register(f'late{i}', ip='198.51.100.11')
        LoginThrottle.objects.update(window_started_at=timezone.now() - timedelta(minutes=61))
        self.assertRedirects(self.register('late8', ip='198.51.100.11'), self.login_url)


class LoginTests(AccountTestBase):
    def test_login_and_logout_audited(self):
        response = self.attempt(self.username, PASSWORD)
        self.assertRedirects(response, reverse('accounts:dashboard'))
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.LOGIN_SUCCESS, actor=self.user).exists())
        self.assertTrue(self.client.session.get('_auth_user_id'))
        response = self.client.post(reverse('accounts:logout'), REMOTE_ADDR=self.ip)
        self.assertRedirects(response, self.login_url)
        self.assertFalse(self.client.session.get('_auth_user_id'))
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.LOGOUT, actor=self.user).exists())

    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('accounts:logout')).status_code, 405)
        self.assertTrue(self.client.session.get('_auth_user_id'))

    def test_external_next_redirect_rejected(self):
        response = self.client.post(
            self.login_url + '?next=https://evil.example/path',
            {'username': self.username, 'password': PASSWORD, 'next': 'https://evil.example/path'},
        )
        self.assertRedirects(response, reverse('accounts:dashboard'))

    def test_csrf_required_on_login_and_logout(self):
        strict_client = Client(enforce_csrf_checks=True)
        response = strict_client.post(self.login_url, {'username': self.username, 'password': PASSWORD})
        self.assertEqual(response.status_code, 403)
        strict_client.force_login(self.user)
        self.assertEqual(strict_client.post(reverse('accounts:logout')).status_code, 403)

    def test_staff_account_fails_like_a_wrong_password(self):
        self.User.objects.create_user('shopstaff', password=PASSWORD, is_staff=True)
        staff = self.attempt('shopstaff', PASSWORD, client=Client())
        wrong = self.attempt('shopstaff', WRONG, client=Client())
        self.assertEqual(staff.status_code, 200)
        self.assertEqual(strip_csrf(staff.content), strip_csrf(wrong.content))


class ThrottleTests(AccountTestBase):
    """SR-05 limits: the 41st / 11th / 31st attempt is refused, even with the right password."""

    def assert_blocked(self, response, client=None):
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Thông tin đăng nhập không hợp lệ.')
        self.assertNotIn('_auth_user_id', (client or self.client).session)

    def test_eleventh_attempt_for_same_name_and_ip_is_blocked(self):
        for _ in range(10):
            self.attempt(self.username, WRONG)
        self.assert_blocked(self.attempt(self.username, PASSWORD))
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.LOGIN_BLOCKED).exists())
        # The same name from another IP is still allowed (account limit is 30).
        self.assertRedirects(self.attempt(self.username, PASSWORD, ip='203.0.113.43'),
                             reverse('accounts:dashboard'))

    def test_thirty_first_attempt_on_account_from_any_ip_is_blocked(self):
        for i in range(30):
            self.attempt(self.username, WRONG, ip=f'198.18.0.{i + 1}')
        self.assert_blocked(self.attempt(self.username, PASSWORD, ip='198.18.1.1'))

    def test_forty_first_attempt_from_one_ip_is_blocked(self):
        for i in range(40):
            self.attempt(f'unknown_user_{i}', WRONG)
        self.assert_blocked(self.attempt(self.username, PASSWORD))
        self.assertRedirects(self.attempt(self.username, PASSWORD, ip='203.0.113.99'),
                             reverse('accounts:dashboard'))

    def test_success_refunds_only_its_own_slot(self):
        for _ in range(9):
            self.attempt(self.username, WRONG)
        self.assertRedirects(self.attempt(self.username, PASSWORD), reverse('accounts:dashboard'))
        self.assertEqual(sorted(LoginThrottle.objects.values_list('failures', flat=True)), [9, 9, 9])

    def test_lock_expires_after_the_window(self):
        for _ in range(10):
            self.attempt(self.username, WRONG)
        LoginThrottle.objects.update(window_started_at=timezone.now() - timedelta(minutes=16))
        self.assertRedirects(self.attempt(self.username, PASSWORD), reverse('accounts:dashboard'))

    def test_rotating_spoofed_ip_headers_do_not_bypass_the_limit(self):
        for i in range(10):
            self.attempt(self.username, WRONG, HTTP_X_FORWARDED_FOR=f'8.8.{i}.8',
                         HTTP_X_APPENGINE_USER_IP=f'9.9.{i}.9', HTTP_X_REAL_IP=f'7.7.{i}.7')
        self.assert_blocked(self.attempt(self.username, PASSWORD, HTTP_X_FORWARDED_FOR='1.2.3.4',
                                         HTTP_X_APPENGINE_USER_IP='5.6.7.8'))

    def test_forwarded_for_is_ignored_without_trusted_proxy(self):
        self.attempt(self.username, WRONG, HTTP_X_FORWARDED_FOR='8.8.8.8')
        self.assertEqual(AuditEvent.objects.get(event=AuditEvent.Event.LOGIN_FAILED).ip_address, self.ip)

    @override_settings(TRUSTED_PROXY_CIDRS=['10.0.0.0/8'])
    def test_unknown_client_ip_behind_proxy_is_refused_not_shared(self):
        for i in range(12):
            response = self.attempt(self.username, PASSWORD, ip='10.0.0.5', HTTP_X_FORWARDED_FOR=f'garbage{i}')
            self.assert_blocked(response)
        self.assertEqual(LoginThrottle.objects.count(), 0)
        # A real client behind the same proxy is not locked out by those requests.
        response = self.attempt(self.username, PASSWORD, ip='10.0.0.6', HTTP_X_FORWARDED_FOR='203.0.113.7')
        self.assertRedirects(response, reverse('accounts:dashboard'))
        self.assertEqual(AuditEvent.objects.get(event=AuditEvent.Event.LOGIN_SUCCESS).ip_address, '203.0.113.7')

    def test_locked_and_invalid_logins_are_publicly_indistinguishable(self):
        """SR-07: unknown name, wrong password and lockout give the same response."""
        unknown = self.attempt('nobody_here', WRONG, client=Client())
        wrong = self.attempt(self.username, WRONG, client=Client())
        for _ in range(9):
            self.attempt(self.username, WRONG)
        locked = self.attempt(self.username, PASSWORD, client=Client())
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.LOGIN_BLOCKED).exists())
        self.assertEqual({unknown.status_code, wrong.status_code, locked.status_code}, {200})
        self.assertEqual(strip_csrf(unknown.content).replace(b'nobody_here', b'X'),
                         strip_csrf(wrong.content).replace(self.username.encode(), b'X'))
        self.assertEqual(strip_csrf(wrong.content), strip_csrf(locked.content))


class AuditPrivacyTests(AccountTestBase):
    """SR-19: no username or password in the audit table or the log."""

    def test_failed_login_stores_hmac_not_the_typed_name(self):
        typed = 'MatKhauBiMat#2026'  # a password typed into the username box
        with self.assertLogs('security.audit', level='INFO') as logs:
            self.attempt(typed, WRONG, HTTP_USER_AGENT='TV1 test\r\nbrowser')
        event = AuditEvent.objects.get(event=AuditEvent.Event.LOGIN_FAILED)
        self.assertIsNone(event.actor)
        self.assertEqual(event.subject_hmac, subject_hmac(typed))
        self.assertEqual(event.ip_address, self.ip)
        self.assertEqual(event.user_agent, 'TV1 test??browser')
        stored = ' '.join(str(value) for value in event.__dict__.values())
        self.assertNotIn(typed, stored)
        self.assertNotIn(WRONG, stored)
        self.assertNotIn(typed, '\n'.join(logs.output))
        self.assertNotIn(WRONG, '\n'.join(logs.output))

    def test_events_of_a_known_account_keep_only_its_id(self):
        self.attempt(self.username, PASSWORD)
        event = AuditEvent.objects.get(event=AuditEvent.Event.LOGIN_SUCCESS)
        self.assertEqual(event.actor_id, self.user.pk)
        self.assertEqual(event.subject_hmac, '')
        self.assertFalse(hasattr(event, 'username'))

    def test_every_event_reaches_the_security_log(self):
        logger = logging.getLogger('security.audit')
        with self.assertLogs(logger, level='INFO') as logs:
            self.attempt(self.username, WRONG)
            self.attempt(self.username, PASSWORD)
        self.assertTrue(any('"login_failed"' in line for line in logs.output))
        self.assertTrue(any('"login_success"' in line for line in logs.output))
        self.assertFalse(any(self.username in line for line in logs.output))

    def test_dashboard_shows_vietnamese_event_names_and_no_email(self):
        self.attempt(self.username, PASSWORD)
        response = self.client.get(reverse('accounts:dashboard'))
        self.assertContains(response, 'Đăng nhập thành công')
        self.assertNotContains(response, 'Email')

    def test_account_with_audit_history_cannot_be_deleted(self):
        self.attempt(self.username, PASSWORD)
        with self.assertRaises(ProtectedError):
            self.user.delete()


class SessionTests(AccountTestBase):
    """FR-03, SR-15."""

    def test_password_change_keeps_session_and_logs(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('accounts:password_change'), {
            'old_password': PASSWORD,
            'new_password1': 'ANewGoodPassphrase2026!',
            'new_password2': 'ANewGoodPassphrase2026!',
        })
        self.assertRedirects(response, reverse('accounts:dashboard'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('ANewGoodPassphrase2026!'))
        self.assertTrue(self.client.session.get('_auth_user_id'))
        self.assertTrue(AuditEvent.objects.filter(event=AuditEvent.Event.PASSWORD_CHANGED, actor=self.user).exists())

    def test_password_change_logs_out_other_sessions(self):
        first, second = Client(), Client()
        self.attempt(self.username, PASSWORD, client=first)
        self.attempt(self.username, PASSWORD, client=second)
        first.post(reverse('accounts:password_change'), {
            'old_password': PASSWORD,
            'new_password1': 'ANewGoodPassphrase2026!',
            'new_password2': 'ANewGoodPassphrase2026!',
        })
        response = second.get(reverse('accounts:dashboard'))
        self.assertRedirects(response, f"{self.login_url}?next={reverse('accounts:dashboard')}")
        self.assertNotIn('_auth_user_id', second.session)
        self.assertEqual(first.get(reverse('accounts:dashboard')).status_code, 200)

    @override_settings(SESSION_COOKIE_NAME='__Host-sessionid', SESSION_COOKIE_SECURE=True)
    def test_session_cookie_flags_and_rotation(self):
        client = Client()
        client.cookies['__Host-sessionid'] = 'attacker-chosen-session-id'
        response = self.attempt(self.username, PASSWORD, client=client, secure=True)
        cookie = response.cookies['__Host-sessionid']
        self.assertNotEqual(cookie.value, 'attacker-chosen-session-id')
        self.assertTrue(cookie['secure'])
        self.assertTrue(cookie['httponly'])
        self.assertEqual(cookie['samesite'], 'Strict')
        self.assertEqual(str(cookie['max-age']), '1800')
        self.assertEqual(cookie['path'], '/')
        self.assertEqual(cookie['domain'], '')
        before = client.session.session_key
        client.post(reverse('accounts:logout'), secure=True)
        self.assertNotEqual(client.session.session_key, before)


class CleanupCommandTests(AccountTestBase):
    """DR-08."""

    def test_cleanup_removes_only_expired_counters(self):
        now = timezone.now()
        LoginThrottle.objects.create(key_hash='a' * 64, kind='ip', failures=3,
                                     window_started_at=now - timedelta(hours=2))
        LoginThrottle.objects.create(key_hash='b' * 64, kind='ip', failures=3, window_started_at=now)
        LoginThrottle.objects.create(key_hash='c' * 64, kind='ip', failures=40,
                                     window_started_at=now - timedelta(hours=2),
                                     locked_until=now + timedelta(minutes=5))
        out = StringIO()
        call_command('cleanup_login_throttle', stdout=out)
        self.assertEqual(sorted(LoginThrottle.objects.values_list('key_hash', flat=True)), ['b' * 64, 'c' * 64])
        self.assertIn('Removed 1', out.getvalue())

    def test_daily_cleanup_clears_sessions_and_keeps_audit(self):
        self.attempt(self.username, PASSWORD)
        Session.objects.update(expire_date=timezone.now() - timedelta(minutes=1))
        LoginThrottle.objects.update(window_started_at=timezone.now() - timedelta(hours=2))
        audit_rows = AuditEvent.objects.count()
        call_command('daily_cleanup', stdout=StringIO())
        self.assertEqual(Session.objects.count(), 0)
        self.assertEqual(LoginThrottle.objects.count(), 0)
        self.assertEqual(AuditEvent.objects.count(), audit_rows)
        self.assertTrue(self.User.objects.filter(pk=self.user.pk).exists())

    def test_deactivate_test_accounts(self):
        dast = self.User.objects.create_user('dast_a1b2c3', password=PASSWORD)
        staff = self.User.objects.create_user('dast_staff', password=PASSWORD, is_staff=True)
        client = Client()
        self.attempt('dast_a1b2c3', PASSWORD, client=client, ip='192.0.2.50')
        call_command('deactivate_test_accounts', '--prefix', 'dast_', stdout=StringIO())
        dast.refresh_from_db()
        staff.refresh_from_db()
        self.user.refresh_from_db()
        self.assertFalse(dast.is_active)
        self.assertTrue(staff.is_active)
        self.assertTrue(self.user.is_active)
        self.assertNotEqual(client.get(reverse('accounts:dashboard')).status_code, 200)
