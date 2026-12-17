"""Line-specific claim forms: the employer's first report of injury, the life claimant's
statement and the two commercial health claims. All state the seven core v4 fields, because all
speak for the claim.

Layouts are our own (spec section 6, mode 3): they follow the field set and order of the
form families without copying any published form, its number or its wording.
"""

from __future__ import annotations

from ..render.layout import Doc, F, bullet, kv, line
from ..render.text import _common_values, label_document, money
from ..schema.labels import DocumentLabel
from ..schema.world import Claim
from ..world import medical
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


_SERVICE_TEXT = dict(medical.HCPCS)


def _health_claim(claim: Claim, doc_kind: str, title: str, institutional: bool) -> tuple[Doc, DocumentLabel]:
    """The commercial health claim, professional or institutional: the member's plan, the stay (when
    there is one), the diagnoses, one service line per charge, and the provider who rendered them."""
    line_ = ref.LINES[claim.lob]
    peril = line_.peril(claim.loss.peril)
    det = claim.details
    patient = claim.insured
    codes = det["service_codes"].split(",")
    d = Doc(doc_kind, "form", title=title)
    d.line(F("insurer", claim.policy.carrier), role="letterhead")
    d.line(title, role="title")
    d.blank()
    d.kv("Plan", line_.title)
    d.kv("Member ID", F("policy_number", claim.policy.number))
    d.kv("Claim Number", F("claim_number", claim.claim_number))
    d.kv("Patient", F("insured_party", patient.name))
    d.kv("Patient Address", patient.address, hint="wide")
    d.kv("Patient Phone", patient.phone)
    d.kv("Date of First Service" if not institutional else "Date of Admission",
         F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.blank()
    if institutional:
        d.kv("Facility", det["facility"])
        d.kv("Date of Discharge", det["discharge"])
        d.kv("Attending Provider NPI", det["attending_npi"])
        d.kv("Type of Stay", peril.label)
        diagnoses = det["diagnosis_codes"].split(",")
        d.kv("Principal Diagnosis", diagnoses[0])
        if diagnoses[1:]:
            d.kv("Other Diagnoses", ", ".join(diagnoses[1:]))
    else:
        d.kv("Type of Service", peril.label)
        d.kv("Diagnosis Codes", ", ".join(det["diagnosis_codes"].split(",")))
    d.section("Reason for the Claim:").blocks.append(line(F("damages_description", claim.loss.description)))
    d.blank()
    lines = d.section("Service Lines:", kind="table")
    when = claim.loss.date_of_loss.isoformat()
    for code, item in zip(codes, claim.line_items):
        lines.blocks.append(kv(f"{when}  {code}  {_SERVICE_TEXT[code]}", money(item.amount_cents), indent="  ", hint="money"))
    d.kv("Total Charge", F("claimed_amount", money(claim.claimed_cents)), hint="total")
    d.blank()
    d.kv("Billing Provider NPI" if institutional else "Rendering Provider NPI", det["rendering_npi"])
    d.blank()
    documents = _submitted(d, claim)
    d.blank()
    d.line("The member certifies that these services were received and that this claim is true and complete.", role="note")
    d.kv("Date Signed", F("date_filed", claim.date_filed.isoformat()))

    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "damages_description": claim.loss.description,
        "supporting_documents": documents,
        "intent": "claim_filing",
        "subject_matter": f"Health claim for {peril.label.lower()} services under member ID {claim.policy.number}.",
        "keywords": [line_.title, peril.label, claim.policy.carrier, title, claim.claim_number],
    }
    return d, label_document(d, claim, "claim_form", values)


def health_professional_claim(claim: Claim) -> tuple[Doc, DocumentLabel]:
    """Commercial health: a physician's or other professional's services, billed per service line."""
    return _health_claim(claim, "health_professional_claim", "Professional Health Claim", institutional=False)


def health_institutional_claim(claim: Claim) -> tuple[Doc, DocumentLabel]:
    """Commercial health: a facility's stay or surgery, billed per revenue line."""
    return _health_claim(claim, "health_institutional_claim", "Institutional Health Claim", institutional=True)
