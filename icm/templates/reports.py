"""The adjuster's report: the carrier's own assessment of the loss (intent ``loss_report``).

A report assesses and recommends; it does not determine coverage, so it carries no
``coverage_determination`` label. Its findings are the claim checklist, each printed as written.
"""

from __future__ import annotations

from datetime import timedelta

from ..render.layout import Doc, F, bullet, kv, line
from ..render.text import _common_values, label_document, money
from ..rules.engine import Decision
from ..schema.labels import DocumentLabel
from ..schema.world import Claim
from ..world import reference as ref


def report_date(claim: Claim) -> str:
    """Between the report and the decision, never after the decision."""
    return (claim.date_filed + timedelta(days=(claim.decision_date - claim.date_filed).days // 2)).isoformat()


def adjuster_report(claim: Claim, decision: Decision) -> tuple[Doc, DocumentLabel]:
    line_ = ref.LINES[claim.lob]
    peril = line_.peril(claim.loss.peril)
    cov = claim.policy.coverage
    covered = sum(i.amount_cents for i in claim.line_items if i.covered)
    d = Doc("adjuster_report", "form", title="Adjuster's Report")
    d.line(F("insurer", claim.policy.carrier), role="letterhead")
    d.line("ADJUSTER'S REPORT", role="title")
    d.blank()
    d.kv("Claim Number", F("claim_number", claim.claim_number))
    d.kv("Policy Number", F("policy_number", claim.policy.number))
    d.kv("Insured", F("insured_party", claim.insured.name))
    d.kv("Date of Loss", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Date Reported", F("date_filed", claim.date_filed.isoformat()))
    d.kv("Report Date", report_date(claim))
    d.kv("Adjuster", F("adjuster", claim.adjuster))
    d.kv("Line", line_.title)
    d.kv("Cause of Loss", peril.label)
    d.kv("Location of Loss", claim.loss.location, hint="wide")
    d.section("Loss Description:").blocks.append(line(F("damages_description", claim.loss.description)))
    d.blank()
    items = d.section("Damages Reviewed:", kind="table")
    for item in claim.line_items:
        note = "" if item.covered else " (not covered)"
        items.blocks.append(kv(item.description + note, money(item.amount_cents), indent="  ", hint="money"))
    d.kv("Total Claimed", F("claimed_amount", money(claim.claimed_cents)), hint="total")
    d.kv("Covered Amount", money(covered))
    d.kv("Policy Limit", money(cov.limit_cents))
    d.kv("Deductible", money(cov.deductible_cents))
    d.blank()

    received = [ref.ATTACHMENT_LABELS[a.kind] for a in claim.attachments if a.received]
    findings = [
        f"Amount Consistency: the itemised damages total {money(claim.claimed_cents)}, the amount claimed",
        f"Proof Of Loss: received - {', '.join(received)}" if received else "Proof Of Loss: none received",
        f"Policy Limits: {money(cov.limit_cents)}",
        f"Deductible: {money(cov.deductible_cents)}",
    ]
    section = d.section("Findings:", kind="list")
    for finding in findings:
        section.blocks.append(bullet(F("claim_checklist", finding)))
    d.blank()
    d.kv("Recommended Payment", money(decision.payable_cents), hint="total")
    d.blank()
    d.line(F("adjuster", claim.adjuster), role="signature")
    d.line("Field Adjuster", role="signature_title")

    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "adjuster": claim.adjuster,
        "damages_description": claim.loss.description,
        "intent": "loss_report",
        "subject_matter": f"Adjuster's assessment of a {peril.label.lower()} loss on {line_.title.lower()} claim {claim.claim_number}.",
        "keywords": [line_.title, peril.label, claim.policy.carrier, "Adjuster's Report", claim.claim_number],
        "claim_checklist": findings,
    }
    return d, label_document(d, claim, "adjuster_report", values)
