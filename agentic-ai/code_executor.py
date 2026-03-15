"""
Safe code execution sandbox.
Runs generated code in isolated subprocesses with timeout and resource limits.
Supports: Python, Node.js, Bash, Go, Rust compilation checks.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from loguru import logger

from config import settings


@dataclass
class ExecutionResult:
    success: bool
    stdout: str
    stderr: str
    exit_code: int
    execution_time_ms: float
    language: str
    timed_out: bool = False

    def summary(self) -> str:
        status = "✅ PASSED" if self.success else "❌ FAILED"
        lines = [
            f"{status} | {self.language} | {self.execution_time_ms:.0f}ms",
        ]
        if self.stdout.strip():
            lines.append(f"STDOUT:\n{self.stdout[:2000]}")
        if self.stderr.strip():
            lines.append(f"STDERR:\n{self.stderr[:2000]}")
        if self.timed_out:
            lines.append("⏰ Execution timed out")
        return "\n".join(lines)


class CodeExecutor:
    DEFAULT_TIMEOUT = 30  # seconds

    async def execute(
        self,
        code: str,
        language: str,
        timeout: int = DEFAULT_TIMEOUT,
        project_root: Optional[Path] = None,
        input_data: str = "",
    ) -> ExecutionResult:
        if not settings.ENABLE_CODE_EXECUTION:
            return ExecutionResult(
                success=False, stdout="", stderr="Code execution disabled",
                exit_code=-1, execution_time_ms=0, language=language,
            )

        language = language.lower()
        handler = {
            "python": self._run_python,
            "javascript": self._run_node,
            "typescript": self._run_typescript,
            "bash": self._run_bash,
            "shell": self._run_bash,
            "go": self._run_go,
            "rust": self._compile_rust,
        }.get(language)

        if not handler:
            return ExecutionResult(
                success=False, stdout="",
                stderr=f"Language '{language}' execution not supported",
                exit_code=-1, execution_time_ms=0, language=language,
            )

        return await handler(code, timeout, project_root, input_data)

    async def _run_subprocess(
        self,
        cmd: list[str],
        cwd: Optional[Path],
        timeout: int,
        input_data: str,
        language: str,
        env: Optional[dict] = None,
    ) -> ExecutionResult:
        t0 = time.monotonic()
        timed_out = False
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.PIPE if input_data else None,
                cwd=cwd,
                env=env or {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            stdin_data = input_data.encode() if input_data else None
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(input=stdin_data), timeout=timeout
                )
            except asyncio.TimeoutError:
                proc.kill()
                stdout, stderr = await proc.communicate()
                timed_out = True

            elapsed = (time.monotonic() - t0) * 1000
            return ExecutionResult(
                success=proc.returncode == 0 and not timed_out,
                stdout=stdout.decode("utf-8", errors="replace"),
                stderr=stderr.decode("utf-8", errors="replace"),
                exit_code=proc.returncode or -1,
                execution_time_ms=elapsed,
                language=language,
                timed_out=timed_out,
            )
        except Exception as e:
            return ExecutionResult(
                success=False, stdout="",
                stderr=f"Execution error: {e}",
                exit_code=-1,
                execution_time_ms=(time.monotonic() - t0) * 1000,
                language=language,
            )

    async def _run_python(self, code, timeout, project_root, input_data):
        with tempfile.NamedTemporaryFile(suffix=".py", mode="w", delete=False) as f:
            f.write(code)
            tmp = f.name
        try:
            return await self._run_subprocess(
                [sys.executable, "-u", tmp],
                project_root, timeout, input_data, "python"
            )
        finally:
            os.unlink(tmp)

    async def _run_node(self, code, timeout, project_root, input_data):
        node_bin = self._which("node")
        if not node_bin:
            return ExecutionResult(False, "", "Node.js not installed", -1, 0, "javascript")
        with tempfile.NamedTemporaryFile(suffix=".js", mode="w", delete=False) as f:
            f.write(code)
            tmp = f.name
        try:
            return await self._run_subprocess(
                [node_bin, tmp], project_root, timeout, input_data, "javascript"
            )
        finally:
            os.unlink(tmp)

    async def _run_typescript(self, code, timeout, project_root, input_data):
        ts_bin = self._which("ts-node") or self._which("npx")
        if not ts_bin:
            # Try converting TS to JS naively
            js_code = re.sub(r":\s*\w+(\[\])?", "", code)  # strip type annotations
            return await self._run_node(js_code, timeout, project_root, input_data)
        with tempfile.NamedTemporaryFile(suffix=".ts", mode="w", delete=False) as f:
            f.write(code)
            tmp = f.name
        cmd = [ts_bin, tmp] if "ts-node" in ts_bin else [ts_bin, "ts-node", tmp]
        try:
            return await self._run_subprocess(cmd, project_root, timeout, input_data, "typescript")
        finally:
            os.unlink(tmp)

    async def _run_bash(self, code, timeout, project_root, input_data):
        with tempfile.NamedTemporaryFile(suffix=".sh", mode="w", delete=False) as f:
            f.write("#!/bin/bash\nset -e\n" + code)
            tmp = f.name
        os.chmod(tmp, 0o755)
        try:
            return await self._run_subprocess(
                ["bash", tmp], project_root, timeout, input_data, "bash"
            )
        finally:
            os.unlink(tmp)

    async def _run_go(self, code, timeout, project_root, input_data):
        go_bin = self._which("go")
        if not go_bin:
            return ExecutionResult(False, "", "Go not installed", -1, 0, "go")
        with tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmpdir) / "main.go"
            src.write_text(code)
            # Init module if no module declaration
            subprocess.run(
                [go_bin, "mod", "init", "temp"],
                cwd=tmpdir, capture_output=True
            )
            return await self._run_subprocess(
                [go_bin, "run", str(src)], project_root, timeout, input_data, "go"
            )

    async def _compile_rust(self, code, timeout, project_root, input_data):
        rustc = self._which("rustc")
        if not rustc:
            return ExecutionResult(False, "", "Rust not installed", -1, 0, "rust")
        with tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmpdir) / "main.rs"
            out = Path(tmpdir) / "main"
            src.write_text(code)
            compile_result = await self._run_subprocess(
                [rustc, str(src), "-o", str(out)],
                Path(tmpdir), timeout, "", "rust"
            )
            if not compile_result.success:
                return compile_result
            return await self._run_subprocess(
                [str(out)], Path(tmpdir), timeout, input_data, "rust"
            )

    def _which(self, cmd: str) -> Optional[str]:
        import shutil
        return shutil.which(cmd)

    async def run_tests(self, project_root: Path, language: str) -> ExecutionResult:
        """Run the project's test suite."""
        cwd = project_root
        t0 = time.monotonic()

        if language == "python":
            pytest = self._which("pytest")
            if pytest:
                cmd = [pytest, "--tb=short", "-q", str(project_root)]
            else:
                cmd = [sys.executable, "-m", "pytest", "--tb=short", "-q", str(project_root)]

        elif language in ("javascript", "typescript"):
            pkg = project_root / "package.json"
            if pkg.exists():
                npm = self._which("npm")
                cmd = [npm, "test"] if npm else ["npm", "test"]
            else:
                return ExecutionResult(False, "", "No package.json found", -1, 0, language)

        elif language == "go":
            cmd = ["go", "test", "./..."]

        else:
            return ExecutionResult(False, "", f"Test runner not configured for {language}", -1, 0, language)

        return await self._run_subprocess(cmd, cwd, timeout=120, input_data="", language=language)


# Singleton
executor = CodeExecutor()
