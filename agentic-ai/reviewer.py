"""
Internal AI-powered code reviewer and design checker.

Two-stage review:
  1. Functional review  – does the code work? correctness, edge cases, tests
  2. Design review      – architecture, patterns, maintainability, security

Returns a score (0-1) and detailed feedback.
The orchestrator keeps iterating until score >= settings.REVIEW_THRESHOLD.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger

from ai_providers import AIClient, Message
from config import settings


# ─────────────────────────────────────────────────────────────────────────────
# Data
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ReviewResult:
    score: float          # 0.0 – 1.0
    passed: bool
    stage: str            # "functional" | "design" | "combined"
    issues: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    raw_feedback: str = ""

    def summary(self) -> str:
        emoji = "✅" if self.passed else "🔄"
        lines = [
            f"{emoji} Review ({self.stage}): score={self.score:.2f} | "
            f"threshold={settings.REVIEW_THRESHOLD:.2f} | "
            f"{'PASSED' if self.passed else 'NEEDS REVISION'}",
        ]
        if self.issues:
            lines.append("\n**Issues:**")
            for i in self.issues:
                lines.append(f"  • {i}")
        if self.suggestions:
            lines.append("\n**Suggestions:**")
            for s in self.suggestions:
                lines.append(f"  • {s}")
        if self.strengths:
            lines.append("\n**Strengths:**")
            for s in self.strengths:
                lines.append(f"  • {s}")
        return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Reviewer
# ─────────────────────────────────────────────────────────────────────────────

class CodeReviewer:
    def __init__(self, ai: AIClient):
        self.ai = ai

    async def functional_review(
        self,
        task: str,
        code_files: dict[str, str],
        execution_result: Optional[str] = None,
    ) -> ReviewResult:
        """Check if code fulfills the requirements and works correctly."""
        files_text = self._format_files(code_files)
        exec_section = (
            f"\n## Execution Result\n```\n{execution_result}\n```\n"
            if execution_result
            else ""
        )

        prompt = f"""You are a senior code reviewer. Review the following code for FUNCTIONAL correctness.

## Original Task
{task}

## Code
{files_text}
{exec_section}

Evaluate strictly on:
1. Does the code fully implement the task requirements?
2. Are there bugs, logic errors, or edge cases not handled?
3. Is error handling adequate?
4. Are there any security vulnerabilities?
5. Is the code complete (no stubs, no TODOs that should be done)?

Respond ONLY with a JSON object in this exact format:
{{
  "score": 0.85,
  "issues": ["list of specific bugs or missing features"],
  "suggestions": ["list of improvements"],
  "strengths": ["list of what works well"],
  "summary": "one-paragraph overall assessment"
}}

Score guide:
- 1.0: Perfect, production ready
- 0.8-0.99: Good, minor issues only
- 0.6-0.79: Functional but has notable issues
- 0.4-0.59: Partial implementation, significant issues
- 0.0-0.39: Broken or major pieces missing"""

        return await self._run_review(prompt, "functional")

    async def design_review(
        self,
        task: str,
        code_files: dict[str, str],
        stack: list[str] = None,
    ) -> ReviewResult:
        """Check architecture, design patterns, maintainability."""
        files_text = self._format_files(code_files)
        stack_info = f"Tech stack: {', '.join(stack)}" if stack else ""

        prompt = f"""You are a software architect. Review the following code for DESIGN quality.

## Original Task
{task}
{stack_info}

## Code
{files_text}

Evaluate strictly on:
1. Architecture clarity and separation of concerns
2. Code organization and modularity
3. Naming conventions and readability
4. Appropriate use of design patterns
5. Scalability and maintainability
6. Code duplication and DRY principles
7. Documentation quality

Respond ONLY with a JSON object in this exact format:
{{
  "score": 0.85,
  "issues": ["list of design problems"],
  "suggestions": ["list of architectural improvements"],
  "strengths": ["list of design strengths"],
  "summary": "one-paragraph architectural assessment"
}}

Score guide:
- 1.0: Exemplary architecture
- 0.8-0.99: Good design, minor improvements possible
- 0.6-0.79: Acceptable but has structural issues
- 0.4-0.59: Needs significant refactoring
- 0.0-0.39: Poor design, major restructuring needed"""

        return await self._run_review(prompt, "design")

    async def full_review(
        self,
        task: str,
        code_files: dict[str, str],
        execution_result: Optional[str] = None,
        stack: list[str] = None,
    ) -> ReviewResult:
        """Run both functional and design review, return combined result."""
        func, design = await _gather_reviews(
            self.functional_review(task, code_files, execution_result),
            self.design_review(task, code_files, stack),
        )

        # Weight: 60% functional, 40% design
        combined_score = func.score * 0.6 + design.score * 0.4
        all_issues = func.issues + design.issues
        all_suggestions = func.suggestions + design.suggestions
        all_strengths = func.strengths + design.strengths

        return ReviewResult(
            score=round(combined_score, 3),
            passed=combined_score >= settings.REVIEW_THRESHOLD,
            stage="combined",
            issues=all_issues,
            suggestions=all_suggestions,
            strengths=all_strengths,
            raw_feedback=f"Functional: {func.raw_feedback}\n\nDesign: {design.raw_feedback}",
        )

    async def generate_fix_prompt(
        self,
        original_task: str,
        review: ReviewResult,
        code_files: dict[str, str],
    ) -> str:
        """Generate a precise revision task based on review feedback."""
        files_text = self._format_files(code_files)
        issues_text = "\n".join(f"- {i}" for i in review.issues)
        suggestions_text = "\n".join(f"- {s}" for s in review.suggestions)

        return f"""You previously attempted this task:

## Original Task
{original_task}

## Current Code
{files_text}

## Review Feedback (score: {review.score:.2f} - needs improvement)

### Issues to fix:
{issues_text}

### Suggested improvements:
{suggestions_text}

Please revise and improve the code to address ALL the issues above.
Return the complete, corrected implementation. Do not truncate any files."""

    async def _run_review(self, prompt: str, stage: str) -> ReviewResult:
        try:
            resp = await self.ai.chat(
                messages=[
                    Message(role="system", content=(
                        "You are an expert code reviewer. "
                        "Always respond with valid JSON only, no markdown, no extra text."
                    )),
                    Message(role="user", content=prompt),
                ],
                max_tokens=2048,
                temperature=0.1,
            )
            data = self._parse_json(resp.content)
            score = float(data.get("score", 0.5))
            return ReviewResult(
                score=score,
                passed=score >= settings.REVIEW_THRESHOLD,
                stage=stage,
                issues=data.get("issues", []),
                suggestions=data.get("suggestions", []),
                strengths=data.get("strengths", []),
                raw_feedback=data.get("summary", resp.content),
            )
        except Exception as e:
            logger.error(f"Review failed: {e}")
            return ReviewResult(
                score=0.5,
                passed=False,
                stage=stage,
                issues=[f"Review process error: {e}"],
                raw_feedback=str(e),
            )

    def _parse_json(self, text: str) -> dict:
        # Extract JSON from possible markdown code block
        match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        if match:
            return json.loads(match.group(1))
        # Try raw JSON
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        return json.loads(text)

    def _format_files(self, files: dict[str, str]) -> str:
        parts = []
        for path, content in files.items():
            lang = path.rsplit(".", 1)[-1] if "." in path else ""
            parts.append(f"### {path}\n```{lang}\n{content}\n```")
        return "\n\n".join(parts)


async def _gather_reviews(*coros):
    return await _async_gather(*coros)

async def _async_gather(*coros):
    import asyncio
    return await asyncio.gather(*coros)
