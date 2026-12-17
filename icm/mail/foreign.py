"""Foreign documents: unrelated mail that arrives in a claim file's envelope (scope doc, stack 10:
the ``foreign_document`` flag).

With chance ``foreign_document_rate`` a claim file's envelope also holds one piece of mail that
has nothing to do with the claim: a marketing mailer, a newsletter, an unrelated vendor's invoice,
a shipping notice. It sits among the claimant's attachments (``after_position``: the position of
the claim-file document it follows).

It is labelled as what it is, a document of class ``other`` with its own fields and triage, in a
matter of its own (``ICM-FOREIGN-...``) and in the claim file's experiment set, so it never leaks
across sets. The Digital Forensics Expert must flag it ``foreign_document`` and detach it from
the claim's package to the ``other`` bin; the claim's ``packages.jsonl`` row lists it under
``foreign``. The claim itself, its documents and its bundles never change.

The draw comes from a stream of its own, so a dataset without foreign documents is unchanged.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from ..rng import substream
from .matter import MailMatter
from .other import document

#: What turns up in a claim's envelope by mistake, and how often.
KINDS = {"marketing": 3.0, "newsletter": 2.0, "invoice": 2.0, "shipping_notice": 1.0, "spam": 1.0, "receipt": 1.0}
STREAM = "foreign"
FLAG = "foreign_document"


def matter_id(seed: int, index: int) -> str:
    return f"ICM-FOREIGN-s{seed}-{index:06d}"


def foreign_for(cfg: Any, index: int, claim_matter: str, roles: list[str], lob: str) -> MailMatter | None:
    """The foreign document in claim file ``index``'s envelope, or None. ``roles`` are the claim
    file's documents' group roles, in file order; ``lob`` is its line; the foreign document lands after the claim form
    and before the carrier's own documents, among the attachments."""
    from .. import splits
    from ..templates.library import ALL

    if not cfg.foreign_document_rate:
        return None
    rng = substream(cfg.seed, "foreign", index)
    if rng.random() >= cfg.foreign_document_rate:
        return None
    from ..world import reference as ref

    if ref.LINES[lob].cms_table:  # a Medicare record is a matter of one document: nothing to arrive beside.
        return None  # The draw above was made; the stream is this claim's own, so no other claim moves.
    kinds = sorted(KINDS)
    kind = rng.choices(kinds, weights=[KINDS[k] for k in kinds])[0]
    form = roles.index("claim_form") + 1
    last = max([form, *(i for i, r in enumerate(roles, start=1) if r in ALL and r != "claim_form")])
    after = rng.randint(form, last)
    received = cfg.as_of_date - timedelta(days=rng.randint(1, 60))
    heldout = splits.set_of_stream(cfg, STREAM, index) == splits.HELDOUT
    mid = matter_id(cfg.seed, index)
    doc = document(kind, substream(cfg.seed, "foreign-doc", index, kind), received, heldout, mid, {
        "calibration_group": "foreign_document", "arrived_with": claim_matter, "after_position": after,
        "flags": [FLAG], "disposition": "detach", "route_to": "other"})
    return MailMatter(STREAM, index, mid, received, [doc])


def package_entry(row: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The foreign document as the claim's package lists it: out of the package, to the bin."""
    gt, expect = row["ground_truth"], row["extended"]["expectations"]
    return {"document_id": gt["document_id"], "filename": gt["filename"], "matter_id": gt["matter_id"],
            "after_position": expect["after_position"], "class": gt["expected"],
            "other_kind": gt["expected_subclass"], "flags": list(expect["flags"]),
            "disposition": expect["disposition"], "route_to": expect["route_to"]}
