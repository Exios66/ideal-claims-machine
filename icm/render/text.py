"""Clean-text documents (quality grade T0) with labels recorded as the text is written.

The builder is the only way text is produced, and it records the character
span of every labeled value as it appends it. A label therefore cannot drift
from the page: both come from the same call.

These two templates exist to exercise the schema, export and audit end to end.
The layout engine that renders PDFs, page images and the full template library
is phase 3.
"""

from __future__ import annotations

from ..rules.engine import Decision
from ..schema import contract
from ..schema.labels import DocumentLabel, FieldLabel
from ..schema.world import Claim
from ..world import reference as ref


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


class TextBuilder:
    def __init__(self) -> None:
        self._parts: list[str] = []
        self._length = 0
        self.spans: dict[str, list[tuple[int, int]]] = {}
        self.printed: dict[str, list[str]] = {}

    def add(self, text: str) -> "TextBuilder":
        self._parts.append(text)
        self._length += len(text)
        return self

    def field(self, name: str, text: str) -> "TextBuilder":
        """Append ``text`` and record it as a printed occurrence of field ``name``."""
        self.spans.setdefault(name, []).append((self._length, self._length + len(text)))
        self.printed.setdefault(name, []).append(text)
        return self.add(text)

    @property
    def length(self) -> int:
        return self._length

    def span_from(self, name: str, start: int) -> "TextBuilder":
        """Record everything appended since ``start`` as a printed occurrence of field ``name``."""
        self.spans.setdefault(name, []).append((start, self._length))
        self.printed.setdefault(name, []).append(self.text()[start:])
        return self

    def line(self, text: str = "") -> "TextBuilder":
        return self.add(text + "\n")

    def text(self) -> str:
        return "".join(self._parts)


def _label(builder: TextBuilder, claim: Claim, doc_kind: str, role: str, values: dict) -> DocumentLabel:
    fields: dict[str, FieldLabel] = {}
    for name in contract.FIELD_TYPES:
        value = values.get(name)
        empty = value is None or value == []
        fields[name] = FieldLabel(
            value=[] if empty and name in contract.LIST_FIELDS else value,
            presence="schema_documented_absence" if empty else "populated",
            status="absent" if empty else "clear",
            spans=builder.spans.get(name, []),
            as_printed=builder.printed.get(name, []),
        )
    return DocumentLabel(claim_id=claim.claim_id, doc_kind=doc_kind, group_role=role, doc_text=builder.text(), fields=fields)


def _reference_block(b: TextBuilder, claim: Claim) -> None:
    b.add("Claim Number: ").field("claim_number", claim.claim_number).line()
    b.add("Policy Number: ").field("policy_number", claim.policy.number).line()
    b.add("Insured: ").field("insured_party", claim.insured.name).line()
    b.add("Date of Loss: ").field("date_of_loss", claim.loss.date_of_loss.isoformat()).line()


def loss_notice(claim: Claim) -> DocumentLabel:
    line = ref.LINES[claim.lob]
    peril = line.peril(claim.loss.peril)
    b = TextBuilder()
    b.field("insurer", claim.policy.carrier).line()
    b.line(f"NOTICE OF LOSS - {line.title.upper()}")
    b.line()
    _reference_block(b, claim)
    b.add("Date Reported: ").field("date_filed", claim.date_filed.isoformat()).line()
    b.line(f"Policy Period: {claim.policy.effective.isoformat()} to {claim.policy.expiration.isoformat()}")
    b.line(f"Agency: {claim.policy.agency}")
    b.line()
    b.line(f"Insured Address: {claim.insured.address}")
    b.line(f"Insured Phone: {claim.insured.phone}")
    b.line(f"Insured Email: {claim.insured.email}")
    if claim.claimant_relationship == "third_party":
        b.line(f"Claimant: {claim.claimant.name}")
        b.line(f"Claimant Address: {claim.claimant.address}")
        b.line(f"Claimant Phone: {claim.claimant.phone}")
    b.line()
    b.line(f"Location of Loss: {claim.loss.location}")
    b.line(f"Cause of Loss: {peril.label}")
    if claim.loss.authority_report_number:
        b.line(f"Report Number: {claim.loss.authority_report_number}")
    b.line("Description of Loss:")
    b.field("damages_description", claim.loss.description).line()
    b.line()
    b.line("Amounts Claimed:")
    for item in claim.line_items:
        b.line(f"  {item.description}: {money(item.amount_cents)}")
    b.add("Total Amount Claimed: ").field("claimed_amount", money(claim.claimed_cents)).line()
    b.line()
    received = [a for a in claim.attachments if a.received]
    b.line("Documents Submitted:")
    documents = []
    for a in received:
        text = ref.ATTACHMENT_LABELS[a.kind] + (f" {a.reference}" if a.reference else "")
        b.add("  - ").field("supporting_documents", text).line()
        documents.append(text)
    b.line()
    b.line("I declare that the information given in this notice is true and complete.")
    b.line(f"Signed: {claim.claimant.name}    Date: {claim.date_filed.isoformat()}")

    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "damages_description": claim.loss.description,
        # A notice of loss states no determination, so it carries none: the label is what the
        # document says, not the claim's state when it was filed.
        "supporting_documents": documents,
        "intent": "claim_filing",
        "subject_matter": f"Notice of a {peril.label.lower()} loss under {line.title.lower()} policy {claim.policy.number}.",
        "keywords": [line.title, peril.label, claim.policy.carrier, "Notice of Loss", claim.claim_number],
    }
    return _label(b, claim, "loss_notice", "claim_form", values)


