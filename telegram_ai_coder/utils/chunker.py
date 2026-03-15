"""Utilities for splitting large texts, code, and task lists into chunks."""

from __future__ import annotations

import re
from typing import Iterator


def chunk_text(text: str, max_chars: int = 12_000) -> list[str]:
    """Split text into chunks respecting paragraph boundaries."""
    if len(text) <= max_chars:
        return [text]
    paragraphs = re.split(r"\n{2,}", text)
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        if len(current) + len(para) + 2 > max_chars:
            if current:
                chunks.append(current.strip())
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current.strip():
        chunks.append(current.strip())
    return chunks or [text[:max_chars]]


def chunk_code_by_blocks(code: str, max_lines: int = 300) -> list[str]:
    """Split source code into chunks at logical block boundaries."""
    lines = code.splitlines(keepends=True)
    if len(lines) <= max_lines:
        return [code]

    chunks: list[str] = []
    current: list[str] = []

    for line in lines:
        current.append(line)
        if len(current) >= max_lines:
            boundary = _find_block_boundary(current)
            chunks.append("".join(current[:boundary]))
            current = current[boundary:]

    if current:
        chunks.append("".join(current))
    return chunks


def _find_block_boundary(lines: list[str]) -> int:
    """Find the best split point (empty line or dedent) near the end."""
    search_start = max(0, len(lines) - 50)
    best = len(lines)
    for i in range(len(lines) - 1, search_start, -1):
        stripped = lines[i].rstrip()
        if stripped == "" or (not stripped.startswith(" ") and not stripped.startswith("\t")):
            best = i + 1
            break
    return best


def iter_file_batches(
    files: dict[str, str], max_batch_chars: int = 20_000
) -> Iterator[dict[str, str]]:
    """Yield batches of {filename: content} that fit within a char budget."""
    batch: dict[str, str] = {}
    batch_size = 0
    for path, content in files.items():
        entry_size = len(path) + len(content) + 20
        if batch and batch_size + entry_size > max_batch_chars:
            yield batch
            batch = {}
            batch_size = 0
        batch[path] = content
        batch_size += entry_size
    if batch:
        yield batch
