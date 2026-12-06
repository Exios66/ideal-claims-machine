"""The first two templates: notice of loss (claim form) and determination letter.

Ported from the phase 0–2 text renderer to the layout model without changing a character of
their ``doc_text``: the text backend prints exactly what the old builder printed.
"""

from __future__ import annotations

from ..render.layout import Doc, F, bullet, kv, line
from ..render.text import _common_values, label_document, money
from ..rules.engine import Decision
from ..schema.labels import DocumentLabel
from ..schema.world import Claim
from ..world import reference as ref


def _letter_to(claim: Claim):
    """Who a carrier letter is written to.

    On a life claim the insured has died. The letter goes to the beneficiary, who is the claimant,
    not to the person the loss notice says has died.
    """
    if claim.lob == "life":
        return claim.claimant
    return claim.insured


def _checklist_line(code: str, peril_label: str, facts: dict) -> str | None:
    """A checklist entry the letter also prints, or nothing when the page does not evidence it."""
    if code == "R_EXCLUSION":
        return f"Exclusions Cited: {peril_label}"
    if code == "R_LATE_NOTICE":
        return f"Timely Notice: reported {facts['delay']} days after the loss"
    if code == "R_BELOW_DEDUCTIBLE":
        return f"Deductible: {facts['deductible']}"
    return None




def _reference_block(d: Doc, claim: Claim) -> None:
    d.kv("Claim Number", F("claim_number", claim.claim_number))
    d.kv("Policy Number", F("policy_number", claim.policy.number))
    d.kv("Insured", F("insured_party", claim.insured.name))
    d.kv("Date of Loss", F("date_of_loss", claim.loss.date_of_loss.isoformat()))


def loss_notice(claim: Claim) -> tuple[Doc, DocumentLabel]:
    line_ = ref.LINES[claim.lob]
    peril = line_.peril(claim.loss.peril)
    d = Doc("loss_notice", "form", title=f"Notice of Loss - {line_.title}")
    d.line(F("insurer", claim.policy.carrier), role="letterhead")
    d.line(f"NOTICE OF LOSS - {line_.title.upper()}", role="title")
    d.blank()
    _reference_block(d, claim)
    d.kv("Date Reported", F("date_filed", claim.date_filed.isoformat()))
    d.kv("Policy Period", f"{claim.policy.effective.isoformat()} to {claim.policy.expiration.isoformat()}")
    d.kv("Agency", claim.policy.agency)
    d.blank()
    d.kv("Insured Address", claim.insured.address, hint="wide")
    d.kv("Insured Phone", claim.insured.phone)
    d.kv("Insured Email", claim.insured.email)
    if claim.claimant_relationship == "third_party":
        d.kv("Claimant", claim.claimant.name)
        d.kv("Claimant Address", claim.claimant.address, hint="wide")
        d.kv("Claimant Phone", claim.claimant.phone)
    d.blank()
    d.kv("Location of Loss", claim.loss.location, hint="wide")
    d.kv("Cause of Loss", peril.label)
    if claim.loss.authority_report_number:
        d.kv("Report Number", claim.loss.authority_report_number)
    d.section("Description of Loss:").blocks.append(line(F("damages_description", claim.loss.description)))
    d.blank()
    items = d.section("Amounts Claimed:", kind="table")
    for item in claim.line_items:
        items.blocks.append(kv(item.description, money(item.amount_cents), indent="  ", hint="money"))
    d.kv("Total Amount Claimed", F("claimed_amount", money(claim.claimed_cents)), hint="total")
    d.blank()
    docs = d.section("Documents Submitted:", kind="list")
    documents = []
    for a in claim.attachments:
        if a.received:
            text = ref.ATTACHMENT_LABELS[a.kind] + (f" {a.reference}" if a.reference else "")
            docs.blocks.append(bullet(F("supporting_documents", text)))
            documents.append(text)
    d.blank()
    d.line("I declare that the information given in this notice is true and complete.", role="note")
    d.line(f"Signed: {claim.claimant.name}    Date: {claim.date_filed.isoformat()}", role="signature")

    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "damages_description": claim.loss.description,
        # A notice of loss states no determination, so it carries none: the label is what the
        # document says, not the claim's state when it was filed.
        "supporting_documents": documents,
        "intent": "claim_filing",
        "subject_matter": f"Notice of a {peril.label.lower()} loss under {line_.title.lower()} policy {claim.policy.number}.",
        "keywords": [line_.title, peril.label, claim.policy.carrier, "Notice of Loss", claim.claim_number],
    }
    return d, label_document(d, claim, "claim_form", values)


