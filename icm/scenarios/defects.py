"""Defect injectors: each turns a clean claim into one with a known, registered problem.

A defect changes the claim *world* (what is true), so the rules derive a
different outcome. Document-level noise, which changes how well a document
conveys the truth, is a separate layer (design section 9).
"""

from __future__ import annotations

import random
from collections.abc import Callable
from datetime import timedelta

from ..schema.world import Claim, Defect, LineItem
from ..world import reference as ref
from ..world.sampler import (
    assign_report_number,
    build_attachments,
    build_items,
    is_contents,
    optional_kinds,
    place_of_death,
    settle,
)

Injector = Callable[[Claim, random.Random], tuple[list[str], str]]


POLICY_PERIOD = ["policy.effective", "policy.expiration"]


def _shift_policy(claim: Claim, effective) -> list[str]:
    """Move the policy period; returns the paths it changed, for the defect record."""
    claim.policy.effective = effective
    claim.policy.expiration = effective + timedelta(days=365)
    return list(POLICY_PERIOD)


def _not_a_new_policy(claim: Claim) -> list[str]:
    """Keep an amount defect from also tripping the investigation referral."""
    if (claim.loss.date_of_loss - claim.policy.effective).days <= 30:
        return _shift_policy(claim, claim.loss.date_of_loss - timedelta(days=40))
    return []


def loss_before_inception(claim: Claim, rng: random.Random):
    touched = _shift_policy(claim, claim.loss.date_of_loss + timedelta(days=rng.randint(1, 30)))
    return touched, "Policy period moved to start after the date of loss."


def loss_after_expiration(claim: Claim, rng: random.Random):
    expiration = claim.loss.date_of_loss - timedelta(days=rng.randint(1, 30))
    touched = _shift_policy(claim, expiration - timedelta(days=365))
    return touched, "Policy period moved to end before the date of loss."


def policy_cancelled_before_loss(claim: Claim, rng: random.Random):
    gap = (claim.loss.date_of_loss - claim.policy.effective).days  # >= 1 for a clean claim
    claim.policy.cancelled_on = claim.loss.date_of_loss - timedelta(days=rng.randint(1, min(20, gap)))
    claim.policy.cancel_reason = rng.choice(("non-payment of premium", "the insured's written request"))
    return ["policy.cancelled_on", "policy.cancel_reason"], "Policy cancelled before the date of loss."


def duplicate_claim(claim: Claim, rng: random.Random):
    # Every carrier pattern ends in the serial: change its last four digits only, never the year.
    head, tail = claim.claim_number[:-4], claim.claim_number[-4:]
    claim.duplicate_of = head + f"{(int(tail) + rng.randint(1, 900)) % 10000:04d}"
    return ["duplicate_of"], "Same loss already handled under an earlier claim number."


def excluded_peril(claim: Claim, rng: random.Random):
    line = ref.LINES[claim.lob]
    peril = rng.choice(line.excluded)
    cov = claim.policy.coverage
    claim.loss.peril = peril.key
    claim.loss.description = rng.choice(peril.descriptions)
    claim.line_items = build_items(rng, peril, cov.limit_cents, cov.deductible_cents)
    # The documents a loss needs follow its peril: rebuild them, and the authority report number.
    # Optional documents the claimant sent stay, as long as they still belong to the new peril.
    keep = {kind for kind, _ in optional_kinds(claim.lob, peril.key)}
    optional = [a for a in claim.attachments if not a.required and a.kind in keep]
    claim.attachments = build_attachments(rng, line, peril) + optional
    claim.loss.authority_report_number = assign_report_number(rng, claim.attachments, claim.loss.date_of_loss)
    touched = ["loss.peril", "loss.description", "line_items", "attachments", "loss.authority_report_number"]
    if claim.lob == "life":  # the place of death follows the new circumstances
        claim.loss.location = place_of_death(claim.loss.description, claim.insured.address, claim.index)
        touched.append("loss.location")
    return touched, f"Cause of loss changed to an excluded peril ({peril.key})."


def late_notice(claim: Claim, rng: random.Random):
    delay = claim.policy.notice_limit_days + rng.randint(1, 60)
    claim.loss.date_of_loss = claim.date_filed - timedelta(days=delay)
    touched = ["loss.date_of_loss"]
    if claim.loss.date_of_loss - timedelta(days=40) < claim.policy.effective:
        touched += _shift_policy(claim, claim.loss.date_of_loss - timedelta(days=40))
    return touched, f"Loss reported {delay} days after it occurred."


