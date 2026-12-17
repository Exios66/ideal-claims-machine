"""The Medicare record: one Medicare Summary Notice (Parts A and B) or Part D pharmacy statement.

The layout is our own. It prints the facts the dataset's CMS rows label (beneficiary, Medicare
number, claim number, dates, codes, what Medicare paid) and nothing of the government form's
design. The record is a notice of a decision already made: approved, nothing to fix, no adjuster.
"""

from __future__ import annotations

from ..render.layout import Doc, F, bullet, line
from ..render.text import _common_values, label_document, money
from ..schema.labels import DocumentLabel
from ..schema.world import Claim
from ..world import medical

_SERVICE_TEXT = dict(medical.HCPCS)
_SUBTITLE = {
    "carrier": "Part B: physician and supplier services",
    "outpatient": "Part B: outpatient facility services",
    "inpatient": "Part A: inpatient hospital stay",
}


def _title_case(name: str) -> str:
    last, first = name.split(", ")
    return f"{first.title()} {last.title()}"


def supporting(claim: Claim) -> list[str]:
    """The supporting-document items, in the order the dataset lists them."""
    d, table = claim.details, ref_table(claim)
    npis = [f"provider NPI {n}" for n in d.get("npis", "").split(",") if n]
    detail = f"HCPCS detail ({len(d['hcpcs'].split(','))} codes)" if "hcpcs" in d else ""
    if table == "carrier":
        return [*npis, detail]
    if table == "outpatient":
        return [f"facility provider {d['facility_id']}", *npis, detail]
    if table == "inpatient":
        return [f"facility provider {d['facility_id']}", *npis]
    return [f"NDC {d['ndc']}"]


def ref_table(claim: Claim) -> str:
    from ..world import reference as ref

    return ref.LINES[claim.lob].cms_table


