"""
Agentic AI Tools - File editing, terminal, IDE-like operations
All operations are scoped to workspace for safety
"""
import asyncio
import os
from pathlib import Path
from typing import Optional

WORKSPACE = Path(os.getenv("WORKSPACE_PATH", "/workspace"))


def _safe_path(path: str) -> Path:
    """Ensure path stays within workspace"""
    resolved = (WORKSPACE / path).resolve()
    if not str(resolved).startswith(str(WORKSPACE.resolve())):
        raise PermissionError("Path outside workspace")
    return resolved


async def read_file(path: str) -> str:
    """Read file content"""
    try:
        p = _safe_path(path)
        with open(p, "r") as f:
            return f.read()
    except Exception as e:
        return f"Error: {e}"


async def write_file(path: str, content: str) -> str:
    """Write content to file"""
    try:
        p = _safe_path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w") as f:
            f.write(content)
        return f"Wrote {path}"
    except Exception as e:
        return f"Error: {e}"


async def run_terminal(command: str, cwd: Optional[str] = None) -> str:
    """Execute terminal command in workspace"""
    try:
        work_dir = _safe_path(cwd or ".") if cwd else WORKSPACE
        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=work_dir
        )
        stdout, stderr = await proc.communicate()
        out = stdout.decode() if stdout else ""
        err = stderr.decode() if stderr else ""
        return f"stdout:\n{out}\nstderr:\n{err}" if err else out or "(no output)"
    except Exception as e:
        return f"Error: {e}"


async def list_dir(path: str = ".") -> str:
    """List directory contents"""
    try:
        p = _safe_path(path)
        items = os.listdir(p)
        return "\n".join(sorted(items))
    except Exception as e:
        return f"Error: {e}"


async def search_files(pattern: str, path: str = ".") -> str:
    """Search for files matching pattern"""
    try:
        import fnmatch
        results = []
        p = _safe_path(path)
        for root, _, files in os.walk(p):
            for f in files:
                if fnmatch.fnmatch(f, pattern):
                    rel = os.path.relpath(os.path.join(root, f), WORKSPACE)
                    results.append(rel)
        return "\n".join(results[:100]) or "No matches"
    except Exception as e:
        return f"Error: {e}"


TOOL_DESCRIPTIONS = """
Available tools (call as JSON):
- read_file: {"tool":"read_file","path":"relative/path/to/file"}
- write_file: {"tool":"write_file","path":"path","content":"file content"}
- run_terminal: {"tool":"run_terminal","command":"ls -la","cwd":"optional/subdir"}
- list_dir: {"tool":"list_dir","path":"."}
- search_files: {"tool":"search_files","pattern":"*.py","path":"."}
"""
