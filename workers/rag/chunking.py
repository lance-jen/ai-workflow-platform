"""Markdown chunking: split by headings, then by size, keeping fenced code blocks whole.

Pure functions, no I/O, so the same code can run in tests and in activities.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHARS = 1200  # bge-m3 handles far more; smaller chunks give sharper citations
OVERLAP_CHARS = 150
MIN_CHARS = 40  # drop headings without body text

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True)
class Chunk:
    index: int
    heading: str  # "Section > Subsection", empty before the first heading
    text: str


def _blocks(lines: list[str]) -> list[str]:
    """Group lines into paragraphs; a fenced code block is one block."""
    blocks: list[str] = []
    current: list[str] = []
    in_fence = False
    for line in lines:
        if _FENCE.match(line):
            if in_fence:
                current.append(line)
                blocks.append("\n".join(current))
                current, in_fence = [], False
                continue
            if current:
                blocks.append("\n".join(current))
            current, in_fence = [line], True
            continue
        if in_fence:
            current.append(line)
        elif line.strip():
            current.append(line)
        elif current:
            blocks.append("\n".join(current))
            current = []
    if current:
        blocks.append("\n".join(current))
    return blocks


def _split_long(block: str) -> list[str]:
    """Hard-split a single block that is longer than MAX_CHARS, with overlap."""
    if len(block) <= MAX_CHARS:
        return [block]
    step = MAX_CHARS - OVERLAP_CHARS
    return [block[i : i + MAX_CHARS] for i in range(0, len(block), step)]


def _pack(blocks: list[str]) -> list[str]:
    """Pack blocks into chunks of at most MAX_CHARS; carry the tail of one into the next."""
    out: list[str] = []
    current = ""
    for block in (piece for b in blocks for piece in _split_long(b)):
        if current and len(current) + 2 + len(block) > MAX_CHARS:
            out.append(current)
            tail = current[-OVERLAP_CHARS:]
            current = tail + "\n\n" + block if len(tail) + 2 + len(block) <= MAX_CHARS else block
        else:
            current = current + "\n\n" + block if current else block
    if current:
        out.append(current)
    return out


def chunk_markdown(text: str) -> list[Chunk]:
    sections: list[tuple[list[str], list[str]]] = []  # (heading path, body lines)
    path: list[tuple[int, str]] = []
    body: list[str] = []
    in_fence = False

    def flush() -> None:
        if body:
            sections.append(([h for _, h in path], body.copy()))
            body.clear()

    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
        m = None if in_fence else _HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            path = [(lvl, h) for lvl, h in path if lvl < level] + [(level, m.group(2))]
        else:
            body.append(line)
    flush()

    chunks: list[Chunk] = []
    for headings, lines in sections:
        heading = " > ".join(headings)
        for piece in _pack(_blocks(lines)):
            if len(piece.strip()) >= MIN_CHARS:
                chunks.append(Chunk(index=len(chunks), heading=heading, text=piece.strip()))
    return chunks


def embedding_text(path: str, chunk: Chunk) -> str:
    """What gets embedded: location context plus the chunk, so headings help retrieval."""
    where = f"{path} | {chunk.heading}" if chunk.heading else path
    return f"{where}\n{chunk.text}"
