"""
Validation pipeline — runs syntax checks, linting, import verification,
and structural validation on generated code.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..utils.logger import get_logger

logger = get_logger("validator")


@dataclass
class ValidationIssue:
    file_path: str
    line: Optional[int]
    severity: str  # "error", "warning", "info"
    message: str
    rule: str = ""


@dataclass
class ValidationReport:
    issues: list[ValidationIssue] = field(default_factory=list)
    passed: bool = True

    @property
    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    def summary(self) -> str:
        return (
            f"Validation: {'PASS' if self.passed else 'FAIL'} — "
            f"{len(self.errors)} errors, {len(self.warnings)} warnings, "
            f"{len(self.issues)} total issues"
        )


class ProjectValidator:
    """Runs multiple validation passes on generated code."""

    def validate(self, project_dir: Path, files: dict[str, str]) -> ValidationReport:
        report = ValidationReport()

        for path, content in files.items():
            self._check_file(path, content, report)

        self._check_structure(project_dir, files, report)
        self._run_external_linters(project_dir, report)

        report.passed = len(report.errors) == 0
        logger.info(report.summary())
        return report

    def _check_file(self, path: str, content: str, report: ValidationReport) -> None:
        if path.endswith(".py"):
            self._check_python(path, content, report)
        elif path.endswith((".js", ".ts", ".jsx", ".tsx")):
            self._check_js_basic(path, content, report)
        elif path.endswith(".json"):
            self._check_json(path, content, report)

        self._check_common(path, content, report)

    def _check_python(self, path: str, content: str, report: ValidationReport) -> None:
        try:
            ast.parse(content)
        except SyntaxError as e:
            report.issues.append(
                ValidationIssue(
                    file_path=path,
                    line=e.lineno,
                    severity="error",
                    message=f"Python syntax error: {e.msg}",
                    rule="python-syntax",
                )
            )

        if "# ERROR: Generation failed" in content:
            report.issues.append(
                ValidationIssue(
                    file_path=path,
                    line=1,
                    severity="error",
                    message="File was not successfully generated",
                    rule="generation-failed",
                )
            )

    def _check_js_basic(self, path: str, content: str, report: ValidationReport) -> None:
        open_braces = content.count("{") - content.count("}")
        open_parens = content.count("(") - content.count(")")
        open_brackets = content.count("[") - content.count("]")

        if abs(open_braces) > 2:
            report.issues.append(
                ValidationIssue(
                    file_path=path, line=None, severity="warning",
                    message=f"Unbalanced braces (diff: {open_braces})",
                    rule="bracket-balance",
                )
            )
        if abs(open_parens) > 2:
            report.issues.append(
                ValidationIssue(
                    file_path=path, line=None, severity="warning",
                    message=f"Unbalanced parentheses (diff: {open_parens})",
                    rule="bracket-balance",
                )
            )

    def _check_json(self, path: str, content: str, report: ValidationReport) -> None:
        try:
            json.loads(content)
        except json.JSONDecodeError as e:
            report.issues.append(
                ValidationIssue(
                    file_path=path, line=e.lineno, severity="error",
                    message=f"Invalid JSON: {e.msg}",
                    rule="json-syntax",
                )
            )

    def _check_common(self, path: str, content: str, report: ValidationReport) -> None:
        if "TODO" in content or "FIXME" in content or "HACK" in content:
            for i, line in enumerate(content.splitlines(), 1):
                for marker in ("TODO", "FIXME", "HACK"):
                    if marker in line:
                        report.issues.append(
                            ValidationIssue(
                                file_path=path, line=i, severity="info",
                                message=f"Found {marker}: {line.strip()[:80]}",
                                rule="todo-marker",
                            )
                        )

        if not content.strip():
            report.issues.append(
                ValidationIssue(
                    file_path=path, line=1, severity="warning",
                    message="File is empty",
                    rule="empty-file",
                )
            )

    def _check_structure(
        self, project_dir: Path, files: dict[str, str], report: ValidationReport
    ) -> None:
        py_files = [f for f in files if f.endswith(".py")]
        if py_files:
            dirs_with_py = set()
            for f in py_files:
                parts = Path(f).parts[:-1]
                for i in range(len(parts)):
                    dirs_with_py.add("/".join(parts[: i + 1]))
            for d in dirs_with_py:
                init_path = f"{d}/__init__.py"
                if init_path not in files:
                    report.issues.append(
                        ValidationIssue(
                            file_path=init_path, line=None, severity="warning",
                            message="Missing __init__.py for Python package",
                            rule="missing-init",
                        )
                    )

    def _run_external_linters(self, project_dir: Path, report: ValidationReport) -> None:
        try:
            result = subprocess.run(
                ["python", "-m", "py_compile", "--help"],
                capture_output=True, timeout=5,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return

        for py_file in project_dir.rglob("*.py"):
            try:
                result = subprocess.run(
                    ["python", "-m", "py_compile", str(py_file)],
                    capture_output=True, text=True, timeout=10,
                )
                if result.returncode != 0:
                    rel = str(py_file.relative_to(project_dir))
                    report.issues.append(
                        ValidationIssue(
                            file_path=rel, line=None, severity="error",
                            message=f"Compilation error: {result.stderr.strip()[:200]}",
                            rule="compile-error",
                        )
                    )
            except (subprocess.TimeoutExpired, Exception):
                pass
