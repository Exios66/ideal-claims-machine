"""Claim-file defects: what goes wrong with the file rather than the claim (spec sections 7 and 8,
"cross-document" defects; phase 5).

A claim file can arrive with (chance ``file_defect_rate``, one defect per affected file):

| Kind | What happens | Labels and routing |
|---|---|---|
| ``conflict`` | one attachment states a date, name or amount that disagrees with the rest of the file (a police report with another loss date, an estimate made out to a misspelt name) | the attachment is labelled as its page states it (``misstated``, the truth kept aside); it goes to review as ``boss_conflict`` |
| ``stray`` | an attachment from another claim is in the envelope | labelled with what it states, which is another claim's; it goes to review as ``boss_conflict`` and is not evidence for this claim's package |
| ``duplicate`` | an attachment arrives twice (sent again, or scanned twice) | the copy is labelled like the original; the sidecar names the original |

The claim itself never changes: its rules, decision and the other documents are the same as
without the defect. Every defect is registered with the documents it touched.
"""

from __future__ import annotations

import copy
import random
from typing import Any

from ..noise import content
from ..render.layout import Doc
from ..schema.labels import DocumentLabel
from ..schema.world import Claim
from ..world import reference as ref

KINDS = {"conflict": 3, "stray": 2, "duplicate": 2}
REVIEW_CAUSE = "boss_conflict"
#: What an attachment can contradict the file on, by kind of value.
CONFLICT_FIELDS = {"date_of_loss": "date", "insured_party": "name", "claimed_amount": "money"}
#: A claim the stray comes from: far from any dataset's own claims (indices count up from 0).
STRAY_BASE = 899_999


def _attachments(documents: list[DocumentLabel]) -> list[int]:
    from ..templates.library import ALL

    return [i for i, d in enumerate(documents) if d.group_role in ALL]


def apply(cfg: Any, claim: Claim, layouts: list[Doc], documents: list[DocumentLabel], content_records: list[dict],
          rng: random.Random) -> tuple[list[Doc], list[DocumentLabel], list[dict], list[dict], dict | None]:
    """Maybe give the file one defect. Returns the file's layouts, labels and content records
    (with documents added where the defect adds one), a per-document flag (``{}`` for
    untouched documents) and the defect record, or None."""
    flags: list[dict] = [{} for _ in documents]
    nothing = (layouts, documents, content_records, flags, None)
    if rng.random() >= cfg.file_defect_rate:
        return nothing
    kinds = list(KINDS)
    kind = rng.choices(kinds, weights=[KINDS[k] for k in kinds])[0]
    positions = _attachments(documents)
    if kind == "conflict":
        return _conflict(layouts, documents, content_records, flags, positions, rng) or nothing
    if not positions and kind == "duplicate":
        return nothing
    if kind == "duplicate":
        i = rng.choice(positions)
        layouts, documents = [*layouts], [*documents]
        layouts.insert(i + 1, copy.deepcopy(layouts[i]))
        documents.insert(i + 1, documents[i].model_copy(deep=True))
        content_records = [*content_records[:i + 1], copy.deepcopy(content_records[i]), *content_records[i + 1:]]
        flags.insert(i + 1, {"file_defect": "duplicate", "duplicate_of_position": i + 1,
                             "name_kind": f"{documents[i].doc_kind}_copy"})
        record = {"kind": "duplicate", "document": documents[i].doc_kind, "positions": [i + 1, i + 2],
                  "description": f"The {documents[i].doc_kind.replace('_', ' ')} arrived twice."}
        return layouts, documents, content_records, flags, record
    return _stray(cfg, claim, layouts, documents, content_records, flags, positions, rng) or nothing


def _conflict(layouts, documents, content_records, flags, positions, rng):
    options = []
    for i in positions:
        doc, label = layouts[i], documents[i]
        for name, kind in CONFLICT_FIELDS.items():
            field = label.fields[name]
            if (field.presence == "populated" and field.status == "clear" and field.as_printed
                    and content._occurrences(doc, name, field.as_printed[0])):
                options.append((i, name, kind))
    if not options:
        return None
    i, name, kind = rng.choice(options)
    layouts, documents = [*layouts], [*documents]
    doc = copy.deepcopy(layouts[i])
    label = documents[i]
    field = label.fields[name]
    printed = field.as_printed[0]
    new, stated = content._misstate(kind, printed, field.value, rng)
    if new == printed:
        return None
    for runs, j in content._occurrences(doc, name, printed):
        runs[j] = type(runs[j])(new, name)
    change = {"kind": "misstate", "true": field.value, "true_printed": printed, "printed": new, "stated": stated}
    layouts[i] = doc
    documents[i] = content._relabel(doc, label, {name: change})
    flags[i] = {"file_defect": "conflict", "field": name, "stated": stated, "true": field.value}
    record = {"kind": "conflict", "document": label.doc_kind, "positions": [i + 1], "field": name,
              "stated": stated, "true": field.value,
              "description": f"The {label.doc_kind.replace('_', ' ')} states {name} as {new!r}, "
                             f"against {printed!r} in the rest of the file."}
    return layouts, documents, content_records, flags, record


def _stray(cfg, claim, layouts, documents, content_records, flags, positions, rng):
    from ..rng import substream
    from ..templates.library import ALL
    from ..world.sampler import sample_claim

    other = sample_claim(substream(cfg.seed, "stray-claim", claim.index), STRAY_BASE - claim.index, claim.lob,
                         cfg.as_of_date)
    candidates = [a for a in other.attachments if a.kind in ALL and a.kind != "claim_form"]
    rng.shuffle(candidates)
    for attachment in candidates:
        rendered = ALL[attachment.kind](other, attachment)
        if rendered is None:
            continue
        doc, label = rendered
        label = label.model_copy(update={"claim_id": claim.claim_id})
        # Into the envelope among the claimant's attachments: after the claim form, before the
        # carrier's own documents.
        form = next(i for i, d in enumerate(documents) if d.group_role == "claim_form")
        last = max([form, *positions])
        at = rng.randint(form + 1, last + 1)
        layouts = [*layouts[:at], doc, *layouts[at:]]
        documents = [*documents[:at], label, *documents[at:]]
        content_records = [*content_records[:at], {"fields": {}, "review_expected": False, "review_reason": ""},
                           *content_records[at:]]
        flags = [*flags[:at], {"file_defect": "stray", "belongs_to_claim": other.claim_number,
                               "name_kind": f"stray_{attachment.kind}"}, *flags[at:]]
        record = {"kind": "stray", "document": attachment.kind, "positions": [at + 1],
                  "belongs_to_claim": other.claim_number,
                  "description": f"{ref.ATTACHMENT_LABELS[attachment.kind]} for claim {other.claim_number} "
                                 f"is in the file of claim {claim.claim_number}."}
        return layouts, documents, content_records, flags, record
    return None


def routes_to_review(flag: dict) -> bool:
    return flag.get("file_defect") in ("conflict", "stray")
