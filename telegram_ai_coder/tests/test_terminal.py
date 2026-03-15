"""Tests for terminal execution."""

import pytest
import asyncio
from pathlib import Path

from telegram_ai_coder.ide.terminal import Terminal


@pytest.fixture
def terminal(tmp_path):
    return Terminal(tmp_path)


@pytest.mark.asyncio
async def test_run_echo(terminal):
    result = await terminal.run("echo hello")
    assert result.success
    assert "hello" in result.stdout


@pytest.mark.asyncio
async def test_run_in_project_dir(terminal):
    project_dir = terminal.workspace_root / "myproject"
    project_dir.mkdir()
    result = await terminal.run("pwd", project_name="myproject")
    assert result.success
    assert "myproject" in result.stdout


@pytest.mark.asyncio
async def test_run_failing_command(terminal):
    result = await terminal.run("false")
    assert not result.success
    assert result.exit_code != 0


@pytest.mark.asyncio
async def test_run_timeout(terminal):
    result = await terminal.run("sleep 10", timeout=1)
    assert result.timed_out
    assert not result.success


@pytest.mark.asyncio
async def test_dangerous_command_blocked(terminal):
    result = await terminal.run("rm -rf /")
    assert not result.success
    assert "blocked" in result.stderr.lower()


@pytest.mark.asyncio
async def test_run_multiple_sequential(terminal):
    results = await terminal.run_multiple(["echo a", "echo b"])
    assert len(results) == 2
    assert all(r.success for r in results)
