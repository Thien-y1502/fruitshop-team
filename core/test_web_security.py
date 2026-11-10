
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils.html import escape


class TV4WebSecurityTests(TestCase):

    def test_login_without_csrf_token(self):
        client = Client(enforce_csrf_checks=True)

        response = client.post(
            reverse("accounts:login"),
            {
                "username": "test",
                "password": "TestPassword123!"
            }
        )

        self.assertEqual(response.status_code, 403)

    def test_register_without_csrf_token(self):
        client = Client(enforce_csrf_checks=True)

        response = client.post(
            reverse("accounts:register"),
            {
                "username": "testuser",
                "password1": "TestPassword123!",
                "password2": "TestPassword123!"
            }
        )

        self.assertEqual(response.status_code, 403)

    def test_logout_without_csrf_token(self):
        user = get_user_model().objects.create_user(
            username="securitytester",
            password="StrongTestPassword123!"
        )

        client = Client(enforce_csrf_checks=True)
        client.force_login(user)

        response = client.post(
            reverse("accounts:logout")
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("_auth_user_id", client.session)

    def test_logout_get_method_not_allowed(self):
        response = self.client.get(
            reverse("accounts:logout")
        )

        self.assertEqual(response.status_code, 405)

    def test_login_with_valid_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        url = reverse("accounts:login")

        page = client.get(url)
        self.assertEqual(page.status_code, 200)

        token = client.cookies["csrftoken"].value

        response = client.post(
            url,
            {
                "username": "nonexistent",
                "password": "WrongPassword123!",
                "csrfmiddlewaretoken": token,
            }
        )

        # Credentials are invalid, but CSRF validation passed.
        self.assertEqual(response.status_code, 200)

    def test_xss_payload_is_escaped_in_login(self):
        payload = "<script>alert(1)</script>"

        response = self.client.post(
            reverse("accounts:login"),
            {
                "username": payload,
                "password": "WrongPassword123!"
            }
        )

        self.assertEqual(response.status_code, 200)

        body = response.content.decode()

        # The script must not appear as executable markup.
        self.assertNotIn(payload, body)
        self.assertIn(str(escape(payload)), body)
