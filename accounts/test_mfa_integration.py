
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class StaffMFAGuardTests(TestCase):

    def setUp(self):
        self.password = "StrongTestPassword2026!"
        self.User = get_user_model()
        self.login_url = reverse("accounts:login")

    def check_login_blocked(self, username):
        response = self.client.post(
            self.login_url,
            {
                "username": username,
                "password": self.password,
            },
        )

        # Staff/Admin must not receive an authenticated session
        self.assertNotIn(
            "_auth_user_id",
            self.client.session,
        )
        self.assertIn(response.status_code, (200, 403))

    def test_staff_cannot_bypass_mfa(self):
        self.User.objects.create_user(
            username="test_staff",
            password=self.password,
            is_staff=True,
        )
        self.check_login_blocked("test_staff")

    def test_superuser_cannot_bypass_mfa(self):
        self.User.objects.create_superuser(
            username="test_admin",
            email="admin@example.com",
            password=self.password,
        )
        self.check_login_blocked("test_admin")
