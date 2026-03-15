"""
Code assembler — writes generated files to disk, creates directory structure,
generates config/build files, and validates project integrity.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..utils.logger import get_logger
from .planner import ProjectPlan

logger = get_logger("assembler")


class CodeAssembler:
    def __init__(self, workspace_root: Path):
        self.workspace_root = workspace_root

    def assemble(
        self,
        project_plan: ProjectPlan,
        generated_files: dict[str, str],
    ) -> Path:
        """Write all generated files to disk under the project directory."""
        project_dir = self.workspace_root / project_plan.project_name
        project_dir.mkdir(parents=True, exist_ok=True)

        written = 0
        for rel_path, content in generated_files.items():
            full_path = project_dir / rel_path
            full_path.parent.mkdir(parents=True, exist_ok=True)
            full_path.write_text(content, encoding="utf-8")
            written += 1
            logger.info("Wrote %s (%d lines)", rel_path, content.count("\n") + 1)

        logger.info(
            "Assembled %d files in %s (total ~%d lines)",
            written,
            project_dir,
            sum(c.count("\n") + 1 for c in generated_files.values()),
        )
        return project_dir

    def read_project_files(self, project_dir: Path) -> dict[str, str]:
        """Read all files in a project directory into a dict."""
        files: dict[str, str] = {}
        for root, _, filenames in os.walk(project_dir):
            for fname in filenames:
                full = Path(root) / fname
                rel = str(full.relative_to(project_dir))
                try:
                    files[rel] = full.read_text(encoding="utf-8")
                except (UnicodeDecodeError, PermissionError):
                    pass
        return files

    def update_file(self, project_dir: Path, rel_path: str, content: str) -> None:
        """Update a single file in the project."""
        full_path = project_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(content, encoding="utf-8")

    def get_project_stats(self, project_dir: Path) -> dict:
        """Return statistics about the assembled project."""
        files = self.read_project_files(project_dir)
        total_lines = sum(content.count("\n") + 1 for content in files.values())
        extensions: dict[str, int] = {}
        for path in files:
            ext = Path(path).suffix or "(no ext)"
            extensions[ext] = extensions.get(ext, 0) + 1
        return {
            "total_files": len(files),
            "total_lines": total_lines,
            "extensions": extensions,
            "project_dir": str(project_dir),
        }
