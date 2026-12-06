"""Layer A: the scored extraction record, mirroring ``InsuranceClaimExtraction``.

Empty-field contract: an unstated scalar is ``None``, an unstated list is ``[]``.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from . import contract


class ClaimExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_number: str | None = None
    policy_number: str | None = None
    insurer: str | None = None
    insured_party: str | None = None
    claim_type: str | None = None
    date_of_loss: str | None = None
    date_filed: str | None = None
    claimed_amount: float | None = None
    adjuster: str | None = None
    damages_description: str | None = None
    coverage_determination: str | None = None
    denial_reasons: list[str] = Field(default_factory=list)
    supporting_documents: list[str] = Field(default_factory=list)
    intent: str | None = None
    subject_matter: str | None = None
    keywords: list[str] = Field(default_factory=list)
    claim_checklist: list[str] = Field(default_factory=list)

    @field_validator("claim_type")
    @classmethod
    def _claim_type(cls, v: str | None) -> str | None:
        return _in_vocab(v, contract.CLAIM_TYPES, "claim_type")

    @field_validator("coverage_determination")
    @classmethod
    def _determination(cls, v: str | None) -> str | None:
        return _in_vocab(v, contract.DETERMINATIONS, "coverage_determination")

    @field_validator("intent")
    @classmethod
    def _intent(cls, v: str | None) -> str | None:
        return _in_vocab(v, contract.INTENTS, "intent")

    @field_validator("claim_checklist")
    @classmethod
    def _checklist(cls, v: list[str]) -> list[str]:
        for entry in v:
            category = entry.split(":", 1)[0]
            if ":" not in entry or category not in contract.CHECKLIST_CATEGORIES:
                raise ValueError(f"claim_checklist entry {entry!r} is not '<Category>: <evidence>'")
        return v

    @field_validator("keywords")
    @classmethod
    def _keywords(cls, v: list[str]) -> list[str]:
        if len(v) > 8:
            raise ValueError("at most 8 keywords")
        return v

    @model_validator(mode="after")
    def _determination_matches_reasons(self, info: ValidationInfo) -> "ClaimExtraction":
        # Fields a label leaves unscored (text noise made them unreadable) cannot be checked
        # against each other: validate with context={"unscored": [...]}.
        unscored = set((info.context or {}).get("unscored", ()))
        if unscored & {"coverage_determination", "denial_reasons"}:
            return self
        if self.coverage_determination == "approved" and self.denial_reasons:
            raise ValueError("approved claims carry no denial reasons")
        if self.coverage_determination in ("denied", "partial") and not self.denial_reasons:
            raise ValueError("denied and partial claims state their reasons")
        return self


def _in_vocab(value: str | None, vocab: tuple[str, ...], name: str) -> str | None:
    if value is not None and value not in vocab:
        raise ValueError(f"{name} {value!r} is outside {vocab}")
    return value
