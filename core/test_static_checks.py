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
            "Dynamic SQL execution requires review",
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

    def test_dynamic_sql_with_other_cursor_name(self):
        source = """
def query(c, name):
    c.execute("SELECT * FROM users WHERE name='%s'" % name)
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Dynamic SQL execution requires review",
        )

    def test_chained_cursor_execute(self):
        source = """
def query(connection, name):
    connection.cursor().execute(
        f"SELECT * FROM users WHERE name = '{name}'"
    )
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Dynamic SQL execution requires review",
        )

    def test_dynamic_executemany(self):
        source = """
def query(c, table, rows):
    c.executemany(
        f"INSERT INTO {table} (name) VALUES (%s)",
        rows,
    )
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Dynamic SQL execution requires review",
        )

    def test_extra_query_rejected(self):
        source = """
def query(Product, name):
    return Product.objects.extra(
        where=[f"name = '{name}'"]
    )
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Forbidden method: extra",
        )

    def test_rawsql_rejected(self):
        source = """
from django.db.models.expressions import RawSQL

def query(name):
    return RawSQL(f"name = '{name}'", [])
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Forbidden call: RawSQL",
        )

    def test_safestring_rejected(self):
        source = """
from django.utils.safestring import SafeString

def render_value(value):
    return SafeString(value)
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Forbidden call: SafeString",
        )

    def test_csrf_exempt_decorator_alias(self):
        source = """
from django.views.decorators import csrf

@csrf.csrf_exempt
def example(request):
    return None
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Forbidden method: csrf_exempt",
        )

    def test_safeseq_template_filter_rejected(self):
        self.assert_detected(
            "app/templates/example.html",
            "{{ items|safeseq }}",
            "Forbidden |safe filter",
        )

    def test_non_sql_execute_method_passes(self):
        source = """
def run(job, payload):
    job.execute(payload)
"""
        code, output = self.run_scanner(
            "app/views.py",
            source,
        )
        self.assertEqual(code, 0, output)
        self.assertIn("PASS", output)

    def test_non_sql_executemany_method_passes(self):
        source = """
def run(worker, commands):
    worker.executemany(commands)
"""
        code, output = self.run_scanner(
            "app/views.py",
            source,
        )
        self.assertEqual(code, 0, output)
        self.assertIn("PASS", output)

    def test_dynamic_cursor_sql_variable_rejected(self):
        source = """
def query(cursor, sql):
    cursor.execute(sql)
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Dynamic SQL execution requires review",
        )

    def test_cursor_alias_variable_rejected(self):
        source = """
def query(connection, sql):
    c = connection.cursor()
    c.execute(sql)
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Dynamic SQL execution requires review",
        )

    def test_cursor_context_manager_alias_rejected(self):
        source = """
def query(connection, sql):
    with connection.cursor() as c:
        c.execute(sql)
"""
        self.assert_detected(
            "app/views.py",
            source,
            "Dynamic SQL execution requires review",
        )