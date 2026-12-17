"""The packet planner: which documents a claim file holds, in the order they arrive.

Deterministic from the claim, its decision and the claim's ``packet`` substream. A document
is only planned when the claim world calls for it, so the file never contradicts the truth:
an attachment that was not received is never in the file, and a reservation of rights is
only sent on a claim held for investigation.
"""

from __future__ import annotations

import random

from ..render.layout import Doc
from ..rules.engine import Decision
from ..schema.labels import DocumentLabel
from ..schema.world import Claim
from ..templates import cms, core, correspondence, forms, library, reports
from ..world import reference as ref

#: Chance that a claimant sends a cover letter with the claim.
COVER_LETTER_RATE = 0.5
#: Chance that a claim reaching the amount review gets a field adjuster's report.
ADJUSTER_REPORT_RATE = 0.6

#: The claim form each line files on.
CLAIM_FORMS = {
    "workers_comp": forms.first_report_of_injury,
    "life": forms.claimant_statement,
    "health_professional": forms.health_professional_claim,
    "health_institutional": forms.health_institutional_claim,
}

Rendered = tuple[Doc, DocumentLabel]


def reached_amount_review(decision: Decision) -> bool:
    """The claim passed the coverage checks and the holds, so its damages were assessed."""
    return decision.determination in ("approved", "partial") or decision.reasons == ["R_BELOW_DEDUCTIBLE"]


def plan_claim_file(claim: Claim, decision: Decision, rng: random.Random) -> list[Rendered]:
    if ref.LINES[claim.lob].cms_table:  # a Medicare claim's file is its one record, whatever the draws
        return [cms.record(claim)]
    # Every draw is made up front, in a fixed order, so whether one document is present never
    # shifts the draw that decides another.
    cover = rng.random() < COVER_LETTER_RATE
    adjuster = rng.random() < ADJUSTER_REPORT_RATE

    documents: list[Rendered] = []
    if cover:
        documents.append(correspondence.cover_letter(claim))
    documents.append(CLAIM_FORMS.get(claim.lob, core.loss_notice)(claim))
    for attachment in claim.attachments:
        template = library.ALL.get(attachment.kind)
        if attachment.received and template is not None:
            rendered = template(claim, attachment)
            if rendered is not None:
                documents.append(rendered)
    if adjuster and reached_amount_review(decision):
        documents.append(reports.adjuster_report(claim, decision))
    if "R_SIU_REFERRAL" in decision.reasons:
        documents.append(correspondence.reservation_of_rights(claim))
    documents.append(core.determination_letter(claim, decision))
    return documents
