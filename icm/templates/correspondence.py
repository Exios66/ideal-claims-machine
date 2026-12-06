"""Letters in a claim file besides the determination: the claimant's cover letter and the
carrier's reservation of rights."""

from __future__ import annotations

from ..render.layout import Doc, F, bullet
from .core import _letter_to
from ..render.text import _common_values, label_document, money
from ..schema.labels import DocumentLabel
from ..schema.world import Claim
from ..world import reference as ref


def cover_letter(claim: Claim) -> tuple[Doc, DocumentLabel]:
    """The claimant sends the claim. No claim number exists yet, so the letter cites the policy."""
    line_ = ref.LINES[claim.lob]
    peril = line_.peril(claim.loss.peril)
    sender = claim.claimant
    d = Doc("cover_letter", "letter", title="Claim Cover Letter")
    d.issuer = sender.name
    d.line(sender.name, role="letterhead")
    d.line(sender.address, role="letterhead_sub")
    d.blank()
    d.line(["Date: ", F("date_filed", claim.date_filed.isoformat())], role="dateline")
    d.line(F("insurer", claim.policy.carrier), role="address")
    d.line("Claims Department", role="address")
    d.blank()
    d.line(["RE: Claim under policy ", F("policy_number", claim.policy.number)], role="title")
    d.kv("Insured", F("insured_party", claim.insured.name))
    d.kv("Date of Loss", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.blank()
    d.line("To the Claims Department,", role="salutation")
    d.blank()
    d.line(f"Please accept this letter and the enclosed documents as my claim under the {line_.title.lower()} "
           "policy named above, for the following loss:")
    d.line(F("damages_description", claim.loss.description), role="quote")
    d.blank()
    d.kv("Amount Claimed", F("claimed_amount", money(claim.claimed_cents)), hint="total")
    d.blank()
    enclosed = d.section("Enclosures:", kind="list")
    documents = []
    for a in claim.attachments:
        if a.received:
            text = ref.ATTACHMENT_LABELS[a.kind] + (f" {a.reference}" if a.reference else "")
            enclosed.blocks.append(bullet(F("supporting_documents", text)))
            documents.append(text)
    d.blank()
    d.line(f"Please contact me at {sender.phone} or {sender.email} with any questions.")
    d.blank()
    d.line("Sincerely,", role="closing")
    d.line(sender.name, role="signature")

    values = _common_values(claim) | {
        "claim_number": None,
        "date_filed": claim.date_filed.isoformat(),
        "damages_description": claim.loss.description,
        "supporting_documents": documents,
        "intent": "claim_filing",
        "subject_matter": f"Cover letter submitting a {peril.label.lower()} claim under policy {claim.policy.number}.",
        "keywords": [line_.title, peril.label, claim.policy.carrier, "Cover Letter"],
    }
    return d, label_document(d, claim, "cover_letter", values)


def reservation_of_rights(claim: Claim) -> tuple[Doc, DocumentLabel]:
    """The carrier keeps investigating without conceding coverage: the determination is pending."""
    line_ = ref.LINES[claim.lob]
    peril = line_.peril(claim.loss.peril)
    d = Doc("reservation_of_rights", "letter", title="Reservation of Rights")
    d.line(F("insurer", claim.policy.carrier), role="letterhead")
    d.line("Special Investigations Unit", role="letterhead_sub")
    d.blank()
    d.line(f"Date: {claim.decision_date.isoformat()}", role="dateline")
    addressee = _letter_to(claim)
    d.line(addressee.name, role="address")
    d.line(addressee.address, role="address")
    d.blank()
    d.line("RE: RESERVATION OF RIGHTS", role="title")
    d.kv("Claim Number", F("claim_number", claim.claim_number))
    d.kv("Policy Number", F("policy_number", claim.policy.number))
    d.kv("Insured", F("insured_party", claim.insured.name))
    d.kv("Date of Loss", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Date Reported", F("date_filed", claim.date_filed.isoformat()))
    d.blank()
    d.line(f"Dear {addressee.name},", role="salutation")
    d.blank()
    d.line(f"We are investigating the {line_.title.lower()} claim reported for the following loss:")
    d.line(F("damages_description", claim.loss.description), role="quote")
    d.blank()
    d.kv("Amount Claimed", F("claimed_amount", money(claim.claimed_cents)))
    d.kv("Coverage Determination", F("coverage_determination", "Pending"), hint="total", field="claim_checklist")
    d.blank()
    ror = "Reservation Of Rights: our investigation continues under a full reservation of rights"
    d.line([F("claim_checklist", ror), "."])
    d.line("Nothing we do while we investigate waives any right of the company under the policy, including "
           "the right to deny coverage. We may ask you for a recorded statement and for further documents.")
    d.blank()
    d.line("Sincerely,", role="closing")
    d.line(F("adjuster", claim.adjuster), role="signature")
    d.line("Claims Investigator", role="signature_title")

    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "adjuster": claim.adjuster,
        "damages_description": claim.loss.description,
        "coverage_determination": "pending",
        "intent": "coverage_determination",
        "subject_matter": f"Reservation of rights on {line_.title.lower()} claim {claim.claim_number} while a {peril.label.lower()} loss is investigated.",
        "keywords": [line_.title, peril.label, claim.policy.carrier, "Reservation of Rights", claim.claim_number],
        "claim_checklist": ["Coverage Determination: Pending", ror],
    }
    return d, label_document(d, claim, "reservation_of_rights", values)
