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

    def visit_FunctionDef(self, node):
        self.functions.append(node.name)
        self.generic_visit(node)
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

    def visit_Call(self, node):
        func = node.func

        if isinstance(func, ast.Name):
            if func.id in {"eval", "mark_safe", "csrf_exempt"}:
                report(
                    self.path, node.lineno,
                    f"Forbidden call: {func.id}",
                )

        if isinstance(func, ast.Attribute):
            if func.attr in {"raw", "mark_safe", "csrf_exempt"}:
                report(
                    self.path, node.lineno,
                    f"Forbidden method: {func.attr}",
                )

            is_cursor_execute = (
                func.attr == "execute"
                and isinstance(func.value, ast.Name)
                and func.value.id == "cursor"
            )

            if is_cursor_execute and node.args:
                query = node.args[0]

                is_literal = (
                    isinstance(query, ast.Constant)
                    and isinstance(query.value, str)
                )

                relative = self.path.relative_to(ROOT).as_posix()

                is_review_exception = (
                    relative == REVIEWED_DYNAMIC_SQL_PATH
                    and "handle" in self.functions
                    and isinstance(query, ast.Name)
                    and query.id == "sql"
                )

                if is_review_exception:
                    warnings.append(
                        f"{location(self.path, node.lineno)}: "
                        "TV5 dynamic grant SQL; manual review required"
                    )
                elif not is_literal:
                    report(
                        self.path, node.lineno,
                        "Dynamic cursor.execute() requires review",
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
        (r"\|\s*safe\b", "Forbidden |safe filter"),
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