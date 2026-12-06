"""Claim packages: a claim's related documents bundled as one input, the way they reach a mailroom.

Two bundles per claim (spec section 10, ``bundles.jsonl`` and ``claim_files/``):

- ``claim_submission``: what the claimant sends in one envelope or upload: the cover letter,
  the claim form and every attachment received, in arrival order.
- ``claim_file``: the whole claim file, carrier documents included (adjuster's report,
  reservation of rights, determination letter), as a file is transferred to counsel, a TPA or
  a reviewer.

A bundle's text is its documents' full text, in order, separated by a form feed (a page break,
as PDF text extraction gives it), so a model reads every form at once. Its labels are the
claim's fields as the bundle states them, merged from its documents' labels: every span points
into the bundle text, so each value is still verbatim where the label says. The bundle PDF is
its documents' PDFs in order; its pages are their page images.
"""

from __future__ import annotations

import io
import json
from typing import Any

from ..schema import contract
from ..schema.labels import DocumentLabel, FieldLabel
from ..templates.library import ALL as ATTACHMENT_TEMPLATES

#: Between two documents of a bundle: a page break.
SEPARATOR = "\f"

#: Roles a claimant sends; the carrier writes the rest.
SUBMISSION_ROLES = frozenset({"cover_letter", "claim_form", *ATTACHMENT_TEMPLATES})
KINDS = ("claim_submission", "claim_file")
#: What each bundle is for, as the ``intent`` label: a submission files a claim; a whole file
#: ends in the carrier's determination.
BUNDLE_INTENT = {"claim_submission": "claim_filing", "claim_file": "coverage_determination"}
#: The extraction schema's cap on ``keywords``: a bundle keeps the first, in document order (the
#: claim form's line, peril, carrier and title lead).
MAX_KEYWORDS = 8
#: Fields whose bundle value is the latest document's: the decision as it last stands.
LATEST_WINS = ("coverage_determination", "denial_reasons")


def silent(label: DocumentLabel) -> DocumentLabel:
    """``label`` stating nothing: a document in the package that is no evidence for its claim."""
    absent = FieldLabel(value=None, presence="schema_documented_absence", status="absent")
    return label.model_copy(update={"fields": {n: absent for n in label.fields}})


def members(kind: str, documents: list[DocumentLabel]) -> list[int]:
    """Positions of the documents a bundle of ``kind`` holds, in arrival order."""
    if kind == "claim_file":
        return list(range(len(documents)))
    return [i for i, d in enumerate(documents) if d.group_role in SUBMISSION_ROLES]


def bundle_text(documents: list[DocumentLabel]) -> tuple[str, list[tuple[int, int]]]:
    """The bundle text and each document's ``[start, end)`` in it."""
    parts, ranges, at = [], [], 0
    for n, doc in enumerate(documents):
        if n:
            parts.append(SEPARATOR)
            at += len(SEPARATOR)
        parts.append(doc.doc_text)
        ranges.append((at, at + len(doc.doc_text)))
        at += len(doc.doc_text)
    return "".join(parts), ranges


def _shifted(label: FieldLabel, offset: int) -> tuple[list[tuple[int, int]], list[str], list[str]]:
    """The label's spans moved by ``offset``, what each prints, and what each printed when clean."""
    return ([(s + offset, e + offset) for s, e in label.spans], list(label.as_printed),
            list(label.canonical or label.as_printed))


def merge_labels(kind: str, documents: list[DocumentLabel], ranges: list[tuple[int, int]],
                 subject: str, text: str) -> dict[str, FieldLabel]:
    """The bundle's 17 fields from its documents' labels (see the module docstring).

    Under text noise (spec section 9) a document may have lost a field (``pending_annotation``):
    the bundle states it if another document still does, except for the determination and
    denial reasons, which are the latest document's to state, readable or not.
    """
    fields: dict[str, FieldLabel] = {}
    for name in contract.FIELD_TYPES:
        populated = [(d, start) for d, (start, _) in zip(documents, ranges) if d.fields[name].presence == "populated"]
        lost = [d for d in documents if d.fields[name].presence == "pending_annotation"]
        spans: list[tuple[int, int]] = []
        printed: list[str] = []
        canonical: list[str] = []
        statuses: list[str] = []
        if name in LATEST_WINS:
            stating = [d for d in documents if d.fields[name].presence in ("populated", "pending_annotation")]
            if stating and stating[-1].fields[name].presence == "pending_annotation":
                populated = []
        if name == "intent":
            value: Any = BUNDLE_INTENT[kind]
        elif name == "subject_matter":
            value = subject
        elif name in contract.LIST_FIELDS and name not in LATEST_WINS:
            value = []
            for doc, start in populated:
                value += [v for v in doc.fields[name].value if v not in value]
            if name == "keywords":
                value = value[:MAX_KEYWORDS]
            for doc, start in populated:
                statuses.append(doc.fields[name].status)
                for (s, e), p, c in zip(*_shifted(doc.fields[name], start)):
                    if c in value:  # spans of a value the bundle keeps
                        spans.append((s, e))
                        printed.append(p)
                        canonical.append(c)
        elif populated:
            if name in LATEST_WINS:
                value = populated[-1][0].fields[name].value
            else:
                # Documents can disagree (a claimant misstated a field): the package states what
                # most of them say; a tie between different values is ambiguous.
                votes: dict[str, int] = {}
                for doc, _ in populated:
                    key = json.dumps(doc.fields[name].value, sort_keys=True)
                    votes[key] = votes.get(key, 0) + 1
                top = max(votes.values())
                leaders = [k for k, n in votes.items() if n == top]
                if len(leaders) > 1:
                    fields[name] = FieldLabel(value=[] if name in contract.LIST_FIELDS else None,
                                              presence="pending_annotation", status="ambiguous")
                    continue
                value = json.loads(leaders[0])
            for other, start in populated:
                if other.fields[name].value == value:
                    statuses.append(other.fields[name].status)
                    s, p, c = _shifted(other.fields[name], start)
                    spans += s
                    printed += p
                    canonical += c
        else:
            value = None
        empty = value is None or value == []
        if empty and lost:
            fields[name] = FieldLabel(value=[] if name in contract.LIST_FIELDS else None,
                                      presence="pending_annotation", status="unreadable")
            continue
        if empty:
            status = "absent"
        elif name in contract.LIST_FIELDS:
            status = "degraded" if "degraded" in statuses or lost else "clear"
        else:
            status = ("clear" if not statuses or "clear" in statuses
                      else "misstated" if "misstated" in statuses else "degraded")
        fields[name] = FieldLabel(
            value=[] if empty and name in contract.LIST_FIELDS else value,
            presence="schema_documented_absence" if empty else "populated",
            status=status, spans=spans, as_printed=printed,
            canonical=canonical if canonical != printed else [],
        )
        assert all(text[s:e] == p for (s, e), p in zip(spans, printed)), (kind, name)
    return fields


def merge_pdfs(pdfs: list[bytes]) -> tuple[bytes, list[int]]:
    """One PDF of the documents in order, and each document's page count."""
    from pypdf import PdfReader, PdfWriter

    writer, counts = PdfWriter(), []
    for data in pdfs:
        reader = PdfReader(io.BytesIO(data))
        counts.append(len(reader.pages))
        writer.append(reader)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue(), counts
