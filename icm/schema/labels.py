"""Per-document label record: the scored value of each field and where it is stated."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

#: Extractability of a field in one document (design section 9).
STATUSES = ("clear", "degraded", "misstated", "ambiguous", "unreadable", "absent")


class FieldLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Any = None
    presence: Literal["populated", "schema_documented_absence", "pending_annotation", "not_applicable"] = "populated"
    status: Literal["clear", "degraded", "misstated", "ambiguous", "unreadable", "absent"] = "clear"
    #: Character spans ``[start, end)`` in ``doc_text`` where the value is printed.
    spans: list[tuple[int, int]] = Field(default_factory=list)
    as_printed: list[str] = Field(default_factory=list)
    #: What each span printed before text noise (spec section 9), parallel to ``spans``; empty
    #: when the text is clean and ``as_printed`` is already that.
    canonical: list[str] = Field(default_factory=list)


class DocumentLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    doc_kind: str
    group_role: str
    doc_text: str
    fields: dict[str, FieldLabel]
