"""TV4 - QA-02 / SR-01 / SR-02 / SR-03 static security checks."""

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SKIP_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    ".pytest_cache", "staticfiles", "node_modules",
    ".mypy_cache",
}

# Calls that are never allowed, by name or as an attribute (x.eval, os.system, ...).
FORBIDDEN_NAMES = {"eval", "exec", "mark_safe", "csrf_exempt", "RawSQL", "SafeString", "__import__"}
FORBIDDEN_ATTRIBUTES = {"raw", "mark_safe", "extra", "eval", "exec", "SafeString", "RawSQL",
                        "system", "popen", "csrf_exempt"}

SQL_KEYWORDS = re.compile(
    r"\b(?:SELECT|INSERT|UPDATE|DELETE|WITH|CREATE|ALTER|"
    r"DROP|TRUNCATE|GRANT|REVOKE|REPLACE)\b",
    re.IGNORECASE,
)

# TV5 database privilege command: requires separate manual review.
REVIEWED_DYNAMIC_SQL_PATH = (
    "dbsec/management/commands/grant_runtime_privileges.py"
)

errors = []
warnings = []

def location(path, line):
    return f"{path.relative_to(ROOT).as_posix()}:{line}"

def report(path, line, message):
    errors.append(f"{location(path, line)}: {message}")

class PythonSecurityChecker(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.functions = []
        self.cursor_aliases = [set()]

    def visit_FunctionDef(self, node):
        self.functions.append(node.name)
        self.cursor_aliases.append(set())

        try:
            self.generic_visit(node)
        finally:
            self.cursor_aliases.pop()
            self.functions.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ImportFrom(self, node):
        for alias in node.names:
            if alias.name in {"mark_safe", "csrf_exempt", "RawSQL", "SafeString"}:
                report(
                    self.path, node.lineno,
                    f"Forbidden import: {alias.name}",
                )
        self.generic_visit(node)

    def visit_Attribute(self, node):
        if node.attr == "csrf_exempt":
            report(
                self.path,
                node.lineno,
                "Forbidden method: csrf_exempt",
            )

        self.generic_visit(node)

    @staticmethod
    def _is_cursor_factory(node):
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "cursor"
        )

    def visit_Assign(self, node):
        self.generic_visit(node)

        is_cursor = (
            self._is_cursor_factory(node.value)
            or (
                isinstance(node.value, ast.Name)
                and node.value.id in self.cursor_aliases[-1]
            )
        )

        for target in node.targets:
            if isinstance(target, ast.Name):
                if is_cursor:
                    self.cursor_aliases[-1].add(target.id)
                else:
                    self.cursor_aliases[-1].discard(target.id)

    def visit_With(self, node):
        for item in node.items:
            self.visit(item.context_expr)

            if isinstance(item.optional_vars, ast.Name):
                name = item.optional_vars.id

                if self._is_cursor_factory(item.context_expr):
                    self.cursor_aliases[-1].add(name)
                else:
                    self.cursor_aliases[-1].discard(name)

        for statement in node.body:
            self.visit(statement)

    visit_AsyncWith = visit_With

    def visit_Call(self, node):
        func = node.func

        if isinstance(func, ast.Name):
            if func.id in FORBIDDEN_NAMES:
                report(
                    self.path,
                    node.lineno,
                    f"Forbidden call: {func.id}",
                )

        if isinstance(func, ast.Attribute):
            if func.attr in FORBIDDEN_ATTRIBUTES:
                report(
                    self.path,
                    node.lineno,
                    f"Forbidden method: {func.attr}",
                )

            # Detect dynamic SQL regardless of cursor variable name.
            is_sql_execution = (
                func.attr in {"execute", "executemany"}
                and bool(node.args)
            )

            if is_sql_execution:
                query = node.args[0]

                is_literal = (
                    isinstance(query, ast.Constant)
                    and isinstance(query.value, str)
                )

                receiver = func.value

                # A receiver explicitly resembling a database cursor.
                is_cursor_receiver = (
                    isinstance(receiver, ast.Name)
                    and (
                        receiver.id.lower() in {
                            "cursor",
                            "cur",
                            "db_cursor",
                            "sql_cursor",
                        }
                        or receiver.id in self.cursor_aliases[-1]
                    )
                ) or self._is_cursor_factory(receiver)


                # Look for SQL keywords in literal fragments
                # inside f-strings, concatenations and formatting.
                contains_sql = any(
                    SQL_KEYWORDS.search(part.value)
                    for part in ast.walk(query)
                    if isinstance(part, ast.Constant)
                    and isinstance(part.value, str)
                )

                relative = self.path.relative_to(ROOT).as_posix()

                # Existing TV5 exception: retain manual review.
                is_review_exception = (
                    relative == REVIEWED_DYNAMIC_SQL_PATH
                    and func.attr == "execute"
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "cursor"
                    and (
                        (isinstance(query, ast.Name) and query.id == "sql" and "handle" in self.functions)
                        or ("current_grants" in self.functions and isinstance(query, ast.BinOp))
                    )
                )

                if is_review_exception:
                    warnings.append(
                        f"{location(self.path, node.lineno)}: "
                        "TV5 dynamic grant SQL; manual review required"
                    )

                elif (
                    not is_literal
                    and (is_cursor_receiver or contains_sql or relative.split("/")[-2:-1] == ["migrations"])
                ):
                    # Non-constant SQL on a cursor, SQL text built at runtime, or any
                    # schema_editor/cursor execute inside a migration.
                    report(
                        self.path,
                        node.lineno,
                        "Dynamic SQL execution requires review",
                    )

        self.generic_visit(node)