def _checklist_line(code: str, peril_label: str, facts: dict) -> str | None:
    """A checklist entry the letter also prints, or nothing when the page does not evidence it."""
    if code == "R_EXCLUSION":
        return f"Exclusions Cited: {peril_label}"
    if code == "R_LATE_NOTICE":
        return f"Timely Notice: reported {facts['delay']} days after the loss"
    if code == "R_BELOW_DEDUCTIBLE":
        return f"Deductible: {facts['deductible']}"
    return None


def determination_letter(claim: Claim, decision: Decision) -> DocumentLabel:
    line = ref.LINES[claim.lob]
    peril = line.peril(claim.loss.peril)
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

    b = TextBuilder()
    b.field("insurer", claim.policy.carrier).line()
    b.line("Claims Department")
    b.line()
    b.line(f"Date: {claim.decision_date.isoformat()}")
    b.line(claim.insured.name)
    b.line(claim.insured.address)
    b.line()
    b.line("RE: CLAIM DETERMINATION")
    _reference_block(b, claim)
    b.add("Date Reported: ").field("date_filed", claim.date_filed.isoformat()).line()
    b.line()
    b.line(f"Dear {claim.insured.name},")
    b.line()
    b.line(f"We have reviewed the {line.title.lower()} claim reported for the following loss:")
    b.field("damages_description", claim.loss.description).line()
    b.line()
    # The whole line is the first checklist entry; the title alone is the determination.
    start = b.length
    b.add("Coverage Determination: ").field("coverage_determination", title).span_from("claim_checklist", start).line()
    b.add("Amount Claimed: ").field("claimed_amount", money(claim.claimed_cents)).line()

    checklist = [f"Coverage Determination: {title}"]
    reasons: list[str] = []
    documents: list[str] = []
    if decision.determination in ("approved", "partial"):
        # The checklist entry is the line itself, so the label quotes the page.
        limit = f"Policy Limits: {money(cov.limit_cents)}"
        deductible = f"Deductible: {money(cov.deductible_cents)}"
        b.field("claim_checklist", limit).line()
        b.field("claim_checklist", deductible).line()
        b.line(f"Amount Payable: {money(decision.payable_cents)}")
        checklist += [limit, deductible]
    if decision.determination in ("denied", "partial"):
        b.line()
        b.line("Reasons:")
        for code in decision.reasons:
            sentence = ref.REASONS[code][1].format(**facts)
            b.add("  - ").field("denial_reasons", sentence).line()
            reasons.append(sentence)
            extra = _checklist_line(code, peril.label, facts)
            if extra:
                b.field("claim_checklist", extra).line()
                checklist.append(extra)
    if decision.determination == "pending":
        b.line()
        if "R_DOCS_MISSING" in decision.reasons:
            b.line("We cannot complete our review until we receive the following:")
            for a in claim.attachments:
                if a.required and not a.received:
                    text = ref.ATTACHMENT_LABELS[a.kind]
                    b.add("  - ").field("supporting_documents", text).line()
                    documents.append(text)
            if documents:
                outstanding = f"Proof Of Loss: outstanding - {', '.join(documents)}"
                b.field("claim_checklist", outstanding).line()
                checklist.append(outstanding)
        if "R_SIU_REFERRAL" in decision.reasons:
            b.line("This claim has been referred for further review. An investigator may contact you for a statement.")
    b.line()
    b.line("If you have questions about this determination, contact the undersigned.")
    b.line()
    b.line("Sincerely,")
    b.field("adjuster", claim.adjuster).line()
    b.line("Claims Adjuster")

    values = _common_values(claim) | {
        "date_filed": claim.date_filed.isoformat(),
        "adjuster": claim.adjuster,
        "damages_description": claim.loss.description,
        "coverage_determination": decision.determination,
        "denial_reasons": reasons,
        "supporting_documents": documents,
        "intent": "coverage_determination",
        "subject_matter": f"Coverage determination ({title.lower()}) on {line.title.lower()} claim {claim.claim_number} for a {peril.label.lower()} loss.",
        "keywords": [line.title, peril.label, claim.policy.carrier, "Claim Determination", title, claim.claim_number],
        "claim_checklist": checklist,
    }
    return _label(b, claim, "determination_letter", "determination_letter", values)


def _common_values(claim: Claim) -> dict:
    return {
        "claim_number": claim.claim_number,
        "policy_number": claim.policy.number,
        "insurer": claim.policy.carrier,
        "insured_party": claim.insured.name,
        "claim_type": claim.lob,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "claimed_amount": claim.claimed_cents / 100,
    }
