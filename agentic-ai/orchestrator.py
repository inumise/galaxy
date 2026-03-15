"""
Core autonomous orchestrator.

Flow:
  1. Receive task (from Telegram or API)
  2. Parse task → determine project, language, approach
  3. Generate code using AI
  4. Execute / lint code
  5. Run internal functional + design review
  6. If review fails → generate fix prompt → repeat from step 3
  7. On pass → commit to git → report back

Handles projects of any size (250k+ lines) via smart context windows.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

from ai_providers import AIClient, Message, ai_client
from code_executor import ExecutionResult, executor
from config import settings
from project_manager import ProjectFile, ProjectState, project_manager
from reviewer import CodeReviewer, ReviewResult


# ─────────────────────────────────────────────────────────────────────────────
# Types
# ─────────────────────────────────────────────────────────────────────────────

class TaskStatus(str, Enum):
    PENDING = "pending"
    PLANNING = "planning"
    GENERATING = "generating"
    EXECUTING = "executing"
    REVIEWING = "reviewing"
    REVISING = "revising"
    DONE = "done"
    FAILED = "failed"


@dataclass
class TaskResult:
    task_id: str
    status: TaskStatus
    project_name: str
    summary: str
    files_created: list[str] = field(default_factory=list)
    files_modified: list[str] = field(default_factory=list)
    final_score: float = 0.0
    iterations: int = 0
    total_time_s: float = 0.0
    error: str = ""

    def to_telegram_message(self) -> str:
        icon = {"done": "✅", "failed": "❌"}.get(self.status.value, "⏳")
        lines = [
            f"{icon} *Task Complete* | Project: `{self.project_name}`",
            f"Score: {self.final_score:.0%} | Iterations: {self.iterations} | Time: {self.total_time_s:.1f}s",
        ]
        if self.files_created:
            lines.append(f"Created: {', '.join(f'`{f}`' for f in self.files_created[:8])}")
        if self.files_modified:
            lines.append(f"Modified: {', '.join(f'`{f}`' for f in self.files_modified[:8])}")
        if self.summary:
            lines.append(f"\n{self.summary}")
        if self.error:
            lines.append(f"\n⚠️ Error: {self.error}")
        return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Planner: parses free-text task → structured plan
# ─────────────────────────────────────────────────────────────────────────────

class TaskPlanner:
    def __init__(self, ai: AIClient):
        self.ai = ai

    async def plan(self, raw_task: str, project: Optional[ProjectState] = None) -> dict:
        context = ""
        if project:
            context = (
                f"Existing project '{project.name}': {project.description}\n"
                f"Stack: {', '.join(project.stack)}\n"
                f"Files: {len(project.files)}"
            )

        resp = await self.ai.chat(
            messages=[
                Message(role="system", content=(
                    "You are an expert software architect. "
                    "Analyze tasks and produce structured plans. "
                    "Respond ONLY with valid JSON."
                )),
                Message(role="user", content=f"""Analyze this task and produce a structured plan.

Task: {raw_task}

{f"Context: {context}" if context else ""}

Respond with JSON:
{{
  "project_name": "snake_case_name",
  "description": "what this project does",
  "stack": ["python", "fastapi", ...],
  "primary_language": "python",
  "task_type": "new_project|add_feature|fix_bug|refactor|add_tests|explain",
  "files_to_create": [
    {{"path": "main.py", "purpose": "entry point"}},
    ...
  ],
  "approach": "step by step description of implementation approach",
  "complexity": "simple|medium|complex|very_complex",
  "estimated_lines": 500
}}"""),
            ],
            max_tokens=2048,
            temperature=0.1,
        )
        return self._parse_json(resp.content)

    def _parse_json(self, text: str) -> dict:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception:
                pass
        return {"project_name": "project", "primary_language": "python", "task_type": "new_project"}


# ─────────────────────────────────────────────────────────────────────────────
# Code Generator
# ─────────────────────────────────────────────────────────────────────────────

class CodeGenerator:
    def __init__(self, ai: AIClient):
        self.ai = ai

    async def generate(
        self,
        task: str,
        plan: dict,
        context: str = "",
        revision_prompt: str = "",
    ) -> dict[str, str]:
        """Generate a dict of {file_path: content}."""
        files_spec = ""
        if plan.get("files_to_create"):
            files_spec = "\n".join(
                f"- {f['path']}: {f.get('purpose', '')}"
                for f in plan["files_to_create"]
            )

        is_revision = bool(revision_prompt)
        base_prompt = revision_prompt if is_revision else f"""Implement the following:

## Task
{task}

## Plan
{plan.get('approach', '')}

## Files to create/modify
{files_spec}

