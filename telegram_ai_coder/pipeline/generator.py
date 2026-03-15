"""
Code generation engine. Generates code for individual files,
handling large files by chunked generation with continuation.
"""

from __future__ import annotations

import asyncio
from typing import Optional

from ..ai.provider_manager import ProviderManager
from ..ai.providers.base import ChatMessage, CompletionResult
from ..utils.logger import get_logger
from .planner import FilePlan, ProjectPlan

logger = get_logger("generator")

CODEGEN_SYSTEM = """\
You are an expert software engineer. Generate COMPLETE, production-quality
code for the specified file. Requirements:

1. Write COMPLETE code — no placeholders, no "TODO", no "..." truncation
2. Include all imports, proper error handling, type hints where applicable
3. Follow best practices for the language/framework
4. If the file is large, generate ALL the code — do not skip sections
5. Return ONLY the code with no markdown fences or explanations
6. Make the code production-ready and well-structured
"""

CONTINUATION_SYSTEM = """\
You are continuing to write code for a file. The code so far is provided.
Continue writing from EXACTLY where it left off — do not repeat any code
that was already written. Write the next section and keep going until
the file is complete. Return ONLY code, no markdown fences.
"""


class CodeGenerator:
    def __init__(self, provider_manager: ProviderManager, max_concurrent: int = 4):
        self.pm = provider_manager
        self._semaphore = asyncio.Semaphore(max_concurrent)

    async def generate_file(
        self,
        file_plan: FilePlan,
        project_plan: ProjectPlan,
        existing_files: Optional[dict[str, str]] = None,
    ) -> str:
        """Generate complete code for a single file, using chunked continuation for large files."""
        async with self._semaphore:
            return await self._generate_with_continuation(
                file_plan, project_plan, existing_files or {}
            )

    async def generate_batch(
        self,
        file_plans: list[FilePlan],
        project_plan: ProjectPlan,
        existing_files: Optional[dict[str, str]] = None,
    ) -> dict[str, str]:
        """Generate code for multiple files in parallel."""
        existing = existing_files or {}
        tasks = [
            self.generate_file(fp, project_plan, existing)
            for fp in file_plans
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        generated: dict[str, str] = {}
        for fp, result in zip(file_plans, results):
            if isinstance(result, Exception):
                logger.error("Failed to generate %s: %s", fp.path, result)
                generated[fp.path] = f"# ERROR: Generation failed — {result}\n"
            else:
                generated[fp.path] = result
        return generated

    async def _generate_with_continuation(
        self,
        file_plan: FilePlan,
        project_plan: ProjectPlan,
        existing_files: dict[str, str],
    ) -> str:
        context = self._build_context(file_plan, project_plan, existing_files)

        messages = [
            ChatMessage(role="system", content=CODEGEN_SYSTEM),
            ChatMessage(role="user", content=context),
        ]

        logger.info("Generating %s (~%d lines)", file_plan.path, file_plan.estimated_lines)
        result = await self.pm.complete(messages, max_tokens=8192, temperature=0.2)
        if not result.success:
            raise RuntimeError(f"Generation failed for {file_plan.path}: {result.error}")

        code = self._clean_code(result.text)

        max_continuations = max(1, file_plan.estimated_lines // 200)
        for i in range(max_continuations):
            if self._looks_complete(code, file_plan):
                break

            logger.info(
                "Continuing %s (chunk %d/%d, %d lines so far)",
                file_plan.path, i + 1, max_continuations, code.count("\n"),
            )
            cont_messages = [
                ChatMessage(role="system", content=CONTINUATION_SYSTEM),
                ChatMessage(
                    role="user",
                    content=(
                        f"File: {file_plan.path}\nPurpose: {file_plan.purpose}\n\n"
                        f"Code written so far (last 100 lines):\n"
                        f"```\n{self._last_n_lines(code, 100)}\n```\n\n"
                        f"Continue writing. Estimated remaining: "
                        f"~{max(0, file_plan.estimated_lines - code.count(chr(10)))} lines."
                    ),
                ),
            ]
            cont_result = await self.pm.complete(
                cont_messages, max_tokens=8192, temperature=0.2
            )
            if not cont_result.success:
                break
            continuation = self._clean_code(cont_result.text)
            if not continuation.strip():
                break
            code = code.rstrip() + "\n\n" + continuation

        logger.info("Completed %s: %d lines", file_plan.path, code.count("\n") + 1)
        return code

    def _build_context(
        self,
        file_plan: FilePlan,
        project_plan: ProjectPlan,
        existing_files: dict[str, str],
    ) -> str:
        parts = [
            f"PROJECT: {project_plan.project_name}",
            f"DESCRIPTION: {project_plan.description}",
            f"TECH STACK: {', '.join(project_plan.tech_stack)}",
            f"\nFILE TO GENERATE: {file_plan.path}",
            f"PURPOSE: {file_plan.purpose}",
            f"ESTIMATED SIZE: ~{file_plan.estimated_lines} lines",
        ]

        if file_plan.dependencies:
            parts.append(f"\nDEPENDENCIES (files this imports from):")
            for dep in file_plan.dependencies:
                if dep in existing_files:
                    dep_preview = self._first_n_lines(existing_files[dep], 50)
                    parts.append(f"\n--- {dep} ---\n{dep_preview}")
                else:
                    dep_plan = next(
                        (f for f in project_plan.files if f.path == dep), None
                    )
                    if dep_plan:
                        parts.append(f"\n--- {dep} (not yet generated) ---")
                        parts.append(f"Purpose: {dep_plan.purpose}")

        parts.append(
            f"\nPROJECT FILE STRUCTURE:\n"
            + "\n".join(f"  {f.path} — {f.purpose}" for f in project_plan.files)
        )

        parts.append("\nGenerate the COMPLETE code for this file now.")
        return "\n".join(parts)

    @staticmethod
    def _clean_code(text: str) -> str:
        import re
        text = text.strip()
        text = re.sub(r"^```\w*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
        return text.strip()

    @staticmethod
    def _looks_complete(code: str, plan: FilePlan) -> bool:
        lines = code.count("\n") + 1
        if lines >= plan.estimated_lines * 0.7:
            return True
        stripped = code.rstrip()
        if stripped.endswith(("}", ")", "]", "EOF", "# END", "// END")):
            return True
        return False

    @staticmethod
    def _last_n_lines(text: str, n: int) -> str:
        lines = text.splitlines()
        return "\n".join(lines[-n:])

    @staticmethod
    def _first_n_lines(text: str, n: int) -> str:
        lines = text.splitlines()
        return "\n".join(lines[:n])
