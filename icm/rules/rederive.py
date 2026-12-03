"""Independent re-derivation of the claim outcome.

Written separately from ``engine.py`` and against the serialised world (plain
JSON), not the models, so a mistake in one is unlikely to be repeated in the
other. The audit requires the two to agree on every claim.
"""

from __future__ import annotations

from datetime import date
from typing import Any


def _d(value: str) -> date:
    return date.fromisoformat(value)


def rederive(world: dict[str, Any]) -> dict[str, Any]:
    pol, cov, loss = world["policy"], world["policy"]["coverage"], world["loss"]
    lost, filed, start, end = _d(loss["date_of_loss"]), _d(world["date_filed"]), _d(pol["effective"]), _d(pol["expiration"])
    claimed = sum(i["amount_cents"] for i in world["line_items"])
    covered = sum(i["amount_cents"] for i in world["line_items"] if i["covered"])

    deny = {
        "R_LOSS_BEFORE_INCEPTION": lost < start,
        "R_LOSS_AFTER_EXPIRATION": lost > end,
        "R_POLICY_NOT_IN_FORCE": bool(pol["cancelled_on"]) and _d(pol["cancelled_on"]) < lost,
        "R_DUPLICATE": bool(world["duplicate_of"]),
        "R_EXCLUSION": loss["peril"] not in set(cov["covered_perils"]) - set(cov["excluded_perils"]),
        "R_LATE_NOTICE": (filed - lost).days > pol["notice_limit_days"],
    }
    points = (
        25 * (0 <= (lost - start).days <= 30)
        + 20 * ((filed - lost).days > 14)
        + 20 * (claimed * 10 >= cov["limit_cents"] * 9)
        + 25 * (world["prior_claims_12m"] >= 3)
    )
    hold = {
        "R_DOCS_MISSING": any(a["required"] and not a["received"] for a in world["attachments"]),
        "R_SIU_REFERRAL": points >= 50,
    }
    within_limit = min(covered, cov["limit_cents"])
    payable = max(within_limit - cov["deductible_cents"], 0)

    if any(deny.values()):
        return _result("denied", deny, 0)
    if any(hold.values()):
        return _result("pending", hold, 0)
    if payable == 0:
        return {"determination": "denied", "reasons": ["R_BELOW_DEDUCTIBLE"], "payable_cents": 0}
    partial = {"R_ITEM_NOT_COVERED": covered != claimed, "R_OVER_LIMIT": covered > cov["limit_cents"]}
    if any(partial.values()):
        return _result("partial", partial, payable)
    return {"determination": "approved", "reasons": ["R_OK"], "payable_cents": payable}


def _result(determination: str, flags: dict[str, bool], payable: int) -> dict[str, Any]:
    return {"determination": determination, "reasons": sorted(k for k, v in flags.items() if v), "payable_cents": payable}
