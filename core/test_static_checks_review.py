"""QA-02 review 20/11: patterns the scanner missed before (TV4 item 4, done by TV5)."""
from django.test import SimpleTestCase

from core.test_static_checks import TV4StaticChecksTests

CASES = [
    ("def q(c, name):\n    c.execute(\"SELECT * FROM t WHERE n = '%s'\" % name)\n", "Dynamic SQL"),
    ("from django.db import connection\ndef q(v):\n    connection.cursor().execute(f\"SELECT {v}\")\n",
     "Dynamic SQL"),
    ("def q(m, v):\n    return m.objects.extra(where=[f\"id={v}\"])\n", "Forbidden method: extra"),
    ("from django.db.models.expressions import RawSQL\n", "Forbidden import: RawSQL"),
    ("from django.db.models import expressions\nx = expressions.RawSQL('1', [])\n", "Forbidden method: RawSQL"),
    ("from django.utils import safestring\nx = safestring.SafeString('<b>')\n", "Forbidden method: SafeString"),
    ("from django.views.decorators import csrf\n@csrf.csrf_exempt\ndef v(r):\n    pass\n", "csrf_exempt"),
    ("def run(code):\n    exec(code)\n", "Forbidden call: exec"),
    ("import os\ndef run(cmd):\n    os.system(cmd)\n", "Forbidden method: system"),
    ("import builtins\ndef run(x):\n    return builtins.eval(x)\n", "Forbidden method: eval"),
]


class StaticChecksReviewTests(SimpleTestCase):
    run_scanner = TV4StaticChecksTests.run_scanner
    assert_detected = TV4StaticChecksTests.assert_detected

    def test_review_patterns_are_rejected(self):
        for source, message in CASES:
            with self.subTest(message=message, source=source):
                self.assert_detected("app/views.py", source, message)

    def test_safeseq_filter_is_rejected(self):
        self.assert_detected("app/templates/x.html", "{{ items|safeseq }}", "Forbidden |safe filter")

    def test_migrations_are_scanned(self):
        self.assert_detected(
            "app/migrations/0002_x.py",
            "def forwards(apps, schema_editor):\n    schema_editor.execute(f\"DROP TABLE {apps}\")\n",
            "Dynamic SQL",
        )
