"""Generation config: every number that shapes a dataset, validated."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .scenarios.defects import REGISTRY
from .world.reference import LINES
from .world.sampler import MAX_CLAIMS


class GenConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_name: str = "ideal-claims"
    seed: int = 20261203
    as_of_date: date = date(2026, 12, 1)
    n_claims: int = Field(default=100, ge=1, le=MAX_CLAIMS)
    #: Relative weight of each line of business.
    lob_weights: dict[str, float] = {"auto": 1.0, "property": 1.0, "liability": 1.0}
    #: Share of claims that get one registered defect.
    defect_rate: float = Field(default=0.6, ge=0.0, le=1.0)
    #: Relative weight of each defect kind; empty means all kinds equally.
    defect_weights: dict[str, float] = {}
    #: Renditions written for every document: "text" always; "pdf" adds the rendered PDF
    #: (needs the ``render`` extra); "png" adds page images of the PDF (needs "pdf").
    renditions: list[str] = ["text"]
    #: Values that must appear on a coverage axis (spec section 7), e.g.
    #: ``{intent: [loss_report], coverage_determination: [denied, partial]}``. The run fails if
    #: one is missing. Axes: line, claim_type, subclass, coverage_determination, intent,
    #: group_role, doc_kind, defect.
    require_coverage: dict[str, list[str]] = {}
    #: Claim packages written beside the documents: "claim_submission" (what the claimant sends)
    #: and "claim_file" (the whole file). Empty writes none.
    bundles: list[str] = ["claim_submission", "claim_file"]

    @field_validator("lob_weights")
    @classmethod
    def _lobs(cls, v: dict[str, float]) -> dict[str, float]:
        unknown = set(v) - set(LINES)
        if unknown or not v:
            raise ValueError(f"lob_weights must name lines from {sorted(LINES)}; got {v}")
        _check_weights("lob_weights", v)
        if not 0 < sum(v.values()) < math.inf:
            raise ValueError(f"lob_weights must have a finite, positive total; got {v}")
        return v

    @field_validator("defect_weights")
    @classmethod
    def _defects(cls, v: dict[str, float]) -> dict[str, float]:
        unknown = set(v) - set(REGISTRY)
        if unknown:
            raise ValueError(f"unknown defect kinds {sorted(unknown)}; known: {sorted(REGISTRY)}")
        _check_weights("defect_weights", v)
        if v and sum(v.values()) <= 0:
            raise ValueError("defect_weights selects no defect kind (every weight is zero); leave it empty for all kinds")
        if sum(v.values()) == math.inf:
            raise ValueError(f"defect_weights must have a finite total; got {v}")
        return v

    @field_validator("require_coverage")
    @classmethod
    def _coverage(cls, v: dict[str, list[str]]) -> dict[str, list[str]]:
        from .audit.coverage import check_required

        check_required(v)
        return v

    @field_validator("bundles")
    @classmethod
    def _bundles(cls, v: list[str]) -> list[str]:
        known = ("claim_submission", "claim_file")
        if set(v) - set(known) or len(set(v)) != len(v):
            raise ValueError(f"bundles must name each of {known} at most once; got {v}")
        return [k for k in known if k in v]

    @field_validator("renditions")
    @classmethod
    def _renditions(cls, v: list[str]) -> list[str]:
        known = ("text", "pdf", "png")
        if "text" not in v or set(v) - set(known) or ("png" in v and "pdf" not in v):
            raise ValueError(f"renditions must include 'text', name only {known}, and 'png' needs 'pdf'; got {v}")
        return [k for k in known if k in v]


def _check_weights(name: str, weights: dict[str, float]) -> None:
    """Weights are finite and not negative; zero leaves a choice out."""
    bad = {k: w for k, w in weights.items() if not math.isfinite(w) or w < 0}
    if bad:
        raise ValueError(f"{name} must be finite and not negative; got {bad}")


def load_config(path: str | Path) -> GenConfig:
    return GenConfig.model_validate(yaml.safe_load(Path(path).read_text()) or {})
