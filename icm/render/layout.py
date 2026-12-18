"""The document layout model: one definition per document, rendered to text and to HTML/PDF.

A template builds a :class:`Doc` of blocks. Every value that is a scored field is placed as a
:class:`Run` carrying the field name, so the text backend records its character span and the
HTML backend marks it, from the same call. The PDF therefore states exactly the words of
``doc_text``; layout and decoration (rules, boxes, the monogram, the synthetic-marking band)
are the only things the PDF adds, and none of them is text.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Union


@dataclass(frozen=True)
class Run:
    text: str
    #: Scored field this text is a printed occurrence of, or ``None`` for plain text.
    field: str | None = None


def F(name: str, text: str) -> Run:
    """A run printing scored field ``name``."""
    return Run(text, name)


def T(text: str) -> Run:
    return Run(text)


Runs = list[Run]


def _runs(value: "str | Run | list[str | Run]") -> Runs:
    if isinstance(value, str):
        return [Run(value)]
    if isinstance(value, Run):
        return [value]
    return [Run(v) if isinstance(v, str) else v for v in value]


@dataclass
class Line:
    """One line of text. ``role`` only steers styling: letterhead, title, body, address,
    salutation, closing, signature, note."""

    runs: Runs
    role: str = "body"


@dataclass
class Blank:
    """An empty line in the text; vertical space in the PDF."""


@dataclass
class KV:
    """``<indent><label>: <value>`` in text; a labelled box (forms) or a labelled line (letters)."""

    label: str
    runs: Runs
    indent: str = ""
    #: Styling hint: "money" right-aligns, "wide" spans a whole form row, "total" emphasises.
    hint: str = ""
    #: Scored field the whole printed ``<label>: <value>`` is an occurrence of (a checklist
    #: entry that quotes its line), besides any field runs inside the value.
    field: str | None = None


@dataclass
class Bullet:
    runs: Runs
    prefix: str = "  - "


@dataclass
class Section:
    """A heading line (printed exactly as ``heading``) followed by its blocks."""

    heading: str
    blocks: list["Block"] = field(default_factory=list)
    #: "fields" (a form grid), "table" (item rows), "list", "text"
    kind: str = "text"


Block = Union[Line, Blank, KV, Bullet, Section]


@dataclass
class Doc:
    doc_kind: str
    #: "form", "letter" or "report": picks the page design.
    design: str
    blocks: list[Block] = field(default_factory=list)
    #: Short human title for the PDF metadata and the gallery.
    title: str = ""
    #: Who issued the document, when not the carrier (a police department, a provider, the
    #: claimant): it picks the letterhead identity. Never printed by itself.
    issuer: str = ""
    #: The attachment's own entities (report number and officer, provider, case number and
    #: court, speakers): sidecar truth, never scored (spec section 4, increment 5).
    entities: dict = field(default_factory=dict)

    # Builder helpers, so templates read top to bottom like the page.
    def line(self, value: "str | Run | Runs" = "", role: str = "body") -> "Doc":
        self.blocks.append(Line(_runs(value), role) if value != "" else Blank())
        return self

    def blank(self) -> "Doc":
        self.blocks.append(Blank())
        return self

    def kv(self, label: str, value: "str | Run | Runs", hint: str = "", field: str | None = None) -> "Doc":
        self.blocks.append(KV(label, _runs(value), hint=hint, field=field))
        return self

    def section(self, heading: str, kind: str = "text") -> Section:
        section = Section(heading, kind=kind)
        self.blocks.append(section)
        return section


def kv(label: str, value: "str | Run | Runs", indent: str = "", hint: str = "") -> KV:
    return KV(label, _runs(value), indent=indent, hint=hint)


def bullet(value: "str | Run | Runs", prefix: str = "  - ") -> Bullet:
    return Bullet(_runs(value), prefix)


def line(value: "str | Run | Runs", role: str = "body") -> Line:
    return Line(_runs(value), role)
