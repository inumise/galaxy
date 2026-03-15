"""
Project manager: handles large codebases (250k+ lines).
- Creates/opens/saves projects
- Smart file chunking for large codebases
- Git integration
- Dependency graph awareness
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import aiofiles
from loguru import logger

from config import settings


# ─────────────────────────────────────────────────────────────────────────────
# Data structures
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ProjectFile:
    path: str           # relative to project root
    content: str
    language: str = ""
    size_bytes: int = 0
    tokens_estimate: int = 0
    last_modified: float = field(default_factory=time.time)

    def __post_init__(self):
        self.size_bytes = len(self.content.encode())
        self.tokens_estimate = len(self.content) // 4  # rough estimate
        if not self.language:
            self.language = detect_language(self.path)


@dataclass
class ProjectState:
    name: str
    root: Path
    description: str = ""
    stack: list[str] = field(default_factory=list)
    files: dict[str, ProjectFile] = field(default_factory=dict)
    task_history: list[dict] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    total_lines: int = 0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "root": str(self.root),
            "description": self.description,
            "stack": self.stack,
            "task_history": self.task_history,
            "created_at": self.created_at,
            "total_lines": self.total_lines,
            "file_count": len(self.files),
        }


# ─────────────────────────────────────────────────────────────────────────────
# Language detection
# ─────────────────────────────────────────────────────────────────────────────

LANGUAGE_MAP = {
    ".py": "python", ".js": "javascript", ".ts": "typescript",
    ".tsx": "typescript", ".jsx": "javascript", ".go": "go",
    ".rs": "rust", ".java": "java", ".kt": "kotlin",
    ".cs": "csharp", ".cpp": "cpp", ".c": "c", ".h": "c",
    ".php": "php", ".rb": "ruby", ".swift": "swift",
    ".html": "html", ".css": "css", ".scss": "scss",
    ".json": "json", ".yaml": "yaml", ".yml": "yaml",
    ".toml": "toml", ".md": "markdown", ".sql": "sql",
    ".sh": "bash", ".dockerfile": "dockerfile",
    ".tf": "terraform", ".vue": "vue", ".svelte": "svelte",
}

SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "env",
    "dist", "build", ".next", ".nuxt", "target", "vendor",
    ".idea", ".vscode", "coverage", ".pytest_cache", ".mypy_cache",
}

SKIP_EXTENSIONS = {
    ".pyc", ".pyo", ".egg", ".whl", ".zip", ".tar", ".gz",
    ".jpg", ".jpeg", ".png", ".gif", ".ico", ".svg", ".webp",
    ".mp4", ".mp3", ".wav", ".pdf", ".bin", ".exe", ".dll",
    ".so", ".lock", ".sum",
}


def detect_language(path: str) -> str:
    suffix = Path(path).suffix.lower()
    name = Path(path).name.lower()
    if name == "dockerfile":
        return "dockerfile"
    if name == "makefile":
        return "makefile"
    return LANGUAGE_MAP.get(suffix, "text")


# ─────────────────────────────────────────────────────────────────────────────
# Project Manager
# ─────────────────────────────────────────────────────────────────────────────

class ProjectManager:
    def __init__(self):
        self.projects_dir = Path(settings.PROJECTS_DIR)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._active: dict[str, ProjectState] = {}

    # ── CRUD ──────────────────────────────────────────────────────────────────

    def create_project(self, name: str, description: str = "", stack: list[str] = None) -> ProjectState:
        safe_name = re.sub(r"[^\w\-]", "_", name)
        root = self.projects_dir / safe_name
        root.mkdir(parents=True, exist_ok=True)

        project = ProjectState(
            name=safe_name,
            root=root,
            description=description,
            stack=stack or [],
        )
        self._active[safe_name] = project
        self._save_meta(project)
        logger.info(f"Created project: {safe_name} at {root}")
        return project

    def get_or_create(self, name: str, **kwargs) -> ProjectState:
        safe_name = re.sub(r"[^\w\-]", "_", name)
        if safe_name in self._active:
            return self._active[safe_name]
        root = self.projects_dir / safe_name
        if root.exists():
            return self.load_project(safe_name)
        return self.create_project(safe_name, **kwargs)

    def load_project(self, name: str) -> ProjectState:
        root = self.projects_dir / name
        meta_path = root / ".agentic_meta.json"
        meta = {}
        if meta_path.exists():
            with open(meta_path) as f:
                meta = json.load(f)

        project = ProjectState(
            name=meta.get("name", name),
            root=root,
            description=meta.get("description", ""),
            stack=meta.get("stack", []),
            task_history=meta.get("task_history", []),
        )
        self._active[name] = project
        return project

    def list_projects(self) -> list[str]:
        return [d.name for d in self.projects_dir.iterdir() if d.is_dir()]

    # ── File I/O ──────────────────────────────────────────────────────────────

    async def write_file(self, project: ProjectState, rel_path: str, content: str) -> ProjectFile:
        abs_path = project.root / rel_path
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(abs_path, "w", encoding="utf-8") as f:
            await f.write(content)
        pf = ProjectFile(path=rel_path, content=content)
        project.files[rel_path] = pf
        project.total_lines = sum(
            c.count("\n") for c in [pf.content for pf in project.files.values()]
        )
        return pf

    async def read_file(self, project: ProjectState, rel_path: str) -> Optional[str]:
        abs_path = project.root / rel_path
        if not abs_path.exists():
            return None
        async with aiofiles.open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            return await f.read()

    def scan_project(self, project: ProjectState) -> dict[str, ProjectFile]:
        """Scan all source files in the project, respecting limits."""
        files = {}
        total_tokens = 0
        max_tokens = settings.MAX_FILE_TOKENS * settings.MAX_CONTEXT_FILES

        for abs_path in sorted(project.root.rglob("*")):
            if not abs_path.is_file():
                continue
            rel = abs_path.relative_to(project.root)
            parts = rel.parts

            # Skip hidden/build dirs
            if any(p in SKIP_DIRS or p.startswith(".") for p in parts):
                continue
            if abs_path.suffix.lower() in SKIP_EXTENSIONS:
                continue

            try:
                content = abs_path.read_text(encoding="utf-8", errors="replace")
                pf = ProjectFile(path=str(rel), content=content)

                if total_tokens + pf.tokens_estimate > max_tokens:
                    # Still add file entry but truncate content for context
                    pf = ProjectFile(
                        path=str(rel),
                        content=content[: settings.MAX_FILE_TOKENS * 4] + "\n... [truncated for context]",
                    )

                files[str(rel)] = pf
                total_tokens += pf.tokens_estimate
            except Exception:
                pass

        project.files = files
        return files

    def get_project_tree(self, project: ProjectState) -> str:
        """Returns ASCII tree of the project structure."""
        lines = [f"{project.name}/"]
        root = project.root

        def _tree(path: Path, prefix: str, depth: int = 0):
            if depth > 6:
                return
            try:
                entries = sorted(path.iterdir(), key=lambda e: (e.is_file(), e.name))
            except PermissionError:
                return
            for i, entry in enumerate(entries):
                if entry.name in SKIP_DIRS or entry.name.startswith("."):
                    continue
                connector = "└── " if i == len(entries) - 1 else "├── "
                lines.append(f"{prefix}{connector}{entry.name}")
                if entry.is_dir() and depth < 4:
                    extension = "    " if i == len(entries) - 1 else "│   "
                    _tree(entry, prefix + extension, depth + 1)

        _tree(root, "", 0)
        return "\n".join(lines)

    def get_context_for_task(
        self,
        project: ProjectState,
        task: str,
        max_tokens: int = 16000,
    ) -> str:
        """
        Builds smart context for AI: project structure + most relevant files.
        For large projects (250k lines) we use keyword matching to pick relevant files.
        """
        self.scan_project(project)
        tree = self.get_project_tree(project)
        context_parts = [
            f"# Project: {project.name}",
            f"# Description: {project.description}",
            f"# Tech stack: {', '.join(project.stack) or 'not specified'}",
            f"# Total files: {len(project.files)} | ~{project.total_lines:,} lines",
            "",
            "## Directory structure",
            "```",
            tree,
            "```",
            "",
        ]

        # Score files by relevance to task
        task_words = set(task.lower().split())
        scored = []
        for rel_path, pf in project.files.items():
            score = 0
            path_words = set(re.split(r"[/_\-.]", rel_path.lower()))
            score += len(task_words & path_words) * 3

            content_lower = pf.content.lower()
            for word in task_words:
                if len(word) > 3:
                    score += content_lower.count(word)

            if pf.language in ("python", "javascript", "typescript", "go", "rust"):
                score += 1
            scored.append((score, rel_path, pf))

        scored.sort(reverse=True)

        token_budget = max_tokens - sum(len(p) // 4 for p in context_parts)
        context_parts.append("## Relevant source files")

        for _, rel_path, pf in scored[:settings.MAX_CONTEXT_FILES]:
            if token_budget <= 0:
                break
            file_section = f"\n### {rel_path}\n```{pf.language}\n{pf.content}\n```\n"
            file_tokens = len(file_section) // 4
            if file_tokens > token_budget:
                # Truncate the file content
                allowed_chars = token_budget * 4
                file_section = (
                    f"\n### {rel_path}\n```{pf.language}\n"
                    f"{pf.content[:allowed_chars]}\n... [truncated]\n```\n"
                )
            context_parts.append(file_section)
            token_budget -= len(file_section) // 4

        return "\n".join(context_parts)

    # ── Git ───────────────────────────────────────────────────────────────────

    def git_init(self, project: ProjectState) -> bool:
        git_dir = project.root / ".git"
        if git_dir.exists():
            return True
        result = subprocess.run(
            ["git", "init"], cwd=project.root, capture_output=True, text=True
        )
        if result.returncode == 0:
            subprocess.run(
                ["git", "config", "user.email", "agentic@ai.local"],
                cwd=project.root, capture_output=True
            )
            subprocess.run(
                ["git", "config", "user.name", "Agentic AI"],
                cwd=project.root, capture_output=True
            )
            logger.info(f"Git initialized at {project.root}")
            return True
        return False

    def git_commit(self, project: ProjectState, message: str) -> bool:
        cmds = [
            ["git", "add", "-A"],
            ["git", "commit", "-m", message],
        ]
        for cmd in cmds:
            result = subprocess.run(
                cmd, cwd=project.root, capture_output=True, text=True
            )
            if result.returncode != 0 and "nothing to commit" not in result.stdout:
                logger.warning(f"Git command failed: {cmd} | {result.stderr}")
        return True

    def git_log(self, project: ProjectState, n: int = 10) -> str:
        result = subprocess.run(
            ["git", "log", "--oneline", f"-{n}"],
            cwd=project.root, capture_output=True, text=True
        )
        return result.stdout.strip()

    # ── Metadata ──────────────────────────────────────────────────────────────

    def _save_meta(self, project: ProjectState):
        meta_path = project.root / ".agentic_meta.json"
        with open(meta_path, "w") as f:
            json.dump(project.to_dict(), f, indent=2)

    def record_task(self, project: ProjectState, task: dict):
        project.task_history.append({**task, "timestamp": time.time()})
        self._save_meta(project)


# Singleton
project_manager = ProjectManager()
