"""Line-specific claim forms: the employer's first report of injury and the life claimant's
statement. Both speak for the claim, so both state the seven core v4 fields.

Layouts are our own (spec section 6, mode 3): they follow the field set and order of the
form families without copying any published form, its number or its wording.
"""

from __future__ import annotations

from ..render.layout import Doc, F, bullet, kv, line
from ..render.text import _common_values, label_document, money
from ..schema.labels import DocumentLabel
from ..schema.world import Claim
from ..world import reference as ref


def _submitted(d: Doc, claim: Claim) -> list[str]:
    docs = d.section("Documents Submitted:", kind="list")
    documents = []
    for a in claim.attachments:
        if a.received:
            text = ref.ATTACHMENT_LABELS[a.kind] + (f" {a.reference}" if a.reference else "")
            docs.blocks.append(bullet(F("supporting_documents", text)))
            documents.append(text)
    return documents


def _amounts(d: Doc, claim: Claim, heading: str, total_label: str) -> None:
    items = d.section(heading, kind="table")
    for item in claim.line_items:
        items.blocks.append(kv(item.description, money(item.amount_cents), indent="  ", hint="money"))
    d.kv(total_label, F("claimed_amount", money(claim.claimed_cents)), hint="total")


def first_report_of_injury(claim: Claim) -> tuple[Doc, DocumentLabel]:
    """Workers' comp: the employer reports an employee's injury to its carrier."""
    line_ = ref.LINES[claim.lob]
    peril = line_.peril(claim.loss.peril)
    det = claim.details
    employer, employee = claim.insured, claim.claimant
    d = Doc("first_report_of_injury", "form", title="Employer's First Report of Injury")
    d.line(F("insurer", claim.policy.carrier), role="letterhead")
    d.line("EMPLOYER'S FIRST REPORT OF OCCUPATIONAL INJURY", role="title")
    d.blank()
    d.kv("Claim Number", F("claim_number", claim.claim_number))
    d.kv("Policy Number", F("policy_number", claim.policy.number))
    d.kv("Employer", F("insured_party", employer.name))
    d.kv("Date Reported", F("date_filed", claim.date_filed.isoformat()))
    d.kv("Employer Address", employer.address, hint="wide")
    d.kv("Employer Phone", employer.phone)
    d.kv("Policy Period", f"{claim.policy.effective.isoformat()} to {claim.policy.expiration.isoformat()}")
    d.blank()
    d.kv("Employee", employee.name)
    d.kv("Job Title", det["job_title"])
    d.kv("Employee Address", employee.address, hint="wide")
    d.kv("Employee Phone", employee.phone)
    d.kv("Date of Hire", det["hire_date"])
    d.kv("Average Weekly Wage", det["weekly_wage"])
    d.blank()
    d.kv("Date of Injury", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Place of Injury", claim.loss.location, hint="wide")
    d.kv("Nature of Injury", peril.label)
    d.kv("Part of Body Injured", det["body_part"])
    d.section("How the Injury Occurred:").blocks.append(line(F("damages_description", claim.loss.description)))
    d.blank()
    _amounts(d, claim, "Benefits Claimed:", "Total Amount Claimed")
    d.blank()
    documents = _submitted(d, claim)
    d.blank()
    d.line("The employer states that this report is true to the best of its knowledge.", role="note")
    d.line(f"Prepared for the employer: {employer.name}    Date: {claim.date_filed.isoformat()}", role="signature")

    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "damages_description": claim.loss.description,
        "supporting_documents": documents,
        "intent": "claim_filing",
        "subject_matter": f"Employer's report of a work injury ({peril.label.lower()}) under policy {claim.policy.number}.",
        "keywords": [line_.title, peril.label, claim.policy.carrier, "First Report of Injury", claim.claim_number],
    }
    return d, label_document(d, claim, "claim_form", values)


def claimant_statement(claim: Claim) -> tuple[Doc, DocumentLabel]:
    """Life: the beneficiary claims the benefits payable on the insured's death."""
    line_ = ref.LINES[claim.lob]
    peril = line_.peril(claim.loss.peril)
    det = claim.details
    insured, beneficiary = claim.insured, claim.claimant
    d = Doc("claimant_statement", "form", title="Claimant's Statement - Life Benefits")
    d.line(F("insurer", claim.policy.carrier), role="letterhead")
    d.line("CLAIMANT'S STATEMENT - LIFE INSURANCE BENEFITS", role="title")
    d.blank()
    d.kv("Claim Number", F("claim_number", claim.claim_number))
    d.kv("Policy Number", F("policy_number", claim.policy.number))
    d.kv("Insured (Deceased)", F("insured_party", insured.name))
    d.kv("Date of Birth", det["date_of_birth"])
    d.kv("Date of Death", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Place of Death", claim.loss.location, hint="wide")
    d.kv("Cause of Death", peril.label)
    d.section("Circumstances of Death:").blocks.append(line(F("damages_description", claim.loss.description)))
    d.blank()
    d.kv("Claimant", beneficiary.name)
    d.kv("Relationship to Insured", det["relationship"])
    d.kv("Claimant Address", beneficiary.address, hint="wide")
    d.kv("Claimant Phone", beneficiary.phone)
    d.kv("Date Submitted", F("date_filed", claim.date_filed.isoformat()))
    d.blank()
    _amounts(d, claim, "Benefits Claimed:", "Total Amount Claimed")
    d.blank()
    documents = _submitted(d, claim)
    d.blank()
    d.line("I declare that the statements in this claim are true and complete.", role="note")
    d.line(f"Signed: {beneficiary.name}    Date: {claim.date_filed.isoformat()}", role="signature")

    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "damages_description": claim.loss.description,
        "supporting_documents": documents,
        "intent": "claim_filing",
        "subject_matter": f"Claim for life benefits on the death of the insured under policy {claim.policy.number}.",
        "keywords": [line_.title, peril.label, claim.policy.carrier, "Claimant's Statement", claim.claim_number],
    }
    return d, label_document(d, claim, "claim_form", values)
