from django.test import TestCase


class SmokeTests(TestCase):
    def test_home_page(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Secure Fruit Shop")

    def test_health(self):
        self.assertEqual(self.client.get("/healthz").json(), {"status": "ok"})
