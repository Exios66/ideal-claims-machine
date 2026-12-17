"""The generation pipeline: config in, claims with documents and labels out."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from .config import GenConfig
from .packet.plan import plan_claim_file
from .render.layout import Doc
from .rng import substream
from .rules.engine import Decision, decide
from .rules.rederive import rederive
from .scenarios import defects
from .schema.labels import DocumentLabel
from .schema.world import Claim, Defect
from .world import reference as ref
from .world.sampler import sample_claim


@dataclass
class GeneratedClaim:
    claim: Claim
    decision: Decision
    defect: Defect | None
    documents: list[DocumentLabel]
    #: The layout each document was rendered from, in the same order as ``documents``.
    layouts: list[Doc]
    #: Content noise written into each document (``icm.noise.content``), in the same order.
    content: list[dict] = field(default_factory=list)
    #: Per document: the file defect that touched it (``icm.scenarios.file_defects``), or ``{}``.
    file: list[dict] = field(default_factory=list)
    #: The claim file's defect, registered, or None.
    file_defect: dict | None = None


MAX_REDRAWS = 50


def _selectable(cfg: GenConfig, claim: Claim) -> list[str]:
    return [k for k in defects.applicable(claim) if not cfg.defect_weights or cfg.defect_weights.get(k, 0) > 0]


def generate_claim(cfg: GenConfig, index: int) -> GeneratedClaim:
    """Generate claim ``index``. Depends only on the config and the index."""
    plan = substream(cfg.seed, "plan", index)
    lobs = sorted(cfg.lob_weights)
    lob = plan.choices(lobs, weights=[cfg.lob_weights[k] for k in lobs])[0]
    claim = sample_claim(substream(cfg.seed, "claim", index), index, lob, cfg.as_of_date)
    is_cms = bool(ref.LINES[lob].cms_table)

    defect = None
    # The draw is made on every claim; a Medicare record is acted on by no defect, so the claims after
    # it on the plan stream (and in the run) are the ones they would be without it.
    drew_defect = plan.random() < cfg.defect_rate
    if drew_defect and not is_cms:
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

    rendered = plan_claim_file(claim, decision, substream(cfg.seed, "packet", index))
    documents, content = [], []
    for position, (doc, label) in enumerate(rendered):
        if cfg.content_noise_rate and not is_cms:
            from .noise import content as content_noise

            label, record = content_noise.apply(doc, label, substream(cfg.seed, "content-noise", index, position),
                                                cfg.content_noise_rate)
        else:
            record = {"fields": {}, "review_expected": False, "review_reason": ""}
        documents.append(label)
        content.append(record)
    layouts = [doc for doc, _ in rendered]
    flags: list[dict] = [{} for _ in documents]
    file_defect = None
    if cfg.file_defect_rate and not is_cms:
        from .scenarios import file_defects

        layouts, documents, content, flags, file_defect = file_defects.apply(
            cfg, claim, layouts, documents, content, substream(cfg.seed, "file-defect", index))
    return GeneratedClaim(claim=claim, decision=decision, defect=defect, documents=documents,
                          layouts=layouts, content=content, file=flags, file_defect=file_defect)


def generate(cfg: GenConfig) -> Iterator[GeneratedClaim]:
    for index in range(cfg.n_claims):
        yield generate_claim(cfg, index)
