"""Layout → HTML for the PDF. Every word printed is a word of ``doc_text``; nothing else is text.

Field runs are wrapped in ``<span class="f" data-field=...>`` so a later stage can locate them
on the page (boxes, phase 6). Short typed values never wrap, so each is one string in the PDF.
"""

from __future__ import annotations

import re

from markupsafe import escape

from ..schema import contract
from .layout import KV, Blank, Block, Bullet, Doc, Line, Run, Section
from .skins import Skin, mark_svg

#: Field types whose printed value must stay on one line.
_NOWRAP_TYPES = {"id", "name", "date", "money", "label"}
#: A plain-text word with a hyphen inside it (a reference such as PO-4071, a date in a sentence):
#: a browser may break the line after its hyphen, which the PDF's text then reports as a
#: line-end hyphen rather than the word of ``doc_text``. Such words stay on one line.
_HYPHENATED = re.compile(r"\S*\w-\w\S*")


def _field_type(name: str) -> str:
    """The field's type in the claim schema, else in the first class spec that names it."""
    if name in contract.FIELD_TYPES:
        return contract.FIELD_TYPES[name]
    from ..classes.registry import REGISTRY

    for spec in REGISTRY.values():
        if name in spec.field_types:
            return spec.field_types[name].split(":")[0]
    return ""


def _plain(text: str) -> str:
    out, at = [], 0
    for m in _HYPHENATED.finditer(text):
        out.append(str(escape(text[at:m.start()])))
        out.append(f'<span class="nw">{escape(m.group())}</span>')
        at = m.end()
    out.append(str(escape(text[at:])))
    return "".join(out)


def _runs(runs: list[Run]) -> str:
    out = []
    for run in runs:
        if run.field:
            nowrap = " nw" if _field_type(run.field) in _NOWRAP_TYPES else ""
            out.append(f'<span class="f{nowrap}" data-field="{run.field}">{escape(run.text)}</span>')
        else:
            out.append(_plain(run.text))
    return "".join(out)


def _kv_cell(kv: KV, design: str) -> str:
    cls = f"kv {kv.hint}".strip()
    # The text's leading spaces become a left inset of the same width (whitespace is not text in a PDF).
    style = f' style="padding-left:{len(kv.indent)}ch"' if kv.indent else ""
    return (f'<div class="{cls}"{style}><span class="k">{escape(kv.label)}:</span> '
            f'<span class="v">{_runs(kv.runs)}</span></div>')


def _li(block: Bullet) -> str:
    """The bullet's marker is printed as text, as in doc_text ("  - "). Its leading spaces are the
    list's indent, which ``ul.bl`` draws, so only the marker itself is text: the PDF's words, and
    their order, stay exactly those of doc_text (the audit compares them)."""
    marker = escape(block.prefix.strip())
    return f'<li><span class="bm">{marker}</span> {_runs(block.runs)}</li>' if marker else f"<li>{_runs(block.runs)}</li>"


def _line(block: Line) -> str:
    return f'<p class="ln {block.role}">{_runs(block.runs)}</p>'


def _section(section: Section, design: str) -> str:
    head = f'<h2 class="sh">{escape(section.heading)}</h2>'
    if section.kind == "table":
        rows = "".join(
            f'<tr><td class="d">{escape(b.indent.strip())}{escape(b.label)}:</td><td class="a">{_runs(b.runs)}</td></tr>'
            for b in section.blocks if isinstance(b, KV)
        )
        body = f'<table class="items">{rows}</table>'
    elif section.kind == "list":
        items = "".join(_li(b) for b in section.blocks if isinstance(b, Bullet))
        body = f'<ul class="bl">{items}</ul>'
    else:
        body = "".join(_block(b, design) for b in section.blocks)
        body = f'<div class="sbody">{body}</div>'
    return f'<section class="sec {section.kind}">{head}{body}</section>'


def _block(block: Block, design: str) -> str:
    if isinstance(block, Blank):
        return '<div class="gap"></div>'
    if isinstance(block, Line):
        return _line(block)
    if isinstance(block, KV):
        return _kv_cell(block, design)
    if isinstance(block, Bullet):
        return f'<ul class="bl">{_li(block)}</ul>'
    if isinstance(block, Section):
        return _section(block, design)
    raise TypeError(f"unknown block {block!r}")  # pragma: no cover


def _header(blocks: list[Block], skin: Skin) -> tuple[str, list[Block]]:
    """Letterhead lines (and a form's title) go into the page header beside the mark."""
    head: list[Line] = []
    rest = list(blocks)
    while rest and isinstance(rest[0], Line) and rest[0].role in ("letterhead", "letterhead_sub"):
        head.append(rest.pop(0))
    title = ""
    if rest and isinstance(rest[0], Line) and rest[0].role == "title":
        title = f'<div class="htitle">{_runs(rest.pop(0).runs)}</div>'
    names = "".join(_line(b) for b in head)
    html = (f'<header class="lh lh-{skin.letterhead}">{mark_svg(skin)}'
            f'<div class="names">{names}</div>{title}</header>')
    return html, rest


def render_body(doc: Doc, skin: Skin) -> str:
    """The page body: header, then blocks; runs of top-level fields become a grid."""
    header, blocks = _header(doc.blocks, skin)
    parts = [header]
    group: list[KV] = []

    def flush() -> None:
        if group:
            cells = "".join(_kv_cell(kv, doc.design) for kv in group)
            parts.append(f'<div class="grid">{cells}</div>')
            group.clear()

    for block in blocks:
        if isinstance(block, KV) and not block.indent:
            group.append(block)
            continue
        flush()
        parts.append(_block(block, doc.design))
    flush()
    classes = f"doc {doc.design} fs-{skin.form_style} hs-{skin.heading_style} {skin.density} font-{skin.house_font}"
    return f'<main class="{classes}">{"".join(parts)}</main>'


def skin_css(skin: Skin) -> str:
    return f":root{{--accent:{skin.accent};--tint:{skin.tint};}}"
