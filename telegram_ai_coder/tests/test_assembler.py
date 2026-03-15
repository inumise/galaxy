"""Tests for the code assembler."""

import pytest
from pathlib import Path

from telegram_ai_coder.pipeline.assembler import CodeAssembler
from telegram_ai_coder.pipeline.planner import ProjectPlan, FilePlan


@pytest.fixture
def assembler(tmp_path):
    return CodeAssembler(tmp_path)


def _make_plan(name="testproj") -> ProjectPlan:
    return ProjectPlan(
        project_name=name,
        description="Test project",
        tech_stack=["python"],
        files=[
            FilePlan(path="main.py", purpose="Entry point", estimated_lines=10),
            FilePlan(path="utils/helper.py", purpose="Helpers", estimated_lines=20),
        ],
        build_steps=[],
        test_strategy="pytest",
    )


def test_assemble_creates_files(assembler, tmp_path):
    plan = _make_plan()
    generated = {
        "main.py": "print('hello')\n",
        "utils/helper.py": "def helper(): pass\n",
    }
    project_dir = assembler.assemble(plan, generated)
    assert (project_dir / "main.py").exists()
    assert (project_dir / "utils" / "helper.py").exists()
    assert (project_dir / "main.py").read_text() == "print('hello')\n"


def test_read_project_files(assembler, tmp_path):
    plan = _make_plan()
    generated = {"a.py": "# a\n", "b.py": "# b\n"}
    project_dir = assembler.assemble(plan, generated)
    files = assembler.read_project_files(project_dir)
    assert "a.py" in files
    assert "b.py" in files


def test_update_file(assembler, tmp_path):
    plan = _make_plan()
    generated = {"main.py": "old\n"}
    project_dir = assembler.assemble(plan, generated)
    assembler.update_file(project_dir, "main.py", "new\n")
    assert (project_dir / "main.py").read_text() == "new\n"


def test_get_project_stats(assembler, tmp_path):
    plan = _make_plan()
    generated = {"a.py": "line1\nline2\n", "b.js": "var x = 1;\n"}
    project_dir = assembler.assemble(plan, generated)
    stats = assembler.get_project_stats(project_dir)
    assert stats["total_files"] == 2
    assert stats["total_lines"] >= 3
