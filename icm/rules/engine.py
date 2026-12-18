"""Adjudication rules: a claim world in, a determination with reason codes out.

Nothing here is random. The outcome label of every claim is whatever these
rules derive, which is why a document's determination can be trusted as truth.
"""

from __future__ import annotations

from pydantic import BaseModel

from ..schema.world import Claim

FRAUD_NEW_POLICY_DAYS, FRAUD_NEW_POLICY_POINTS = 30, 25
FRAUD_SLOW_REPORT_DAYS, FRAUD_SLOW_REPORT_POINTS = 14, 20
FRAUD_NEAR_LIMIT_RATIO, FRAUD_NEAR_LIMIT_POINTS = 0.90, 20
FRAUD_REPEAT_CLAIMS, FRAUD_REPEAT_POINTS = 3, 25
FRAUD_REFER_THRESHOLD = 50


class Check(BaseModel):
    code: str
    question: str
    passed: bool
    reason: str | None = None


class Decision(BaseModel):
    determination: str
    reasons: list[str]
    covered_cents: int
    payable_cents: int
    fraud_score: int
    checks: list[Check]


def fraud_score(claim: Claim) -> int:
    p, loss = claim.policy, claim.loss
    score = 0
    if 0 <= (loss.date_of_loss - p.effective).days <= FRAUD_NEW_POLICY_DAYS:
        score += FRAUD_NEW_POLICY_POINTS
    if (claim.date_filed - loss.date_of_loss).days > FRAUD_SLOW_REPORT_DAYS:
        score += FRAUD_SLOW_REPORT_POINTS
    if claim.claimed_cents >= FRAUD_NEAR_LIMIT_RATIO * p.coverage.limit_cents:
        score += FRAUD_NEAR_LIMIT_POINTS
    if claim.prior_claims_12m >= FRAUD_REPEAT_CLAIMS:
        score += FRAUD_REPEAT_POINTS
    return score


def decide(claim: Claim) -> Decision:
    p, cov, loss = claim.policy, claim.policy.coverage, claim.loss
    checks: list[Check] = []

    def check(code: str, question: str, failed_reason: str | None) -> None:
        checks.append(Check(code=code, question=question, passed=failed_reason is None, reason=failed_reason))

    # 1. Coverage checks: any failure denies the claim.
    period = None
    if loss.date_of_loss < p.effective:
        period = "R_LOSS_BEFORE_INCEPTION"
    elif loss.date_of_loss > p.expiration:
        period = "R_LOSS_AFTER_EXPIRATION"
    check("C01", "Did the loss occur within the policy period?", period)
    check("C02", "Was the policy in force on the date of loss?",
          "R_POLICY_NOT_IN_FORCE" if p.cancelled_on is not None and loss.date_of_loss > p.cancelled_on else None)
    check("C03", "Is this the first submission of this loss?", "R_DUPLICATE" if claim.duplicate_of else None)
    check("C04", "Is the cause of loss covered?",
          "R_EXCLUSION" if loss.peril in cov.excluded_perils or loss.peril not in cov.covered_perils else None)
    check("C05", "Was notice given in time?",
          "R_LATE_NOTICE" if (claim.date_filed - loss.date_of_loss).days > p.notice_limit_days else None)
    denials = [c.reason for c in checks if c.reason]

    score = fraud_score(claim)
    covered = sum(i.amount_cents for i in claim.line_items if i.covered)
    if denials:
        return Decision(determination="denied", reasons=denials, covered_cents=0, payable_cents=0,
                        fraud_score=score, checks=checks)

    # 2. Open items: the claim cannot be decided yet.
    check("C06", "Are all required documents received?",
          "R_DOCS_MISSING" if any(a.required and not a.received for a in claim.attachments) else None)
    check("C07", "Is the claim clear of investigation referral?",
          "R_SIU_REFERRAL" if score >= FRAUD_REFER_THRESHOLD else None)
    holds = [c.reason for c in checks[5:] if c.reason]
    if holds:
        return Decision(determination="pending", reasons=holds, covered_cents=0, payable_cents=0,
                        fraud_score=score, checks=checks)

    # 3. Amounts.
    check("C08", "Is every claimed item covered?",
          "R_ITEM_NOT_COVERED" if covered < claim.claimed_cents else None)
    check("C09", "Is the covered amount within the limit?",
          "R_OVER_LIMIT" if covered > cov.limit_cents else None)
    capped = min(covered, cov.limit_cents)
    payable = max(0, capped - cov.deductible_cents)
    check("C10", "Does the covered amount exceed the deductible?", "R_BELOW_DEDUCTIBLE" if payable == 0 else None)
    reasons = [c.reason for c in checks[7:] if c.reason]
    if payable == 0:
        determination, reasons = "denied", ["R_BELOW_DEDUCTIBLE"]
    elif reasons:
        determination = "partial"
    else:
        determination, reasons = "approved", ["R_OK"]
    return Decision(determination=determination, reasons=reasons, covered_cents=capped, payable_cents=payable,
                    fraud_score=score, checks=checks)
