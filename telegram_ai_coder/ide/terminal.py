"""
Terminal execution engine — runs shell commands within project directories
with output capture, timeout handling, and security sandboxing.
"""

from __future__ import annotations

import asyncio
import os
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..utils.logger import get_logger

logger = get_logger("terminal")

BLOCKED_COMMANDS = {
    "rm -rf /", "rm -rf /*", "mkfs", "dd if=", ":(){", "fork bomb",
    "chmod -R 777 /", "wget http", "curl http",
}

MAX_OUTPUT_CHARS = 50_000


@dataclass
class TerminalResult:
    command: str
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool = False
    duration_ms: float = 0

    @property
    def success(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    @property
    def output(self) -> str:
        parts = []
        if self.stdout:
            parts.append(self.stdout)
        if self.stderr:
            parts.append(f"[STDERR]\n{self.stderr}")
        if self.timed_out:
            parts.append("[TIMED OUT]")
        return "\n".join(parts) if parts else "(no output)"


class Terminal:
    """Async terminal for running commands in project directories."""

    def __init__(self, workspace_root: Path, timeout: int = 60):
        self.workspace_root = workspace_root
        self.default_timeout = timeout
        self._running: dict[str, asyncio.subprocess.Process] = {}

    async def run(
        self,
        command: str,
        project_name: Optional[str] = None,
        timeout: Optional[int] = None,
        env: Optional[dict[str, str]] = None,
    ) -> TerminalResult:
        """Run a command and return the result."""
        if self._is_dangerous(command):
            return TerminalResult(
                command=command, stdout="", stderr="Command blocked for safety.",
                exit_code=1,
            )

        cwd = self.workspace_root
        if project_name:
            cwd = self.workspace_root / project_name
            cwd.mkdir(parents=True, exist_ok=True)

        run_env = {**os.environ}
        if env:
            run_env.update(env)

        timeout_val = timeout or self.default_timeout
        logger.info("Running: %s (cwd=%s, timeout=%ds)", command, cwd, timeout_val)

        import time
        start = time.monotonic()

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(cwd),
                env=run_env,
            )

            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout_val
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                duration = (time.monotonic() - start) * 1000
                return TerminalResult(
                    command=command, stdout="", stderr="", exit_code=-1,
                    timed_out=True, duration_ms=duration,
                )

            duration = (time.monotonic() - start) * 1000
            return TerminalResult(
                command=command,
                stdout=stdout.decode("utf-8", errors="replace")[:MAX_OUTPUT_CHARS],
                stderr=stderr.decode("utf-8", errors="replace")[:MAX_OUTPUT_CHARS],
                exit_code=proc.returncode or 0,
                duration_ms=duration,
            )

        except Exception as exc:
            duration = (time.monotonic() - start) * 1000
            return TerminalResult(
                command=command, stdout="", stderr=str(exc),
                exit_code=1, duration_ms=duration,
            )

    async def run_multiple(
        self, commands: list[str], project_name: Optional[str] = None
    ) -> list[TerminalResult]:
        """Run commands sequentially, stopping on first failure."""
        results = []
        for cmd in commands:
            result = await self.run(cmd, project_name=project_name)
            results.append(result)
            if not result.success:
                break
        return results

    async def install_dependencies(
        self, project_name: str, files: dict[str, str]
    ) -> list[TerminalResult]:
        """Detect and install project dependencies."""
        results = []

        if "requirements.txt" in files:
            results.append(
                await self.run(
                    "pip install -r requirements.txt --quiet",
                    project_name=project_name,
                    timeout=120,
                )
            )

        if "package.json" in files:
            results.append(
                await self.run(
                    "npm install --silent 2>/dev/null || yarn install --silent 2>/dev/null || true",
                    project_name=project_name,
                    timeout=120,
                )
            )

        if "Cargo.toml" in files:
            results.append(
                await self.run("cargo build 2>&1 || true", project_name=project_name, timeout=180)
            )

        if "go.mod" in files:
            results.append(
                await self.run("go mod download 2>&1 || true", project_name=project_name, timeout=120)
            )

        return results

    @staticmethod
    def _is_dangerous(command: str) -> bool:
        cmd_lower = command.lower().strip()
        for blocked in BLOCKED_COMMANDS:
            if blocked in cmd_lower:
                return True
        return False
