"""Tests for text/code chunking utilities."""

import pytest
from telegram_ai_coder.utils.chunker import (
    chunk_text,
    chunk_code_by_blocks,
    iter_file_batches,
)


def test_chunk_text_small():
    text = "Hello world"
    result = chunk_text(text, max_chars=1000)
    assert result == [text]


def test_chunk_text_splits():
    text = "A" * 100 + "\n\n" + "B" * 100
    result = chunk_text(text, max_chars=120)
    assert len(result) == 2
    assert result[0].startswith("A")
    assert result[1].startswith("B")


def test_chunk_code_small():
    code = "line1\nline2\nline3\n"
    result = chunk_code_by_blocks(code, max_lines=100)
    assert result == [code]


def test_chunk_code_splits():
    lines = [f"line_{i}\n" for i in range(600)]
    code = "".join(lines)
    result = chunk_code_by_blocks(code, max_lines=300)
    assert len(result) >= 2


def test_iter_file_batches():
    files = {f"file_{i}.py": f"content_{i}" * 100 for i in range(10)}
    batches = list(iter_file_batches(files, max_batch_chars=500))
    assert len(batches) >= 2
    all_files = set()
    for batch in batches:
        all_files.update(batch.keys())
    assert all_files == set(files.keys())
