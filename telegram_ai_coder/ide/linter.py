"""
Multi-language linting support. Runs available linters and
aggregates results for the review pipeline.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..utils.logger import get_logger
from .terminal import Terminal, TerminalResult

logger = get_logger("linter")


@dataclass
class LintIssue:
    file: str
    line: Optional[int]
    column: Optional[int]
    severity: str
    message: str
    rule: str = ""


@dataclass
class LintReport:
    tool: str
    issues: list[LintIssue] = field(default_factory=list)
    raw_output: str = ""

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")


class Linter:
    """Run available linters on project code."""

    def __init__(self, terminal: Terminal):
        self.terminal = terminal

    async def lint_project(self, project_name: str, files: dict[str, str]) -> list[LintReport]:
        """Run all applicable linters on the project."""
        reports: list[LintReport] = []

        py_files = [f for f in files if f.endswith(".py")]
        js_files = [f for f in files if f.endswith((".js", ".ts", ".jsx", ".tsx"))]

        tasks = []
        if py_files:
            tasks.append(self._lint_python(project_name))
        if js_files:
            tasks.append(self._lint_js(project_name))

        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, LintReport):
                    reports.append(result)
                elif isinstance(result, Exception):
                    logger.warning("Linter error: %s", result)

        return reports

    async def _lint_python(self, project_name: str) -> LintReport:
        """Run Python linting (ruff or flake8 or pyflakes)."""
        for tool_cmd, parser in [
            ("ruff check . --output-format json 2>/dev/null", self._parse_ruff),
            ("python -m flake8 . --format=json 2>/dev/null", self._parse_flake8),
            ("python -m pyflakes . 2>&1", self._parse_pyflakes),
        ]:
            tool_name = tool_cmd.split()[0] if " " not in tool_cmd else tool_cmd.split()[0]
            result = await self.terminal.run(tool_cmd, project_name=project_name, timeout=60)
            if result.exit_code <= 1:
                return parser(result.stdout or result.stderr)

        return LintReport(tool="python-lint", raw_output="No Python linter available")

    async def _lint_js(self, project_name: str) -> LintReport:
        """Run JS/TS linting."""
        result = await self.terminal.run(
            "npx eslint . --format json 2>/dev/null || true",
            project_name=project_name,
            timeout=60,
        )
        if result.stdout:
            return self._parse_eslint(result.stdout)
        return LintReport(tool="eslint", raw_output="ESLint not available or no issues")

    def _parse_ruff(self, output: str) -> LintReport:
        report = LintReport(tool="ruff", raw_output=output)
        try:
            data = json.loads(output)
            for item in data:
                report.issues.append(
                    LintIssue(
                        file=item.get("filename", ""),
                        line=item.get("location", {}).get("row"),
                        column=item.get("location", {}).get("column"),
                        severity="error" if item.get("code", "").startswith("E") else "warning",
                        message=item.get("message", ""),
                        rule=item.get("code", ""),
                    )
                )
        except (json.JSONDecodeError, KeyError):
            pass
        return report

    def _parse_flake8(self, output: str) -> LintReport:
        report = LintReport(tool="flake8", raw_output=output)
        try:
            data = json.loads(output)
            for filepath, issues in data.items():
                for item in issues:
                    report.issues.append(
                        LintIssue(
                            file=filepath,
                            line=item.get("line_number"),
                            column=item.get("column_number"),
                            severity="error" if item.get("code", "").startswith("E") else "warning",
                            message=item.get("text", ""),
                            rule=item.get("code", ""),
                        )
                    )
        except (json.JSONDecodeError, KeyError):
            pass
        return report

    def _parse_pyflakes(self, output: str) -> LintReport:
        report = LintReport(tool="pyflakes", raw_output=output)
        for line in output.splitlines():
            parts = line.split(":", 2)
            if len(parts) >= 3:
                report.issues.append(
                    LintIssue(
                        file=parts[0].strip(),
                        line=int(parts[1].strip()) if parts[1].strip().isdigit() else None,
                        column=None,
                        severity="warning",
                        message=parts[2].strip(),
                    )
                )
        return report

    def _parse_eslint(self, output: str) -> LintReport:
        report = LintReport(tool="eslint", raw_output=output)
        try:
            data = json.loads(output)
            for file_result in data:
                for msg in file_result.get("messages", []):
                    report.issues.append(
                        LintIssue(
                            file=file_result.get("filePath", ""),
                            line=msg.get("line"),
                            column=msg.get("column"),
                            severity="error" if msg.get("severity", 0) == 2 else "warning",
                            message=msg.get("message", ""),
                            rule=msg.get("ruleId", ""),
                        )
                    )
        except (json.JSONDecodeError, KeyError):
            pass
        return report
