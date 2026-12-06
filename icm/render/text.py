"""Clean-text documents (quality grade T0) with labels recorded as the text is written.

The builder is the only way text is produced, and it records the character
span of every labeled value as it appends it. A label therefore cannot drift
from the page: both come from the same call.

Templates build a layout (``icm.render.layout``); ``icm.render.to_text`` walks it through
this builder, and ``icm.render.to_html`` renders the same layout for the PDF.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..schema import contract
from ..schema.labels import DocumentLabel, FieldLabel
from ..schema.world import Claim
from ..world import reference as ref

if TYPE_CHECKING:
    from .layout import Doc


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


class TextBuilder:
    def __init__(self) -> None:
        self._parts: list[str] = []
        self._length = 0
        self.spans: dict[str, list[tuple[int, int]]] = {}
        self.printed: dict[str, list[str]] = {}

    def add(self, text: str) -> "TextBuilder":
        self._parts.append(text)
        self._length += len(text)
        return self

    def field(self, name: str, text: str) -> "TextBuilder":
        """Append ``text`` and record it as a printed occurrence of field ``name``."""
        self.spans.setdefault(name, []).append((self._length, self._length + len(text)))
        self.printed.setdefault(name, []).append(text)
        return self.add(text)

    @property
    def length(self) -> int:
        return self._length

    def span_from(self, name: str, start: int) -> "TextBuilder":
        """Record everything appended since ``start`` as a printed occurrence of field ``name``."""
        self.spans.setdefault(name, []).append((start, self._length))
        self.printed.setdefault(name, []).append(self.text()[start:])
        return self

    def line(self, text: str = "") -> "TextBuilder":
        return self.add(text + "\n")

    def text(self) -> str:
        return "".join(self._parts)


def _label(builder: TextBuilder, claim: Claim, doc_kind: str, role: str, values: dict) -> DocumentLabel:
    fields: dict[str, FieldLabel] = {}
    for name in contract.FIELD_TYPES:
        value = values.get(name)
        empty = value is None or value == []
        fields[name] = FieldLabel(
            value=[] if empty and name in contract.LIST_FIELDS else value,
            presence="schema_documented_absence" if empty else "populated",
            status="absent" if empty else "clear",
            spans=builder.spans.get(name, []),
            as_printed=builder.printed.get(name, []),
        )
    return DocumentLabel(claim_id=claim.claim_id, doc_kind=doc_kind, group_role=role, doc_text=builder.text(), fields=fields)


def label_document(doc: "Doc", claim: Claim, role: str, values: dict) -> DocumentLabel:
    """Render ``doc`` to text and label it: spans come from the same pass that writes the text."""
    from .to_text import render_text

    return _label(render_text(doc), claim, doc.doc_kind, role, values)


def label_with_spec(doc: "Doc", spec: Any, owner_id: str, role: str, values: dict) -> DocumentLabel:
    """Label ``doc`` against a class spec (``icm.classes.ClassSpec``) rather than the claim
    schema: every field of the spec, valued as given, with the spans its runs printed."""
    from .to_text import render_text

    builder = render_text(doc)
    fields: dict[str, FieldLabel] = {}
    for name in spec.field_types:
        value = values.get(name)
        empty = value is None or value == []
        fields[name] = FieldLabel(
            value=[] if empty and name in spec.list_fields else value,
            presence="schema_documented_absence" if empty else "populated",
            status="absent" if empty else "clear",
            spans=builder.spans.get(name, []),
            as_printed=builder.printed.get(name, []),
        )
    return DocumentLabel(claim_id=owner_id, doc_kind=doc.doc_kind, group_role=role, doc_text=builder.text(),
                         fields=fields)


def _common_values(claim: Claim) -> dict:
    return {
        "claim_number": claim.claim_number,
        "policy_number": claim.policy.number,
        "insurer": claim.policy.carrier,
        "insured_party": claim.insured.name,
        "claim_type": ref.LINES[claim.lob].claim_type,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "claimed_amount": claim.claimed_cents / 100,
    }
