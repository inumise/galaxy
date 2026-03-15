"""Tests for workspace management."""

import pytest
import tempfile
from pathlib import Path

from telegram_ai_coder.ide.workspace import WorkspaceManager


@pytest.fixture
def workspace(tmp_path):
    return WorkspaceManager(tmp_path)


def test_create_project(workspace):
    state = workspace.create_project("myproject")
    assert state.name == "myproject"
    assert state.root.exists()
    assert state.status == "created"


def test_write_and_read_file(workspace):
    workspace.create_project("proj")
    workspace.write_file("proj", "src/main.py", "print('hello')")
    content = workspace.read_file("proj", "src/main.py")
    assert content == "print('hello')"


def test_list_files(workspace):
    workspace.create_project("proj")
    workspace.write_file("proj", "a.py", "# a")
    workspace.write_file("proj", "b.py", "# b")
    files = workspace.list_files("proj")
    assert len(files) == 2
    paths = {f.path for f in files}
    assert "a.py" in paths
    assert "b.py" in paths


def test_delete_file(workspace):
    workspace.create_project("proj")
    workspace.write_file("proj", "test.py", "# test")
    assert workspace.delete_file("proj", "test.py")
    assert workspace.read_file("proj", "test.py") is None


def test_get_tree(workspace):
    workspace.create_project("proj")
    workspace.write_file("proj", "src/main.py", "# main")
    workspace.write_file("proj", "src/utils.py", "# utils")
    tree = workspace.get_tree("proj")
    assert "main.py" in tree
    assert "utils.py" in tree


def test_list_projects(workspace):
    workspace.create_project("p1")
    workspace.create_project("p2")
    projects = workspace.list_projects()
    assert set(projects) == {"p1", "p2"}


def test_archive_project(workspace):
    workspace.create_project("proj")
    workspace.write_file("proj", "main.py", "print(1)")
    archive = workspace.archive_project("proj")
    assert archive is not None
    assert archive.exists()
    assert archive.suffix == ".zip"
