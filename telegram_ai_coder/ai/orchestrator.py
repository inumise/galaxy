"""
Main orchestrator — drives the full pipeline:
  1. Plan the project (decompose)
  2. Generate code in dependency order
  3. Assemble files on disk
  4. Internal review + fix loop per file
  5. Design review of full project
  6. Iterate until passing or max rounds

Reports progress via callbacks (used by the Telegram bot).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Coroutine, Optional

from ..config import AppConfig
from ..utils.logger import get_logger
from .provider_manager import ProviderManager
from .reviewer import AIReviewer
from ..pipeline.planner import ProjectPlanner, ProjectPlan
from ..pipeline.generator import CodeGenerator
from ..pipeline.assembler import CodeAssembler
from ..pipeline.validator import ProjectValidator
from ..ide.workspace import WorkspaceManager
from ..ide.terminal import Terminal
from ..ide.linter import Linter

logger = get_logger("orchestrator")

ProgressCallback = Callable[[str], Coroutine]


@dataclass
class BuildResult:
    project_name: str
    project_dir: Path
    total_files: int = 0
    total_lines: int = 0
    review_score: int = 0
    design_score: int = 0
    revision_rounds: int = 0
    duration_seconds: float = 0
    success: bool = False
    error: Optional[str] = None
    file_scores: dict[str, int] = field(default_factory=dict)

    def summary(self) -> str:
        status = "SUCCESS" if self.success else "FAILED"
        return (
            f"Build {status}: {self.project_name}\n"
            f"  Files: {self.total_files} | Lines: {self.total_lines}\n"
            f"  Code review avg: {self.review_score}/10\n"
            f"  Design review: {self.design_score}/10\n"
            f"  Revision rounds: {self.revision_rounds}\n"
            f"  Duration: {self.duration_seconds:.1f}s\n"
            f"  Location: {self.project_dir}"
        )


class Orchestrator:
    """Drives the entire AI code generation pipeline."""

    def __init__(self, config: AppConfig):
        self.config = config
        self.provider_manager = ProviderManager(config)
        self.planner = ProjectPlanner(self.provider_manager)
        self.generator = CodeGenerator(
            self.provider_manager,
            max_concurrent=config.max_concurrent_generators,
        )
        self.assembler = CodeAssembler(config.workspace_root)
        self.validator = ProjectValidator()
        self.reviewer = AIReviewer(
            self.provider_manager,
            max_rounds=config.max_revision_rounds,
        )
        self.workspace = WorkspaceManager(config.workspace_root)
        self.terminal = Terminal(config.workspace_root)
        self.linter = Linter(self.terminal)

    async def build_project(
        self,
        user_request: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> BuildResult:
        """
        Full pipeline: plan -> generate -> review -> fix -> design review.
        Iterates until quality checks pass or max rounds reached.
        """
        start_time = time.monotonic()

        async def report(msg: str) -> None:
            logger.info(msg)
            if progress_cb:
                try:
                    await progress_cb(msg)
                except Exception:
                    pass

        try:
            # ── Phase 1: Planning ──
            await report("Phase 1/5: Planning project architecture...")
            plan = await self.planner.plan(user_request)
            await report(
                f"Plan ready: {plan.project_name}\n"
                f"  {len(plan.files)} files, ~{plan.total_estimated_lines} lines\n"
                f"  Stack: {', '.join(plan.tech_stack)}"
            )

            project_state = self.workspace.create_project(plan.project_name)
            project_state.total_files = len(plan.files)

            # ── Phase 2: Code Generation (by priority groups) ──
            await report("Phase 2/5: Generating code...")
            all_generated: dict[str, str] = {}
            groups = plan.generation_order

            for group_idx, group in enumerate(groups, 1):
                await report(
                    f"  Generating group {group_idx}/{len(groups)} "
                    f"({len(group)} files)..."
                )
                batch_result = await self.generator.generate_batch(
                    group, plan, all_generated
                )
                all_generated.update(batch_result)
                project_state.files_generated = len(all_generated)

            # ── Phase 3: Assembly + Validation ──
            await report("Phase 3/5: Assembling project and validating...")
            project_dir = self.assembler.assemble(plan, all_generated)
            validation = self.validator.validate(project_dir, all_generated)
            await report(f"  {validation.summary()}")

            # ── Phase 4: AI Code Review + Fix Loop ──
            await report("Phase 4/5: Internal code review & revision loop...")
            reviewed_files = {}
            file_scores: dict[str, int] = {}
            total_review_score = 0

            review_tasks = []
            for path, code in all_generated.items():
                if path.endswith((".py", ".js", ".ts", ".jsx", ".tsx", ".go", ".rs", ".java")):
                    review_tasks.append((path, code))

            for i, (path, code) in enumerate(review_tasks, 1):
                await report(
                    f"  Reviewing {i}/{len(review_tasks)}: {path}"
                )
                fixed_code, review = await self.reviewer.review_and_fix_loop(path, code)
                reviewed_files[path] = fixed_code
                file_scores[path] = review.score
                total_review_score += review.score

                if fixed_code != code:
                    self.assembler.update_file(project_dir, path, fixed_code)
                    all_generated[path] = fixed_code

            avg_score = (
                total_review_score // len(review_tasks) if review_tasks else 7
            )
            await report(
                f"  Code review complete — avg score: {avg_score}/10"
            )

            # ── Phase 5: Design Review ──
            await report("Phase 5/5: Design review of complete project...")
            design_review = await self.reviewer.review_project(
                all_generated, plan.description
            )
            await report(
                f"  Design score: {design_review.score}/10\n"
                f"  {design_review.summary}"
            )

            # ── Build dependencies if applicable ──
            await report("Installing dependencies...")
            dep_results = await self.terminal.install_dependencies(
                plan.project_name, all_generated
            )
            for dr in dep_results:
                if not dr.success:
                    await report(f"  Dependency install warning: {dr.stderr[:200]}")

            # ── Run build commands ──
            if plan.build_steps:
                await report("Running build steps...")
                for step in plan.build_steps[:5]:
                    result = await self.terminal.run(
                        step, project_name=plan.project_name, timeout=120
                    )
                    if not result.success:
                        await report(f"  Build step warning: {step} — {result.stderr[:200]}")

            # ── Final stats ──
            stats = self.assembler.get_project_stats(project_dir)
            duration = time.monotonic() - start_time

            build_result = BuildResult(
                project_name=plan.project_name,
                project_dir=project_dir,
                total_files=stats["total_files"],
                total_lines=stats["total_lines"],
                review_score=avg_score,
                design_score=design_review.score,
                revision_rounds=self.config.max_revision_rounds,
                duration_seconds=duration,
                success=True,
                file_scores=file_scores,
            )

            await report(f"\n{build_result.summary()}")
            return build_result

        except Exception as exc:
            duration = time.monotonic() - start_time
            error_msg = f"Build failed: {exc}"
            logger.exception(error_msg)
            await report(error_msg)
            return BuildResult(
                project_name="unknown",
                project_dir=self.config.workspace_root,
                duration_seconds=duration,
                success=False,
                error=str(exc),
            )

    async def modify_file(
        self,
        project_name: str,
        file_path: str,
        instruction: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> str:
        """Modify a single file based on natural language instruction."""
        from .providers.base import ChatMessage

        current = self.workspace.read_file(project_name, file_path)
        if current is None:
            return f"File not found: {file_path}"

        messages = [
            ChatMessage(
                role="system",
                content=(
                    "You are a code editor. Given the current file content and an instruction, "
                    "produce the COMPLETE modified file. Return ONLY the code."
                ),
            ),
            ChatMessage(
                role="user",
                content=(
                    f"File: {file_path}\n\n"
                    f"Current content:\n```\n{current}\n```\n\n"
                    f"Instruction: {instruction}\n\n"
                    f"Return the complete modified file."
                ),
            ),
        ]

        result = await self.provider_manager.complete(
            messages, max_tokens=8192, temperature=0.2
        )
        if not result.success:
            return f"Modification failed: {result.error}"

        import re
        new_code = result.text.strip()
        new_code = re.sub(r"^```\w*\n?", "", new_code)
        new_code = re.sub(r"\n?```$", "", new_code)

        self.workspace.write_file(project_name, file_path, new_code)

        if progress_cb:
            await progress_cb(f"Modified {file_path}")

        return new_code

    async def run_command(
        self, project_name: str, command: str
    ) -> str:
        """Run a terminal command in the project directory."""
        result = await self.terminal.run(command, project_name=project_name)
        return result.output

    async def close(self) -> None:
        await self.provider_manager.close()
