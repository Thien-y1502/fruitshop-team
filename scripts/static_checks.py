"""TV4 - QA-02 / SR-01 / SR-02 / SR-03 static security checks."""

import ast
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SKIP_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    ".pytest_cache", "staticfiles", "node_modules",
    "migrations", ".mypy_cache",
}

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
            if alias.name in {"mark_safe", "csrf_exempt"}:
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
            forbidden_calls = {
                "eval",
                "mark_safe",
                "csrf_exempt",
                "RawSQL",
                "SafeString",
            }

            if func.id in forbidden_calls:
                report(
                    self.path,
                    node.lineno,
                    f"Forbidden call: {func.id}",
                )

        if isinstance(func, ast.Attribute):
            forbidden_methods = {
                "raw",
                "mark_safe",
                "extra",
            }

            if func.attr in forbidden_methods:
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
                    and "handle" in self.functions
                    and func.attr == "execute"
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "cursor"
                    and isinstance(query, ast.Name)
                    and query.id == "sql"
                )

                if is_review_exception:
                    warnings.append(
                        f"{location(self.path, node.lineno)}: "
                        "TV5 dynamic grant SQL; manual review required"
                    )

                elif (
                    not is_literal
                    and (is_cursor_receiver or contains_sql)
                ):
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

    for warning in warnings:
        print(f"WARN: {warning}")

    for error in errors:
        print(f"FAIL: {error}")

    if errors:
        print(f"QA-02 FAILED: {len(errors)} finding(s)")
        return 1

    print(f"QA-02 preliminary scan PASS: {checked} files")
    print(f"Manual review items: {len(warnings)}")
    return 0

if __name__ == "__main__":
    sys.exit(main())