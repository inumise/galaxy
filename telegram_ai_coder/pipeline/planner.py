"""
Task decomposition and project planning.
Breaks large project requests into a structured plan of files,
modules, dependencies, and generation order.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

from ..ai.provider_manager import ProviderManager
from ..ai.providers.base import ChatMessage
from ..utils.logger import get_logger

logger = get_logger("planner")

PLANNING_SYSTEM_PROMPT = """\
You are an expert software architect. Given a project description, produce a
detailed project plan in JSON format. The plan must include:

1. "project_name": short name
2. "description": one-paragraph summary
3. "tech_stack": list of technologies/languages
4. "structure": a flat list of file objects, each with:
   - "path": relative file path (e.g. "src/main.py")
   - "purpose": what this file does
   - "dependencies": list of other file paths this file imports/depends on
   - "estimated_lines": rough line count estimate
   - "priority": generation order (1 = first, higher = later)
5. "build_steps": list of shell commands to build/run the project
6. "test_strategy": how to test the project

IMPORTANT: Generate a COMPLETE file list — even for a 250,000-line project,
list every file. Group related files. Ensure dependencies are correct.
Return ONLY valid JSON, no markdown fences.
"""


@dataclass
class FilePlan:
    path: str
    purpose: str
    dependencies: list[str] = field(default_factory=list)
    estimated_lines: int = 50
    priority: int = 1


@dataclass
class ProjectPlan:
    project_name: str
    description: str
    tech_stack: list[str]
    files: list[FilePlan]
    build_steps: list[str]
    test_strategy: str
    raw_json: dict = field(default_factory=dict)

    @property
    def total_estimated_lines(self) -> int:
        return sum(f.estimated_lines for f in self.files)

    @property
    def generation_order(self) -> list[list[FilePlan]]:
        """Group files by priority for parallel generation."""
        groups: dict[int, list[FilePlan]] = {}
        for f in self.files:
            groups.setdefault(f.priority, []).append(f)
        return [groups[k] for k in sorted(groups)]


class ProjectPlanner:
    def __init__(self, provider_manager: ProviderManager):
        self.pm = provider_manager

    async def plan(self, user_request: str) -> ProjectPlan:
        """Generate a structured project plan from a natural language request."""
        logger.info("Planning project for request: %.100s...", user_request)

        messages = [
            ChatMessage(role="system", content=PLANNING_SYSTEM_PROMPT),
            ChatMessage(role="user", content=user_request),
        ]

        result = await self.pm.complete(messages, max_tokens=8192, temperature=0.2)
        if not result.success:
            raise RuntimeError(f"Planning failed: {result.error}")

        plan_data = self._parse_json(result.text)
        return self._build_plan(plan_data)

    async def refine_plan(
        self, plan: ProjectPlan, feedback: str
    ) -> ProjectPlan:
        """Refine an existing plan based on feedback."""
        messages = [
            ChatMessage(role="system", content=PLANNING_SYSTEM_PROMPT),
            ChatMessage(
                role="user",
                content=(
                    f"Here is the current plan:\n{json.dumps(plan.raw_json, indent=2)}\n\n"
                    f"Feedback/refinement request:\n{feedback}\n\n"
                    "Return the COMPLETE updated plan as JSON."
                ),
            ),
        ]
        result = await self.pm.complete(messages, max_tokens=8192, temperature=0.2)
        if not result.success:
            raise RuntimeError(f"Plan refinement failed: {result.error}")

        plan_data = self._parse_json(result.text)
        return self._build_plan(plan_data)

    def _parse_json(self, text: str) -> dict:
        text = text.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\{[\s\S]*\}", text)
            if match:
                return json.loads(match.group())
            raise ValueError(f"Could not parse plan JSON from AI response")

    def _build_plan(self, data: dict) -> ProjectPlan:
        files = []
        for f in data.get("structure", []):
            files.append(
                FilePlan(
                    path=f["path"],
                    purpose=f.get("purpose", ""),
                    dependencies=f.get("dependencies", []),
                    estimated_lines=f.get("estimated_lines", 50),
                    priority=f.get("priority", 1),
                )
            )
        return ProjectPlan(
            project_name=data.get("project_name", "project"),
            description=data.get("description", ""),
            tech_stack=data.get("tech_stack", []),
            files=files,
            build_steps=data.get("build_steps", []),
            test_strategy=data.get("test_strategy", ""),
            raw_json=data,
        )
