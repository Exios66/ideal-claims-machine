"""Layer B: the claim world. Everything a document is a view of.

Money is integer cents throughout so rule arithmetic is exact.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Party(_Model):
    name: str
    kind: str  # "person" | "business"
    address: str
    phone: str
    email: str


class Coverage(_Model):
    code: str
    name: str
    limit_cents: int
    deductible_cents: int
    covered_perils: list[str]
    excluded_perils: list[str]


class Policy(_Model):
    number: str
    lob: str
    carrier: str
    agency: str
    effective: date
    expiration: date
    cancelled_on: date | None = None
    cancel_reason: str | None = None
    notice_limit_days: int
    coverage: Coverage


class Loss(_Model):
    peril: str
    date_of_loss: date
    location: str
    description: str
    authority_report_number: str | None = None


class LineItem(_Model):
    description: str
    amount_cents: int
    covered: bool = True


class Attachment(_Model):
    """A document the claim calls for. Rendered as its own document from phase 3."""

    kind: str
    required: bool
    received: bool = True
    reference: str | None = None


class Claim(_Model):
    claim_id: str
    index: int
    claim_number: str
    lob: str
    policy: Policy
    insured: Party
    claimant: Party
    claimant_relationship: str  # "insured" | "third_party"
    adjuster: str
    loss: Loss
    line_items: list[LineItem]
    date_filed: date
    decision_date: date
    attachments: list[Attachment]
    prior_claims_12m: int = 0
    duplicate_of: str | None = None
    #: Line-specific Layer B facts the documents print (vehicle, employer details, beneficiary,
    #: trip, and the people and businesses behind each attachment). The rules never read them.
    details: dict[str, str] = {}

    @property
    def claimed_cents(self) -> int:
        return sum(item.amount_cents for item in self.line_items)


class Defect(_Model):
    """One registered departure from a clean claim, with the outcome the rules must derive."""

    defect_id: str
    claim_id: str
    kind: str
    expected_reason: str
    expected_determination: str
    touched: list[str]
    description: str