def record(claim: Claim) -> tuple[Doc, DocumentLabel]:
    table, d = ref_table(claim), claim.details
    name, nice = claim.insured.name, _title_case(claim.insured.name)
    paid = money(claim.claimed_cents)
    first_paid = money(claim.line_items[0].amount_cents)
    icd9 = d["icd9"].split(",") if d["icd9"] else []
    codes = d["hcpcs"].split(",") if "hcpcs" in d else []
    pde = table == "pde"
    doc = Doc("part_d_statement" if pde else "medicare_summary_notice", "form",
              title="Medicare Part D Pharmacy Statement" if pde else "Medicare Summary Notice")
    doc.line(F("insurer", claim.policy.carrier), role="letterhead")
    doc.line(doc.title, role="title")
    if not pde:
        doc.line(_SUBTITLE[table], role="letterhead_sub")
    doc.blank()
    doc.line(f"Dear {nice},")
    doc.line("This notice tells you what Medicare approved and paid. It is not a bill.")
    doc.blank()
    doc.kv("Beneficiary", F("insured_party", name))
    doc.kv("Medicare Number", F("policy_number", claim.policy.number))
    doc.kv("Claim Number", F("claim_number", claim.claim_number))
    if table == "inpatient":
        doc.kv("Admission Date", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
        doc.kv("Discharge Date", F("date_filed", claim.date_filed.isoformat()))
    elif pde:
        doc.kv("Fill Date", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
        doc.kv("Date Processed", F("date_filed", claim.date_filed.isoformat()))
    else:
        doc.kv("Service From", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
        doc.kv("Service Through", F("date_filed", claim.date_filed.isoformat()))
    doc.blank()
    section = doc.section("Summary of this claim:")
    section.blocks.append(line(F("damages_description", claim.loss.description)))
    doc.blank()

    if table == "carrier":
        doc.line("This notice covers services of a physician or supplier under Part B.")
        lines = doc.section("Services approved:", kind="list")
        for item, code in zip(claim.line_items, codes):
            lines.blocks.append(bullet(f"HCPCS {code}  {_SERVICE_TEXT[code]}: paid {money(item.amount_cents)}"))
        doc.line(f"Primary diagnosis {icd9[0]}")
    elif table == "outpatient":
        doc.line("This notice covers outpatient services billed by a facility under Part B.")
        lines = doc.section("Services approved:", kind="list")
        for item in claim.line_items:
            lines.blocks.append(bullet(f"{item.description}: paid {money(item.amount_cents)}"))
        codes_section = doc.section("Procedure codes:", kind="list")
        for code in codes:
            codes_section.blocks.append(bullet(f"HCPCS {code}  {_SERVICE_TEXT[code]}"))
        doc.line(f"Primary diagnosis {icd9[0]}")
    elif table == "inpatient":
        doc.line(f"This notice covers an inpatient stay of {d['days']} covered days under Part A.")
        doc.line(f"MS-DRG {d['drg']} was assigned to the stay.")
        doc.line(f"Principal diagnoses (ICD-9): {', '.join(icd9)}")
    else:
        doc.line("This pharmacy statement lists one prescription fill under Medicare Part D.")
        doc.kv("Drug Product", f"NDC {d['ndc']}")
        doc.kv("Quantity", f"{float(d['quantity']):.1f} units")
        doc.kv("Days Supply", f"{d['days_supply']} days")
        doc.line("The coverage determination for this fill: approved.")
    doc.blank()
    doc.line(["Medicare approved this claim."], role="note")
    if table == "inpatient":
        doc.line(["Amount paid by Medicare: ", F("claimed_amount", paid)])
    elif table == "outpatient":
        doc.line([F("claimed_amount", paid), " paid by Medicare for this claim."])
    elif pde:
        doc.line(["Plan paid: ", F("claimed_amount", paid)])
    else:
        doc.line(["Totals: claim total paid ", F("claimed_amount", paid), "."])
    doc.blank()
    providers = doc.section("Provider and billing details:" if not pde else "Product details:", kind="list")
    documents = supporting(claim)
    for item in documents:
        providers.blocks.append(bullet(F("supporting_documents", item)))
    doc.blank()
    doc.line("Keep this notice with your records.", role="note")

    keywords = {
        "carrier": ["Medicare Summary Notice", "Part B", name, "approved", f"HCPCS {codes[0] if codes else ''}",
                    f"diagnosis {icd9[0] if icd9 else ''}", f"paid {first_paid}", f"claim total paid {paid}"],
        "outpatient": ["Medicare Summary Notice", "outpatient services", "Part B", "approved", f"{paid} paid", name,
                       f"HCPCS {codes[0] if codes else ''}", f"diagnosis {icd9[0] if icd9 else ''}"],
        "inpatient": ["Medicare Summary Notice", "inpatient stay", "Part A", nice, "approved", "paid by Medicare",
                      "diagnoses", f"MS-DRG {d.get('drg', '')}"],
        "pde": ["Medicare Part D", "pharmacy statement", "approved", nice, claim.policy.number,
                claim.loss.date_of_loss.isoformat(), paid, "coverage determination"],
    }[table]
    subject = {
        "carrier": f"Medicare Summary Notice for beneficiary {nice} showing approved physician/supplier claim for "
                   f"HCPCS {codes[0] if codes else ''} with diagnosis {icd9[0] if icd9 else ''}, paid {paid}.",
        "outpatient": f"This Medicare Summary Notice for {nice} shows the adjudication of an outpatient claim, with a "
                      f"coverage determination of approved and payment of {paid}.",
        "inpatient": f"Medicare Summary Notice for inpatient stay of beneficiary {nice}, claim period "
                     f"{claim.loss.date_of_loss.isoformat()} to {claim.date_filed.isoformat()}, with diagnoses and "
                     f"procedures, approved and paid {paid}.",
        "pde": f"Medicare Part D pharmacy statement for beneficiary {nice}, showing approved coverage for a "
               f"prescription fill on {claim.loss.date_of_loss.isoformat()}.",
    }[table]
    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "damages_description": claim.loss.description,
        "coverage_determination": "approved",
        "supporting_documents": documents,
        "intent": "claim_data_record",
        "subject_matter": subject,
        "keywords": keywords,
    }
    return doc, label_document(doc, claim, "claim_record", values)