def determination_letter(claim: Claim, decision: Decision) -> tuple[Doc, DocumentLabel]:
    line_ = ref.LINES[claim.lob]
    peril = line_.peril(claim.loss.peril)
    cov = claim.policy.coverage
    facts = {
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "effective": claim.policy.effective.isoformat(),
        "expiration": claim.policy.expiration.isoformat(),
        "cancelled_on": claim.policy.cancelled_on.isoformat() if claim.policy.cancelled_on else "",
        "cancel_reason": claim.policy.cancel_reason or "",
        "duplicate_of": claim.duplicate_of or "",
        "peril_lower": peril.label.lower(),
        "delay": (claim.date_filed - claim.loss.date_of_loss).days,
        "notice_limit_days": claim.policy.notice_limit_days,
        "covered": money(sum(i.amount_cents for i in claim.line_items if i.covered)),
        "deductible": money(cov.deductible_cents),
        "limit": money(cov.limit_cents),
        "not_covered": ", ".join(i.description for i in claim.line_items if not i.covered),
    }
    title = {"approved": "Approved", "denied": "Denied", "partial": "Partial", "pending": "Pending"}[decision.determination]

    d = Doc("determination_letter", "letter", title=f"Claim Determination - {title}")
    d.line(F("insurer", claim.policy.carrier), role="letterhead")
    d.line("Claims Department", role="letterhead_sub")
    d.blank()
    d.line(f"Date: {claim.decision_date.isoformat()}", role="dateline")
    addressee = _letter_to(claim)
    d.line(addressee.name, role="address")
    d.line(addressee.address, role="address")
    d.blank()
    d.line("RE: CLAIM DETERMINATION", role="title")
    _reference_block(d, claim)
    d.kv("Date Reported", F("date_filed", claim.date_filed.isoformat()))
    d.blank()
    d.line(f"Dear {addressee.name},", role="salutation")
    d.blank()
    d.line(f"We have reviewed the {line_.title.lower()} claim reported for the following loss:")
    d.line(F("damages_description", claim.loss.description), role="quote")
    d.blank()
    # The whole line is the first checklist entry; the title alone is the determination.
    d.kv("Coverage Determination", F("coverage_determination", title), hint="total", field="claim_checklist")
    d.kv("Amount Claimed", F("claimed_amount", money(claim.claimed_cents)))

    checklist = [f"Coverage Determination: {title}"]
    reasons: list[str] = []
    documents: list[str] = []
    if decision.determination in ("approved", "partial"):
        # The checklist entry is the line itself, so the label quotes the page.
        limit = f"Policy Limits: {money(cov.limit_cents)}"
        deductible = f"Deductible: {money(cov.deductible_cents)}"
        d.line(F("claim_checklist", limit))
        d.line(F("claim_checklist", deductible))
        d.line(f"Amount Payable: {money(decision.payable_cents)}")
        checklist += [limit, deductible]
    if decision.determination in ("denied", "partial"):
        d.blank()
        section = d.section("Reasons:", kind="list")
        for code in decision.reasons:
            sentence = ref.REASONS[code][1].format(**facts)
            section.blocks.append(bullet(F("denial_reasons", sentence)))
            reasons.append(sentence)
            extra = _checklist_line(code, peril.label, facts)
            if extra:
                d.line(F("claim_checklist", extra))
                checklist.append(extra)
    if decision.determination == "pending":
        d.blank()
        if "R_DOCS_MISSING" in decision.reasons:
            section = d.section("We cannot complete our review until we receive the following:", kind="list")
            for a in claim.attachments:
                if a.required and not a.received:
                    text = ref.ATTACHMENT_LABELS[a.kind]
                    section.blocks.append(bullet(F("supporting_documents", text)))
                    documents.append(text)
            if documents:
                outstanding = f"Proof Of Loss: outstanding - {', '.join(documents)}"
                d.line(F("claim_checklist", outstanding))
                checklist.append(outstanding)
        if "R_SIU_REFERRAL" in decision.reasons:
            d.line("This claim has been referred for further review. An investigator may contact you for a statement.")
    d.blank()
    d.line("If you have questions about this determination, contact the undersigned.")
    d.blank()
    d.line("Sincerely,", role="closing")
    d.line(F("adjuster", claim.adjuster), role="signature")
    d.line("Claims Adjuster", role="signature_title")

    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "adjuster": claim.adjuster,
        "damages_description": claim.loss.description,
        "coverage_determination": decision.determination,
        "denial_reasons": reasons,
        "supporting_documents": documents,
        "intent": "coverage_determination",
        "subject_matter": f"Coverage determination ({title.lower()}) on {line_.title.lower()} claim {claim.claim_number} for a {peril.label.lower()} loss.",
        "keywords": [line_.title, peril.label, claim.policy.carrier, "Claim Determination", title, claim.claim_number],
        "claim_checklist": checklist,
    }
    return d, label_document(d, claim, "determination_letter", values)

