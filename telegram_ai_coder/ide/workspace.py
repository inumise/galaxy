"""
Workspace manager — handles project files, directory trees,
file CRUD, and project state tracking.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..utils.logger import get_logger

logger = get_logger("workspace")


@dataclass
class FileInfo:
    path: str
    size: int
    lines: int
    extension: str


@dataclass
class ProjectState:
    name: str
    root: Path
    status: str = "created"  # created, planning, generating, reviewing, complete, error
    files_generated: int = 0
    total_files: int = 0
    current_round: int = 0
    errors: list[str] = field(default_factory=list)


class WorkspaceManager:
    """Manages the workspace directory where projects are generated."""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._projects: dict[str, ProjectState] = {}

    def create_project(self, name: str) -> ProjectState:
        project_dir = self.root / name
        project_dir.mkdir(parents=True, exist_ok=True)
        state = ProjectState(name=name, root=project_dir)
        self._projects[name] = state
        logger.info("Created project workspace: %s", project_dir)
        return state

    def get_project(self, name: str) -> Optional[ProjectState]:
        return self._projects.get(name)

    def list_projects(self) -> list[str]:
        return list(self._projects.keys())

    def write_file(self, project_name: str, rel_path: str, content: str) -> Path:
        project_dir = self.root / project_name
        full_path = project_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(content, encoding="utf-8")
        return full_path

    def read_file(self, project_name: str, rel_path: str) -> Optional[str]:
        full_path = self.root / project_name / rel_path
        if full_path.exists():
            return full_path.read_text(encoding="utf-8")
        return None

    def delete_file(self, project_name: str, rel_path: str) -> bool:
        full_path = self.root / project_name / rel_path
        if full_path.exists():
            full_path.unlink()
            return True
        return False

    def list_files(self, project_name: str) -> list[FileInfo]:
        project_dir = self.root / project_name
        if not project_dir.exists():
            return []
        result = []
        for root_dir, _, filenames in os.walk(project_dir):
            for fname in filenames:
                full = Path(root_dir) / fname
                rel = str(full.relative_to(project_dir))
                try:
                    content = full.read_text(encoding="utf-8")
                    result.append(
                        FileInfo(
                            path=rel,
                            size=full.stat().st_size,
                            lines=content.count("\n") + 1,
                            extension=full.suffix,
                        )
                    )
                except (UnicodeDecodeError, PermissionError):
                    result.append(
                        FileInfo(
                            path=rel,
                            size=full.stat().st_size,
                            lines=0,
                            extension=full.suffix,
                        )
                    )
        return result

    def get_tree(self, project_name: str, max_depth: int = 5) -> str:
        """Generate a tree-like string representation of the project."""
        project_dir = self.root / project_name
        if not project_dir.exists():
            return f"Project '{project_name}' not found."
        return self._tree(project_dir, "", max_depth)

    def _tree(self, directory: Path, prefix: str, max_depth: int) -> str:
        if max_depth <= 0:
            return f"{prefix}...\n"
        entries = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name))
        lines = []
        for i, entry in enumerate(entries):
            is_last = i == len(entries) - 1
            connector = "└── " if is_last else "├── "
            if entry.is_dir() and entry.name not in (
                "__pycache__", ".git", "node_modules", ".venv", "venv"
            ):
                lines.append(f"{prefix}{connector}{entry.name}/")
                ext = "    " if is_last else "│   "
                lines.append(self._tree(entry, prefix + ext, max_depth - 1))
            elif entry.is_file():
                size = entry.stat().st_size
                lines.append(f"{prefix}{connector}{entry.name} ({size}B)")
        return "".join(line if line.endswith("\n") else line + "\n" for line in lines)

    def archive_project(self, project_name: str) -> Optional[Path]:
        """Create a zip archive of the project."""
        project_dir = self.root / project_name
        if not project_dir.exists():
            return None
        archive_path = self.root / f"{project_name}.zip"
        shutil.make_archive(str(archive_path.with_suffix("")), "zip", project_dir)
        return archive_path

    def cleanup_project(self, project_name: str) -> None:
        project_dir = self.root / project_name
        if project_dir.exists():
            shutil.rmtree(project_dir)
        self._projects.pop(project_name, None)
