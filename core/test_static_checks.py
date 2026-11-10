"""TV4 - Tests for the QA-02 static security scanner."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from django.test import SimpleTestCase


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCANNER = PROJECT_ROOT / "scripts" / "static_checks.py"


class TV4StaticChecksTests(SimpleTestCase):

    def run_scanner(self, relative_path, source):
        """Run the scanner in an isolated temporary project."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            scanner_copy = root / "scripts" / "static_checks.py"
            scanner_copy.parent.mkdir(parents=True)
            shutil.copyfile(SCANNER, scanner_copy)

            target = root / relative_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(source, encoding="utf-8")

            result = subprocess.run(
                [sys.executable, str(scanner_copy)],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )

            return result.returncode, (
                result.stdout + result.stderr
            )

    def assert_detected(self, relative_path, source, message):
        code, output = self.run_scanner(
            relative_path, source
        )
        self.assertEqual(code, 1, output)
        self.assertIn(message, output)

    def test_safe_parameterized_sql_passes(self):
        source = '''
def query(cursor, value):
    cursor.execute(
        "SELECT id FROM products WHERE id = %s",
        [value],
    )
'''
        code, output = self.run_scanner(
            "app/views.py", source
        )
        self.assertEqual(code, 0, output)
        self.assertIn("PASS", output)

    def test_comments_and_strings_do_not_trigger(self):
        source = '''
# eval("1 + 1") is forbidden in production.
def example():
    return "mark_safe and csrf_exempt"
'''
        code, output = self.run_scanner(
            "app/views.py", source
        )
        self.assertEqual(code, 0, output)

    def test_raw_sql_is_rejected(self):
        self.assert_detected(
            "app/views.py",
            'def query(model):\n'
            '    return model.objects.raw("SELECT 1")\n',
            "Forbidden method: raw",
        )

    def test_mark_safe_is_rejected(self):
        self.assert_detected(
            "app/views.py",
            'from django.utils.safestring import mark_safe\n',
            "Forbidden import: mark_safe",
        )

    def test_csrf_exempt_is_rejected(self):
        self.assert_detected(
            "app/views.py",
            'from django.views.decorators.csrf '
            'import csrf_exempt\n',
            "Forbidden import: csrf_exempt",
        )

    def test_eval_is_rejected(self):
        self.assert_detected(
            "app/views.py",
            'def run(data):\n'
            '    return eval(data)\n',
            "Forbidden call: eval",
        )

    def test_dynamic_sql_is_rejected(self):
        self.assert_detected(
            "app/views.py",
            'def query(cursor, user_id):\n'
            '    cursor.execute('
            'f"SELECT * FROM users WHERE id = {user_id}")\n',
            "Dynamic cursor.execute() requires review",
        )

    def test_safe_template_filter_is_rejected(self):
        self.assert_detected(
            "app/templates/example.html",
            "{{ user_input|safe }}",
            "Forbidden |safe filter",
        )

    def test_inline_css_is_rejected(self):
        self.assert_detected(
            "app/templates/example.html",
            "<style>body { color: red; }</style>",
            "Inline style block",
        )

    def test_inline_event_handler_is_rejected(self):
        self.assert_detected(
            "app/templates/example.html",
            '<button onclick="run()">Test</button>',
            "Inline event handler",
        )