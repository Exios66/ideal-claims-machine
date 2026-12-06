"""Layout → clean ``doc_text`` (grade T0), recording the span of every field run."""

from __future__ import annotations

from .layout import KV, Blank, Block, Bullet, Doc, Line, Run, Section
from .text import TextBuilder


def _runs(b: TextBuilder, runs: list[Run]) -> None:
    for run in runs:
        if run.field:
            b.field(run.field, run.text)
        else:
            b.add(run.text)


def _block(b: TextBuilder, block: Block) -> None:
    if isinstance(block, Blank):
        b.line()
    elif isinstance(block, Line):
        _runs(b, block.runs)
        b.line()
    elif isinstance(block, KV):
        start = b.length + len(block.indent)
        b.add(f"{block.indent}{block.label}: ")
        _runs(b, block.runs)
        if block.field:
            b.span_from(block.field, start)
        b.line()
    elif isinstance(block, Bullet):
        b.add(block.prefix)
        _runs(b, block.runs)
        b.line()
    elif isinstance(block, Section):
        b.line(block.heading)
        for child in block.blocks:
            _block(b, child)
    else:  # pragma: no cover - the Block union is closed
        raise TypeError(f"unknown block {block!r}")


def render_text(doc: Doc) -> TextBuilder:
    b = TextBuilder()
    for block in doc.blocks:
        _block(b, block)
    return b