def scan_python(path):
    try:
        source = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source, filename=str(path))
    except (SyntaxError, UnicodeError) as exc:
        report(path, getattr(exc, "lineno", 1) or 1, str(exc))
        return

    PythonSecurityChecker(path).visit(tree)


def scan_template(path):
    source = path.read_text(encoding="utf-8-sig")

    patterns = [
        (r"\|\s*(?:safe|safeseq)\b", "Forbidden |safe filter"),
        (r"{%\s*autoescape\s+off\b", "Autoescape disabled"),
        (r"<style\b", "Inline style block"),
        (r"\bstyle\s*=", "Inline style attribute"),
        (r"\son[a-z]+\s*=", "Inline event handler"),
    ]

    for pattern, message in patterns:
        for match in re.finditer(pattern, source, re.IGNORECASE):
            line = source.count("\n", 0, match.start()) + 1
            report(path, line, message)

    for match in re.finditer(
        r"<script\b[^>]*>", source, re.IGNORECASE | re.DOTALL
    ):
        if not re.search(r"\bsrc\s*=", match.group(), re.IGNORECASE):
            line = source.count("\n", 0, match.start()) + 1
            report(path, line, "Inline script block")


# QA-02 "required configuration": values production must have.
REQUIRED_SETTINGS = {
    "DEBUG": False,
    "SESSION_COOKIE_SECURE": True,
    "SESSION_COOKIE_HTTPONLY": True,
    "SESSION_COOKIE_SAMESITE": "Strict",
    "SESSION_COOKIE_AGE": 1800,
    "CSRF_COOKIE_SECURE": True,
    "SECURE_HSTS_INCLUDE_SUBDOMAINS": True,
    "SECURE_SSL_REDIRECT": True,
    "DATA_UPLOAD_MAX_NUMBER_FILES": 0,
}

PROBE = """
import json
from django.conf import settings
import django
django.setup()
from dbsec.privileges import FORBIDDEN, runtime_grants
from django.apps import apps
tables = [m._meta.db_table for m in apps.get_models()]
grants = runtime_grants(tables)
print(json.dumps({
    "values": {name: getattr(settings, name, None) for name in %r},
    "SECURE_HSTS_SECONDS": settings.SECURE_HSTS_SECONDS,
    "SESSION_COOKIE_NAME": settings.SESSION_COOKIE_NAME,
    "DATA_UPLOAD_MAX_MEMORY_SIZE": settings.DATA_UPLOAD_MAX_MEMORY_SIZE,
    "DATA_UPLOAD_MAX_NUMBER_FIELDS": settings.DATA_UPLOAD_MAX_NUMBER_FIELDS,
    "PASSWORD_HASHER": settings.PASSWORD_HASHERS[0],
    "bad_grants": sorted(t for t, p in grants.items() if FORBIDDEN.intersection(p)),
}))
"""


def read_env_file(path):
    env = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
    return env


def check_required_settings():
    """Load config.settings.production with the staging variable names and check its values."""
    settings_file = ROOT / "config" / "settings" / "production.py"
    env_file = ROOT / "deploy" / "staging.env.example"
    if not settings_file.exists() or not env_file.exists():
        return None
    env = {**os.environ, **read_env_file(env_file), "DJANGO_SETTINGS_MODULE": "config.settings.production"}
    # Fixed interpreter and script, no shell.
    result = subprocess.run(  # nosec B603
        [sys.executable, "-c", PROBE % (tuple(REQUIRED_SETTINGS),)],
        cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    path = settings_file
    if result.returncode != 0:
        report(path, 1, "production settings do not load: " + (result.stderr.strip().splitlines() or ["?"])[-1])
        return False
    data = json.loads(result.stdout.strip().splitlines()[-1])
    for name, expected in REQUIRED_SETTINGS.items():
        if data["values"][name] != expected:
            report(path, 1, f"{name} must be {expected!r}, found {data['values'][name]!r}")
    if data["SECURE_HSTS_SECONDS"] < 31536000:
        report(path, 1, "SECURE_HSTS_SECONDS must be at least one year")
    if not data["SESSION_COOKIE_NAME"].startswith("__Host-"):
        report(path, 1, "SESSION_COOKIE_NAME must use the __Host- prefix")
    if data["DATA_UPLOAD_MAX_MEMORY_SIZE"] > 256 * 1024 or data["DATA_UPLOAD_MAX_NUMBER_FIELDS"] > 500:
        report(path, 1, "request size limits are above SR-18")
    if "Argon2" not in data["PASSWORD_HASHER"]:
        report(path, 1, "the first password hasher must be Argon2 (SR-04)")
    if data["bad_grants"]:
        report(path, 1, "runtime grants contain DDL/ALL on " + ", ".join(data["bad_grants"]))
    return True


def main():
    checked = 0

    for directory, dirs, files in os.walk(ROOT):
        dirs[:] = [
            name for name in dirs
            if name not in SKIP_DIRS
        ]

        for filename in files:
            path = Path(directory) / filename

            if path.suffix not in {".py", ".html"}:
                continue

            if path.suffix == ".py" and (
                filename == "tests.py"
                or filename.startswith(("test_", "tests_"))
            ):
                continue

            checked += 1

            if path.suffix == ".py":
                scan_python(path)
            else:
                scan_template(path)

    settings_checked = check_required_settings()

    for warning in warnings:
        print(f"WARN: {warning}")

    for error in errors:
        print(f"FAIL: {error}")

    if errors:
        print(f"QA-02 FAILED: {len(errors)} finding(s)")
        return 1

    print(f"QA-02 preliminary scan PASS: {checked} files")
    if settings_checked:
        print(f"Required production settings PASS: {len(REQUIRED_SETTINGS) + 5} checks")
    print(f"Manual review items: {len(warnings)}")
    return 0

if __name__ == "__main__":
    sys.exit(main())