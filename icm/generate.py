"""The generation pipeline: config in, claims with documents and labels out."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from .config import GenConfig
from .render.layout import Doc
from .rng import substream
from .rules.engine import Decision, decide
from .rules.rederive import rederive
from .scenarios import defects
from .templates import core as templates
from .schema.labels import DocumentLabel
from .schema.world import Claim, Defect
from .world.sampler import sample_claim


@dataclass
class GeneratedClaim:
    claim: Claim
    decision: Decision
    defect: Defect | None
    documents: list[DocumentLabel]
    #: The layout each document was rendered from, in the same order as ``documents``.
    layouts: list[Doc]


MAX_REDRAWS = 50


def _selectable(cfg: GenConfig, claim: Claim) -> list[str]:
    return [k for k in defects.applicable(claim) if not cfg.defect_weights or cfg.defect_weights.get(k, 0) > 0]


def generate_claim(cfg: GenConfig, index: int) -> GeneratedClaim:
    """Generate claim ``index``. Depends only on the config and the index."""
    plan = substream(cfg.seed, "plan", index)
    lobs = sorted(cfg.lob_weights)
    lob = plan.choices(lobs, weights=[cfg.lob_weights[k] for k in lobs])[0]
    claim = sample_claim(substream(cfg.seed, "claim", index), index, lob, cfg.as_of_date)

    defect = None
    if plan.random() < cfg.defect_rate:
        kinds = _selectable(cfg, claim)
        # A claim no selected defect applies to (a below-deductible defect on a zero-deductible
        # policy) is redrawn, so the configured defect rate is met rather than silently missed.
        # Check after every draw, including the last: the redraw that finally fits must be kept.
        attempt = 0
        while not kinds and attempt < MAX_REDRAWS:
            attempt += 1
            claim = sample_claim(substream(cfg.seed, "claim", index, attempt), index, lob, cfg.as_of_date)
            kinds = _selectable(cfg, claim)
        if not kinds:
            raise ValueError(f"claim {index}: none of the selected defect kinds applies to a {lob} claim "
                             f"in {MAX_REDRAWS} draws; check defect_weights")
        weights = [cfg.defect_weights.get(k, 1.0) for k in kinds]
        defect = defects.inject(claim, plan.choices(kinds, weights=weights)[0], substream(cfg.seed, "defect", index))

    decision = decide(claim)
    check = rederive(claim.model_dump(mode="json"))
    if (check["determination"], check["reasons"], check["payable_cents"]) != (
        decision.determination, sorted(decision.reasons), decision.payable_cents,
    ):
        raise AssertionError(f"{claim.claim_id}: rule engine and re-derivation disagree: {decision} vs {check}")
    if defect and decision.reasons != [defect.expected_reason]:
        raise AssertionError(f"{claim.claim_id}: defect {defect.kind} produced {decision.reasons}")
    if not defect and decision.determination != "approved":
        raise AssertionError(f"{claim.claim_id}: clean claim was not approved: {decision.reasons}")

    rendered = [templates.loss_notice(claim), templates.determination_letter(claim, decision)]
    return GeneratedClaim(claim=claim, decision=decision, defect=defect,
                          documents=[label for _, label in rendered], layouts=[doc for doc, _ in rendered])


def generate(cfg: GenConfig) -> Iterator[GeneratedClaim]:
    for index in range(cfg.n_claims):
        yield generate_claim(cfg, index)
