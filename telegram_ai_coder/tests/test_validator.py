"""Tests for the validation pipeline."""

import pytest
import tempfile
from pathlib import Path

from telegram_ai_coder.pipeline.validator import ProjectValidator


@pytest.fixture
def validator():
    return ProjectValidator()


def test_valid_python(validator, tmp_path):
    files = {"main.py": "def hello():\n    return 'world'\n"}
    report = validator.validate(tmp_path, files)
    assert report.passed
    assert len(report.errors) == 0


def test_invalid_python_syntax(validator, tmp_path):
    files = {"bad.py": "def hello(\n"}
    report = validator.validate(tmp_path, files)
    assert not report.passed
    assert any(i.rule == "python-syntax" for i in report.issues)


def test_valid_json(validator, tmp_path):
    files = {"config.json": '{"key": "value"}'}
    report = validator.validate(tmp_path, files)
    assert report.passed


def test_invalid_json(validator, tmp_path):
    files = {"bad.json": "{bad json}"}
    report = validator.validate(tmp_path, files)
    assert not report.passed
    assert any(i.rule == "json-syntax" for i in report.issues)


def test_empty_file_warning(validator, tmp_path):
    files = {"empty.py": ""}
    report = validator.validate(tmp_path, files)
    assert any(i.rule == "empty-file" for i in report.issues)


def test_todo_marker_detected(validator, tmp_path):
    files = {"todo.py": "# TODO: implement this\ndef placeholder(): pass\n"}
    report = validator.validate(tmp_path, files)
    assert any(i.rule == "todo-marker" for i in report.issues)


def test_generation_failure_detected(validator, tmp_path):
    files = {"failed.py": "# ERROR: Generation failed — timeout\n"}
    report = validator.validate(tmp_path, files)
    assert not report.passed
    assert any(i.rule == "generation-failed" for i in report.issues)
