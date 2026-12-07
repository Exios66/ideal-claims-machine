"""Attachments rendered as documents of their own (spec section 6a, the phase 3 core set).

An attachment is labelled against the claim schema with only the fields it prints; the rest
are documented-absent. A police report never states the policy or an amount claimed; an
estimate, a bill or a receipt states costs, not a claim, so none of them labels
``claimed_amount``. Issuers (police departments, providers, shops, vendors) are invented and
their layouts are our own: no real seal, badge or form number (spec section 12).
"""

from __future__ import annotations

from collections.abc import Callable

from ..render.layout import Doc, F, kv, line
from ..render.text import label_document, money
from ..schema.labels import DocumentLabel
from ..schema.world import Attachment, Claim, LineItem
from ..world import reference as ref
from ..world.sampler import booked_on


def _base_values(claim: Claim, intent: str = "other") -> dict:
    return {"claim_type": ref.LINES[claim.lob].claim_type, "intent": intent}


def _items_table(d: Doc, heading: str, items: list[LineItem]) -> int:
    table = d.section(heading, kind="table")
    for item in items:
        table.blocks.append(kv(item.description, money(item.amount_cents), indent="  ", hint="money"))
    return sum(i.amount_cents for i in items)


def police_report(claim: Claim, attachment: Attachment) -> tuple[Doc, DocumentLabel] | None:
    line_ = ref.LINES[claim.lob]
    peril = line_.peril(claim.loss.peril)
    det = claim.details
    party = claim.claimant
    d = Doc("police_report", "form", title="Police Incident Report")
    d.issuer = det["police_department"]
    d.line(det["police_department"], role="letterhead")
    d.line("Records Division", role="letterhead_sub")
    d.line("INCIDENT REPORT", role="title")
    d.blank()
    d.kv("Report Number", attachment.reference or "")
    d.kv("Date of Incident", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Incident Type", peril.label)
    d.kv("Location", claim.loss.location, hint="wide")
    reporting = F("insured_party", party.name) if party == claim.insured else party.name
    d.kv("Reporting Party", reporting)
    d.kv("Address", party.address, hint="wide")
    d.kv("Phone", party.phone)
    if "vehicle" in det and claim.lob == "auto":
        d.kv("Vehicle", det["vehicle"])
    d.section("Narrative:").blocks.append(line(F("damages_description", claim.loss.description)))
    d.blank()
    d.kv("Reporting Officer", det["officer"])
    d.line("This report records the statements made to the officer. It is not a finding of fault.", role="note")
    d.entities = {"report_number": attachment.reference, "department": det["police_department"],
                  "officer": det["officer"]}

    values = _base_values(claim) | {
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "damages_description": claim.loss.description,
        "subject_matter": f"Police report of a {peril.label.lower()} incident on {claim.loss.date_of_loss.isoformat()}.",
        "keywords": [det["police_department"], peril.label, "Incident Report"],
    }
    if party == claim.insured:
        values["insured_party"] = party.name
    return d, label_document(d, claim, "police_report", values)


def medical_bill(claim: Claim, attachment: Attachment) -> tuple[Doc, DocumentLabel] | None:
    items = [i for i in claim.line_items if i.description in ref.MEDICAL_ITEMS]
    det = claim.details
    patient = claim.claimant
    workers_comp = claim.lob == "workers_comp"
    d = Doc("medical_bill", "form", title="Itemized Medical Statement")
    d.issuer = det["medical_provider"]
    d.line(det["medical_provider"], role="letterhead")
    d.line("Patient Financial Services", role="letterhead_sub")
    d.line("ITEMIZED STATEMENT", role="title")
    d.blank()
    d.kv("Account Number", det["provider_account"])
    d.kv("Statement Date", claim.date_filed.isoformat())
    d.kv("Patient", patient.name)
    d.kv("Patient Address", patient.address, hint="wide")
    d.kv("Date of Injury", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Bill To", F("insurer", claim.policy.carrier))
    if workers_comp:
        d.kv("Employer", F("insured_party", claim.insured.name))
        d.kv("Claim Number", F("claim_number", claim.claim_number))
    d.blank()
    if items:
        total = _items_table(d, "Services:", items)
    else:  # nothing claimed for treatment: the patient's own health plan paid, so nothing is owed here
        d.section("Services:", kind="table").blocks.append(
            kv("Injury evaluation visit", "Paid by patient's health plan; no charge", indent="  "))
        total = 0
    d.kv("Total Charges", money(total), hint="total")
    d.line("Please include the account number with any payment.", role="note")
    d.entities = {"provider": det["medical_provider"], "account_number": det["provider_account"],
                  "service_lines": [{"description": i.description, "amount": i.amount_cents / 100} for i in items]}

    values = _base_values(claim) | {
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "insurer": claim.policy.carrier,
        "subject_matter": f"Itemised medical charges for treatment of {patient.name} after the injury of {claim.loss.date_of_loss.isoformat()}.",
        "keywords": [det["medical_provider"], "Itemized Statement", claim.policy.carrier],
    }
    if workers_comp:
        values |= {"insured_party": claim.insured.name, "claim_number": claim.claim_number}
    return d, label_document(d, claim, "medical_bill", values)


def _estimate(claim: Claim, kind: str, issuer: str, title: str) -> tuple[Doc, DocumentLabel]:
    det = claim.details
    peril = ref.LINES[claim.lob].peril(claim.loss.peril)
    d = Doc(kind, "form", title=title.title())
    d.issuer = issuer
    d.line(issuer, role="letterhead")
    d.line(title, role="title")
    d.blank()
    d.kv("Estimate Number", det["estimate_number"])
    d.kv("Estimate Date", claim.date_filed.isoformat())
    d.kv("Customer", F("insured_party", claim.insured.name))
    d.kv("Customer Phone", claim.insured.phone)
    if claim.lob == "auto":
        d.kv("Vehicle", det["vehicle"])
    else:
        d.kv("Property", claim.insured.address, hint="wide")
    d.kv("Insurance Company", F("insurer", claim.policy.carrier))
    d.kv("Date of Loss", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.blank()
    total = _items_table(d, "Estimated Repairs:", claim.line_items)
    d.kv("Estimate Total", money(total), hint="total")
    d.line("Prices are valid for 30 days. Hidden damage found during repair is estimated separately.", role="note")
    d.entities = {"issuer": issuer, "estimate_number": det["estimate_number"], "total": total / 100}

    values = _base_values(claim) | {
        "insured_party": claim.insured.name,
        "insurer": claim.policy.carrier,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "subject_matter": f"Estimate to repair {peril.label.lower()} damage for {claim.insured.name}.",
        "keywords": [issuer, title.title(), claim.policy.carrier],
    }
    return d, label_document(d, claim, kind, values)


def repair_estimate(claim: Claim, attachment: Attachment) -> tuple[Doc, DocumentLabel] | None:
    return _estimate(claim, "repair_estimate", claim.details["repair_shop"], "REPAIR ESTIMATE")


def contractor_estimate(claim: Claim, attachment: Attachment) -> tuple[Doc, DocumentLabel] | None:
    return _estimate(claim, "contractor_estimate", claim.details["contractor"], "CONTRACTOR ESTIMATE")


def receipts(claim: Claim, attachment: Attachment) -> tuple[Doc, DocumentLabel] | None:
    det = claim.details
    customer = claim.claimant
    d = Doc("receipts", "form", title="Receipts")
    d.issuer = det["vendor"]
    d.line(det["vendor"], role="letterhead")
    d.line("PAYMENT RECEIPT", role="title")
    d.blank()
    d.kv("Receipt Number", det["invoice_number"])
    # Prepaid trip costs are paid when the policy is bought. A return ticket, replacement
    # essentials or lost contents are paid after the loss, by the time the claim is filed.
    # Repairs on other lines are paid once done, also by the filing date.
    prepaid_travel = claim.lob == "travel" and claim.loss.peril not in {"lost_baggage", "trip_interruption"}
    paid = booked_on(claim) if prepaid_travel else claim.date_filed
    d.kv("Date Paid", paid.isoformat())
    customer_run = F("insured_party", customer.name) if customer == claim.insured else customer.name
    d.kv("Received From", customer_run)
    d.blank()
    total = _items_table(d, "Items Paid:", claim.line_items)
    d.kv("Total Paid", money(total), hint="total")
    d.line("Thank you for your payment.", role="note")
    d.entities = {"vendor": det["vendor"], "receipt_number": det["invoice_number"], "total": total / 100}

    values = _base_values(claim) | {
        "subject_matter": f"Receipt for amounts paid by {customer.name}.",
        "keywords": [det["vendor"], "Payment Receipt"],
    }
    if customer == claim.insured:
        values["insured_party"] = customer.name
    return d, label_document(d, claim, "receipts", values)


#: The phase 3 core set. ``icm.templates.library.ALL`` adds the rest of the library.
TEMPLATES: dict[str, Callable[[Claim, Attachment], tuple[Doc, DocumentLabel] | None]] = {
    "police_report": police_report,
    "medical_bill": medical_bill,
    "repair_estimate": repair_estimate,
    "contractor_estimate": contractor_estimate,
    "receipts": receipts,
}
