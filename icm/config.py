"""Generation config: every number that shapes a dataset, validated."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .scenarios.defects import REGISTRY
from .world.reference import LINES


class GenConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_name: str = "ideal-claims"
    seed: int = 20261203
    as_of_date: date = date(2026, 12, 1)
    n_claims: int = Field(default=100, ge=1)
    #: Relative weight of each line of business.
    lob_weights: dict[str, float] = {"auto": 1.0, "property": 1.0, "liability": 1.0}
    #: Share of claims that get one registered defect.
    defect_rate: float = Field(default=0.6, ge=0.0, le=1.0)
    #: Relative weight of each defect kind; empty means all kinds equally.
    defect_weights: dict[str, float] = {}
    #: Renditions written for every document: "text" always; "pdf" adds the rendered PDF
    #: (needs the ``render`` extra); "png" adds page images of the PDF (needs "pdf").
    renditions: list[str] = ["text"]

    @field_validator("lob_weights")
    @classmethod
    def _lobs(cls, v: dict[str, float]) -> dict[str, float]:
        unknown = set(v) - set(LINES)
        if unknown or not v or sum(v.values()) <= 0:
            raise ValueError(f"lob_weights must name lines from {sorted(LINES)} with positive total; got {v}")
        return v

    @field_validator("defect_weights")
    @classmethod
    def _defects(cls, v: dict[str, float]) -> dict[str, float]:
        unknown = set(v) - set(REGISTRY)
        if unknown:
            raise ValueError(f"unknown defect kinds {sorted(unknown)}; known: {sorted(REGISTRY)}")
        return v


    @field_validator("renditions")
    @classmethod
    def _renditions(cls, v: list[str]) -> list[str]:
        known = ("text", "pdf", "png")
        if "text" not in v or set(v) - set(known) or ("png" in v and "pdf" not in v):
            raise ValueError(f"renditions must include 'text', name only {known}, and 'png' needs 'pdf'; got {v}")
        return [k for k in known if k in v]


def load_config(path: str | Path) -> GenConfig:
    return GenConfig.model_validate(yaml.safe_load(Path(path).read_text()) or {})
