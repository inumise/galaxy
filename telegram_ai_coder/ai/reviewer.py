"""
Internal AI reviewer — performs code review, design review, and
drives the revision loop until quality thresholds are met.

Two review stages:
1. Code Review: correctness, bugs, completeness, best practices
2. Design Review: architecture, patterns, maintainability, coherence
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

from .provider_manager import ProviderManager
from .providers.base import ChatMessage
from ..utils.logger import get_logger

logger = get_logger("reviewer")

CODE_REVIEW_SYSTEM = """\
You are a senior code reviewer. Review the provided code file for:

1. **Correctness**: Logic errors, off-by-one, null handling, edge cases
2. **Completeness**: Missing implementations, stubs, TODOs, truncated code
3. **Security**: SQL injection, XSS, hardcoded secrets, path traversal
4. **Best Practices**: Naming, error handling, resource management
5. **Performance**: Obvious N+1 queries, unnecessary allocations, blocking calls

Respond in JSON format:
{
  "score": <1-10>,
  "passed": <true if score >= 7>,
  "issues": [
    {"severity": "error|warning|info", "line": <int|null>,
     "message": "<description>", "fix_suggestion": "<how to fix>"}
  ],
  "summary": "<one paragraph overall assessment>"
}

Return ONLY valid JSON.
"""

DESIGN_REVIEW_SYSTEM = """\
You are a software architect reviewing a complete project. Evaluate:

1. **Architecture**: Is the structure sound? Are concerns separated?
2. **Consistency**: Do modules follow consistent patterns?
3. **Dependencies**: Are they reasonable? Any circular deps?
4. **Scalability**: Will this work at scale?
5. **Completeness**: Is anything critical missing?

Respond in JSON format:
{
  "score": <1-10>,
  "passed": <true if score >= 7>,
  "issues": [
    {"area": "<architecture|consistency|deps|scalability|completeness>",
     "severity": "error|warning|info",
     "message": "<description>", "fix_suggestion": "<how to fix>"}
  ],
  "summary": "<one paragraph overall assessment>"
}

Return ONLY valid JSON.
"""

FIX_SYSTEM = """\
You are a code fixer. Given the original code and review feedback,
produce the FIXED version of the entire file. Apply all suggested fixes.
Return ONLY the complete fixed code with no markdown fences.
"""


@dataclass
class ReviewIssue:
    severity: str
    message: str
    fix_suggestion: str = ""
    line: Optional[int] = None
    area: str = ""


@dataclass
class ReviewResult:
    score: int
    passed: bool
    issues: list[ReviewIssue]
    summary: str
    raw: dict = field(default_factory=dict)


class AIReviewer:
    """Runs AI-powered code and design reviews with automatic fix loops."""

    def __init__(self, provider_manager: ProviderManager, max_rounds: int = 5):
        self.pm = provider_manager
        self.max_rounds = max_rounds

    async def review_file(self, path: str, code: str) -> ReviewResult:
        """Review a single file."""
        messages = [
            ChatMessage(role="system", content=CODE_REVIEW_SYSTEM),
            ChatMessage(
                role="user",
                content=f"File: {path}\n\n```\n{code}\n```",
            ),
        ]
        result = await self.pm.complete(messages, max_tokens=4096, temperature=0.2)
        if not result.success:
            return ReviewResult(
                score=0, passed=False, issues=[], summary=f"Review failed: {result.error}"
            )
        return self._parse_review(result.text)

    async def review_project(
        self, files: dict[str, str], project_description: str
    ) -> ReviewResult:
        """Design-level review of the entire project."""
        file_list = "\n".join(
            f"  {path} ({content.count(chr(10))+1} lines)"
            for path, content in files.items()
        )

        sample_files = ""
        char_budget = 15_000
        for path, content in files.items():
            entry = f"\n--- {path} ---\n{content[:2000]}\n"
            if len(sample_files) + len(entry) > char_budget:
                break
            sample_files += entry

        messages = [
            ChatMessage(role="system", content=DESIGN_REVIEW_SYSTEM),
            ChatMessage(
                role="user",
                content=(
                    f"Project: {project_description}\n\n"
                    f"Files:\n{file_list}\n\n"
                    f"Sample contents:{sample_files}"
                ),
            ),
        ]
        result = await self.pm.complete(messages, max_tokens=4096, temperature=0.2)
        if not result.success:
            return ReviewResult(
                score=0, passed=False, issues=[],
                summary=f"Design review failed: {result.error}",
            )
        return self._parse_review(result.text)

    async def fix_file(
        self, path: str, code: str, review: ReviewResult
    ) -> str:
        """Apply review fixes to a file."""
        issues_text = "\n".join(
            f"- [{i.severity}] {i.message}"
            + (f" (line {i.line})" if i.line else "")
            + (f"\n  Fix: {i.fix_suggestion}" if i.fix_suggestion else "")
            for i in review.issues
        )
        messages = [
            ChatMessage(role="system", content=FIX_SYSTEM),
            ChatMessage(
                role="user",
                content=(
                    f"File: {path}\n\n"
                    f"Review score: {review.score}/10\n"
                    f"Issues:\n{issues_text}\n\n"
                    f"Original code:\n```\n{code}\n```\n\n"
                    f"Produce the complete fixed file."
                ),
            ),
        ]
        result = await self.pm.complete(messages, max_tokens=8192, temperature=0.2)
        if not result.success:
            logger.warning("Fix failed for %s: %s", path, result.error)
            return code
        fixed = result.text.strip()
        fixed = re.sub(r"^```\w*\n?", "", fixed)
        fixed = re.sub(r"\n?```$", "", fixed)
        return fixed.strip()

    async def review_and_fix_loop(
        self, path: str, code: str
    ) -> tuple[str, ReviewResult]:
        """
        Review-fix loop: review code, fix issues, re-review, until
        passing or max rounds reached.
        """
        current_code = code
        last_review = None

        for round_num in range(1, self.max_rounds + 1):
            logger.info("Review round %d/%d for %s", round_num, self.max_rounds, path)
            review = await self.review_file(path, current_code)
            last_review = review

            if review.passed:
                logger.info(
                    "%s passed review (score %d/10) on round %d",
                    path, review.score, round_num,
                )
                return current_code, review

            if not review.issues:
                break

            logger.info(
                "%s score %d/10, %d issues — fixing...",
                path, review.score, len(review.issues),
            )
            current_code = await self.fix_file(path, current_code, review)

        return current_code, last_review or ReviewResult(
            score=0, passed=False, issues=[], summary="No review performed"
        )

    def _parse_review(self, text: str) -> ReviewResult:
        text = text.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\{[\s\S]*\}", text)
            if match:
                try:
                    data = json.loads(match.group())
                except json.JSONDecodeError:
                    return ReviewResult(
                        score=5, passed=False, issues=[],
                        summary=f"Could not parse review output: {text[:200]}",
                    )
            else:
                return ReviewResult(
                    score=5, passed=False, issues=[],
                    summary=f"Could not parse review output: {text[:200]}",
                )

        issues = []
        for raw_issue in data.get("issues", []):
            issues.append(
                ReviewIssue(
                    severity=raw_issue.get("severity", "info"),
                    message=raw_issue.get("message", ""),
                    fix_suggestion=raw_issue.get("fix_suggestion", ""),
                    line=raw_issue.get("line"),
                    area=raw_issue.get("area", ""),
                )
            )

        return ReviewResult(
            score=data.get("score", 5),
            passed=data.get("passed", False),
            issues=issues,
            summary=data.get("summary", ""),
            raw=data,
        )
