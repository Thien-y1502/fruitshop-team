from urllib.parse import urlencode

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

class TV4RequestLimitsTests(TestCase):

    def test_resource_limit_settings(self):
        self.assertEqual(
            settings.DATA_UPLOAD_MAX_MEMORY_SIZE,
            262144,
        )
        self.assertEqual(
            settings.DATA_UPLOAD_MAX_NUMBER_FIELDS,
            500,
        )
        self.assertEqual(
            settings.DATA_UPLOAD_MAX_NUMBER_FILES,
            0,
        )

    def test_oversized_body_rejected(self):
        response = self.client.post(
            "/",
            data=b"x" * (262144 + 1),
            content_type="application/octet-stream",
        )
        self.assertEqual(response.status_code, 413)

    def test_body_at_limit_accepted(self):
        # The limit middleware lets it through; "/" itself only allows GET/HEAD.
        response = self.client.post(
            "/",
            data=b"x" * 262144,
            content_type="application/octet-stream",
        )

        self.assertEqual(response.status_code, 405)

    def test_too_many_get_fields_rejected(self):
        params = {
            f"field{i}": "value"
            for i in range(501)
        }
        response = self.client.get("/", params)
        self.assertEqual(response.status_code, 400)

    def test_too_many_post_fields_rejected(self):
        params = {
            f"field{i}": "value"
            for i in range(501)
        }
        response = self.client.post(
            "/",
            data=urlencode(params),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(response.status_code, 400)

    def test_file_upload_rejected(self):
        upload = SimpleUploadedFile(
            "test.txt",
            b"test content",
            content_type="text/plain",
        )

        response = self.client.post(
            "/",
            {"file": upload},
        )

        self.assertEqual(response.status_code, 415)

    def test_oversized_body_has_html_error_page(self):
        response = self.client.post(
            "/",
            data=b"x" * (262144 + 1),
            content_type="application/octet-stream",
        )

        self.assertEqual(response.status_code, 413)

        self.assertTrue(
            response["Content-Type"].startswith("text/html")
        )

        self.assertContains(
            response,
            "Yêu cầu vượt giới hạn cho phép.",
            status_code=413,
        )

        self.assertContains(
            response,
            "Về trang chủ",
            status_code=413,
        )

        self.assertIn(
            "Content-Security-Policy",
            response,
        )

    def test_file_upload_has_html_error_page(self):
        upload = SimpleUploadedFile(
            "test.txt",
            b"test content",
            content_type="text/plain",
        )

        response = self.client.post(
            "/",
            {"file": upload},
        )

        self.assertEqual(response.status_code, 415)

        self.assertContains(
            response,
            "Hệ thống không hỗ trợ tải tệp lên.",
            status_code=415,
        )