## Requirements
- Write complete, production-ready code
- Add proper error handling
- Follow best practices for {plan.get('primary_language', 'the language')}
- Include docstrings/comments for complex logic
- Make all code immediately runnable
- NO placeholder code, NO "TODO: implement this"
- Each file must be complete and functional"""

        full_prompt = (
            f"{base_prompt}\n\n## Current codebase context\n{context}"
            if context and not is_revision
            else base_prompt
        )

        resp = await self.ai.chat(
            messages=[
                Message(role="system", content=(
                    "You are an elite software engineer. "
                    "When generating code, always output complete file contents using this format:\n\n"
                    "=== FILE: path/to/file.py ===\n"
                    "<complete file content>\n"
                    "=== END FILE ===\n\n"
                    "NEVER truncate code. NEVER use placeholders. Always include complete implementations."
                )),
                Message(role="user", content=full_prompt),
            ],
            max_tokens=8192,
            temperature=0.15,
        )
        return self._parse_files(resp.content, plan)

    def _parse_files(self, response: str, plan: dict) -> dict[str, str]:
        files = {}

        # Primary format: === FILE: path ===  ... === END FILE ===
        pattern = r"===\s*FILE:\s*(.+?)\s*===\n(.*?)(?:===\s*END FILE\s*===|(?====\s*FILE:))"
        matches = re.findall(pattern, response, re.DOTALL)
        if matches:
            for path, content in matches:
                files[path.strip()] = content.strip()
            return files

        # Fallback: markdown code fences with filenames
        # ```python filename.py  or  # filename.py\n```python
        fence_pattern = r"```(?:\w+)?\s*\n(.*?)```"
        code_blocks = re.findall(fence_pattern, response, re.DOTALL)
        expected_files = plan.get("files_to_create", [])

        if code_blocks and expected_files:
            for i, (block, file_info) in enumerate(zip(code_blocks, expected_files)):
                files[file_info["path"]] = block.strip()
            return files

        # Last resort: single file from entire response
        lang = plan.get("primary_language", "python")
        ext = {"python": ".py", "javascript": ".js", "typescript": ".ts",
               "go": ".go", "rust": ".rs"}.get(lang, ".py")

        if expected_files:
            files[expected_files[0]["path"]] = response.strip()
        else:
            files[f"main{ext}"] = response.strip()

        return files


# ─────────────────────────────────────────────────────────────────────────────
# Main Orchestrator
# ─────────────────────────────────────────────────────────────────────────────

class Orchestrator:
    def __init__(self, ai: AIClient = None):
        self.ai = ai or ai_client
        self.planner = TaskPlanner(self.ai)
        self.generator = CodeGenerator(self.ai)
        self.reviewer = CodeReviewer(self.ai)
        self._running_tasks: dict[str, asyncio.Task] = {}

    async def run_task(
        self,
        task_id: str,
        raw_task: str,
        project_name: Optional[str] = None,
        progress_callback: Optional[Callable[[str], Any]] = None,
    ) -> TaskResult:
        """
        Main entry point. Runs the full agentic loop until code passes review.
        progress_callback(msg) is called at each stage to stream updates.
        """
        t_start = time.monotonic()

        async def progress(msg: str):
            logger.info(f"[{task_id}] {msg}")
            if progress_callback:
                try:
                    await progress_callback(msg)
                except Exception:
                    pass

        await progress("📋 Planning your task...")

        # ── Step 1: Plan ──────────────────────────────────────────────────────
        try:
            plan = await self.planner.plan(raw_task)
        except Exception as e:
            return TaskResult(
                task_id=task_id, status=TaskStatus.FAILED,
                project_name=project_name or "unknown",
                summary="", error=f"Planning failed: {e}",
                total_time_s=time.monotonic() - t_start,
            )

        proj_name = project_name or plan.get("project_name", "project")
        await progress(
            f"📂 Project: `{proj_name}` | "
            f"Stack: {', '.join(plan.get('stack', ['auto']))} | "
            f"~{plan.get('estimated_lines', '?')} lines"
        )

        # ── Step 2: Get or create project ─────────────────────────────────────
        project = project_manager.get_or_create(
            proj_name,
            description=plan.get("description", raw_task[:200]),
            stack=plan.get("stack", []),
        )
        project_manager.git_init(project)

        # ── Step 3: Build context (for existing projects) ─────────────────────
        context = ""
        if project.files or plan.get("task_type") not in ("new_project",):
            await progress("🔍 Analysing existing codebase...")
            context = project_manager.get_context_for_task(project, raw_task)

        # ── Step 4: Agentic loop ──────────────────────────────────────────────
        revision_prompt = ""
        last_review: Optional[ReviewResult] = None
        generated_files: dict[str, str] = {}

        for iteration in range(1, settings.MAX_ITERATIONS + 1):
            await progress(
                f"{'🔨' if iteration == 1 else '🔄'} "
                f"{'Generating' if iteration == 1 else 'Revising'} code "
                f"(iteration {iteration}/{settings.MAX_ITERATIONS})..."
            )

            # Generate
            try:
                generated_files = await self.generator.generate(
                    raw_task, plan, context, revision_prompt
                )
            except Exception as e:
                await progress(f"⚠️ Generation error: {e}")
                continue

            if not generated_files:
                await progress("⚠️ No files generated, retrying...")
                continue

            await progress(
                f"📝 Generated {len(generated_files)} file(s): "
                f"{', '.join(list(generated_files.keys())[:5])}"
            )

            # Write files to disk
            for rel_path, content in generated_files.items():
                await project_manager.write_file(project, rel_path, content)

            # Execute / lint
            exec_result_text = ""
            primary_lang = plan.get("primary_language", "python")
            if settings.ENABLE_CODE_EXECUTION and generated_files:
                await progress(f"🚀 Running code ({primary_lang})...")
                # Find an entrypoint to run
                entry = self._find_entrypoint(generated_files, primary_lang)
                if entry:
                    exec_result = await executor.execute(
                        generated_files[entry], primary_lang,
                        project_root=project.root,
                    )
                    exec_result_text = exec_result.summary()
                    await progress(
                        f"{'✅' if exec_result.success else '⚠️'} Execution: "
                        f"{'passed' if exec_result.success else 'failed'} | "
                        f"{exec_result.execution_time_ms:.0f}ms"
                    )

            # Review
            await progress("🔬 Running internal review (functional + design)...")
            try:
                review = await self.reviewer.full_review(
                    task=raw_task,
                    code_files=generated_files,
                    execution_result=exec_result_text or None,
                    stack=plan.get("stack"),
                )
                last_review = review
            except Exception as e:
                await progress(f"⚠️ Review error: {e}, continuing...")
                review = ReviewResult(score=0.6, passed=False, stage="error",
                                      issues=[str(e)])
                last_review = review

            await progress(review.summary())

            if review.passed:
                # Commit to git
                project_manager.git_commit(
                    project,
                    f"feat: {raw_task[:60]} (score: {review.score:.2f})"
                )
                project_manager.record_task(project, {
                    "task": raw_task,
                    "score": review.score,
                    "iterations": iteration,
                    "files": list(generated_files.keys()),
                })
                await progress(
                    f"✅ Code accepted! Score: {review.score:.0%} | "
                    f"Iterations: {iteration} | "
                    f"Total time: {time.monotonic() - t_start:.1f}s"
                )
                return TaskResult(
                    task_id=task_id,
                    status=TaskStatus.DONE,
                    project_name=proj_name,
                    summary=review.raw_feedback,
                    files_created=list(generated_files.keys()),
                    final_score=review.score,
                    iterations=iteration,
                    total_time_s=time.monotonic() - t_start,
                )

            # Not passed: generate revision prompt
            revision_prompt = await self.reviewer.generate_fix_prompt(
                raw_task, review, generated_files
            )
            # Update context with latest files for next iteration
            context = project_manager.get_context_for_task(project, raw_task)

        # Max iterations reached
        score = last_review.score if last_review else 0.0
        project_manager.git_commit(
            project,
            f"wip: {raw_task[:60]} (max iterations, score: {score:.2f})"
        )
        return TaskResult(
            task_id=task_id,
            status=TaskStatus.DONE,
            project_name=proj_name,
            summary=(
                f"Reached max iterations ({settings.MAX_ITERATIONS}). "
                f"Best score: {score:.0%}. "
                f"Code saved but may need manual review."
            ),
            files_created=list(generated_files.keys()),
            final_score=score,
            iterations=settings.MAX_ITERATIONS,
            total_time_s=time.monotonic() - t_start,
        )

    def _find_entrypoint(self, files: dict[str, str], language: str) -> Optional[str]:
        """Find the most likely entrypoint file to run for testing."""
        priorities = {
            "python": ["main.py", "app.py", "run.py", "start.py"],
            "javascript": ["index.js", "main.js", "app.js", "server.js"],
            "typescript": ["index.ts", "main.ts", "app.ts"],
            "go": ["main.go"],
        }
        for name in priorities.get(language, []):
            if name in files:
                return name
        # Return any file in the right language
        ext_map = {"python": ".py", "javascript": ".js", "typescript": ".ts", "go": ".go"}
        ext = ext_map.get(language, "")
        for path in files:
            if path.endswith(ext):
                return path
        return None

    async def submit_task(
        self,
        raw_task: str,
        project_name: Optional[str] = None,
        progress_callback: Optional[Callable] = None,
    ) -> str:
        """Submit a task and return a task_id. Task runs in background."""
        import uuid
        task_id = str(uuid.uuid4())[:8]

        async def _run():
            return await self.run_task(task_id, raw_task, project_name, progress_callback)

        loop = asyncio.get_event_loop()
        aio_task = loop.create_task(_run())
        self._running_tasks[task_id] = aio_task
        aio_task.add_done_callback(lambda t: self._running_tasks.pop(task_id, None))
        return task_id

    def get_running_tasks(self) -> list[str]:
        return list(self._running_tasks.keys())


# Singleton
orchestrator = Orchestrator()
