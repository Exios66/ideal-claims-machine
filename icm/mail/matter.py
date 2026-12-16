"""A matter of non-claim mail: one or a few documents that arrive together or belong together."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..render.layout import Doc
from ..schema.labels import DocumentLabel


@dataclass
class MailDocument:
    layout: Doc
    label: DocumentLabel
    #: The class it must be routed to (``expected``) and its subclass.
    doc_class: str
    subclass: str
    #: Expectations beyond the class's fields: the calibration group it belongs to, how likely a
    #: classifier is to send it to ``other`` by mistake, and what triage of the ``other`` bin
    #: must do with it (``triage_action``, ``reclaim_class``).
    expect: dict[str, Any] = field(default_factory=dict)
    #: How the page was written and received when it is handwritten (``icm.noise.fill``), or None.
    fill: dict[str, Any] | None = None
    #: The evidence for the document-level labels (``content_topic``, ``sentiment_label``) of a
    #: correspondence document: ``{"content_topic": {"cue": str}, "sentiment_label": {"sentence": str | None}}``.
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class MailMatter:
    #: The stream it comes from (``other``), and its index in that stream.
    stream: str
    index: int
    matter_id: str
    #: When it reached the mailroom.
    received: date
    documents: list[MailDocument]