def missing_required_document(claim: Claim, rng: random.Random):
    missing = rng.choice([a for a in claim.attachments if a.required and a.kind != "claim_form"])
    missing.received = False
    return [f"attachments.{missing.kind}"], f"Required document not received: {missing.kind}."


def fraud_indicators(claim: Claim, rng: random.Random):
    claim.prior_claims_12m = rng.randint(3, 5)
    touched = _shift_policy(claim, claim.loss.date_of_loss - timedelta(days=rng.randint(1, 30)))
    return ["prior_claims_12m", *touched], "Repeat claimant with a loss shortly after policy inception."


def over_limit(claim: Claim, rng: random.Random):
    target = int(claim.policy.coverage.limit_cents * rng.uniform(1.1, 1.6))
    total = claim.claimed_cents
    for item in claim.line_items:
        item.amount_cents = item.amount_cents * target // total
    claim.line_items[0].amount_cents += target - claim.claimed_cents
    return ["line_items", *_not_a_new_policy(claim)], "Claimed amount raised above the policy limit."


def item_not_covered(claim: Claim, rng: random.Random):
    line = ref.LINES[claim.lob]
    amount = rng.randint(15000, max(20000, claim.claimed_cents // 4))
    claim.line_items.append(LineItem(description=rng.choice(line.non_covered_items), amount_cents=amount, covered=False))
    return ["line_items", *_not_a_new_policy(claim)], "A claimed item is not covered by the policy."


def below_deductible(claim: Claim, rng: random.Random):
    # The one item kept: lost contents when the claim lists them in an inventory, so it still has articles.
    first = next((i for i in claim.line_items if is_contents(i.description)), claim.line_items[0]) \
        if any(a.kind == "contents_inventory" for a in claim.attachments) else claim.line_items[0]
    deductible = claim.policy.coverage.deductible_cents
    first.amount_cents = rng.randint(deductible * 4 // 10, deductible)
    claim.line_items = [first]
    return ["line_items"], "Covered amount does not exceed the deductible."


#: kind -> (injector, reason the rules must derive, determination)
REGISTRY: dict[str, tuple[Injector, str]] = {
    "loss_before_inception": (loss_before_inception, "R_LOSS_BEFORE_INCEPTION"),
    "loss_after_expiration": (loss_after_expiration, "R_LOSS_AFTER_EXPIRATION"),
    "policy_cancelled_before_loss": (policy_cancelled_before_loss, "R_POLICY_NOT_IN_FORCE"),
    "duplicate_claim": (duplicate_claim, "R_DUPLICATE"),
    "excluded_peril": (excluded_peril, "R_EXCLUSION"),
    "late_notice": (late_notice, "R_LATE_NOTICE"),
    "missing_required_document": (missing_required_document, "R_DOCS_MISSING"),
    "fraud_indicators": (fraud_indicators, "R_SIU_REFERRAL"),
    "over_limit": (over_limit, "R_OVER_LIMIT"),
    "item_not_covered": (item_not_covered, "R_ITEM_NOT_COVERED"),
    "below_deductible": (below_deductible, "R_BELOW_DEDUCTIBLE"),
}


#: The smallest deductible a below-deductible defect can fall under.
MIN_DEDUCTIBLE_CENTS = 2000


def applicable(claim: Claim) -> list[str]:
    """Defect kinds that can be applied to this claim."""
    if ref.LINES[claim.lob].cms_table:  # a Medicare record is always approved: no defect applies
        return []
    kinds = list(REGISTRY)
    if claim.policy.coverage.deductible_cents < MIN_DEDUCTIBLE_CENTS:
        kinds.remove("below_deductible")
    return kinds


def inject(claim: Claim, kind: str, rng: random.Random) -> Defect:
    injector, reason = REGISTRY[kind]
    touched, description = injector(claim, rng)
    settle(claim)  # the facts that follow from the loss follow its new date and cause
    return Defect(
        defect_id=f"{claim.claim_id}-D1", claim_id=claim.claim_id, kind=kind, expected_reason=reason,
        expected_determination=ref.REASONS[reason][0], touched=touched, description=description,
    )
