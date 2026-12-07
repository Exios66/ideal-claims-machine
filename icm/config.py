"""Generation config: every number that shapes a dataset, validated."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .scenarios.defects import MIN_DEDUCTIBLE_CENTS, REGISTRY
from .splits import SplitConfig
from .world.reference import LINES
from .world.sampler import MAX_CLAIMS

#: The ``other`` bin's default mix: invoices the largest share (scope doc, stack 12).
DEFAULT_OTHER_KINDS = {"invoice": 6.0, "receipt": 1.5, "account_statement": 1.5, "purchase_order": 1.0,
                       "shipping_notice": 1.0, "marketing": 1.5, "newsletter": 1.0, "spam": 1.5, "phishing": 1.0,
                       "blank_or_illegible": 0.5, "personal": 0.5, "other": 0.5}


class OtherMailConfig(BaseModel):
    """The ``other`` bin: mail that fits no named class (``icm.mail.other``)."""

    model_config = ConfigDict(extra="forbid")

    #: How many ``other`` matters to write beside the claims.
    n_matters: int = Field(default=0, ge=0, le=MAX_CLAIMS)
    #: Relative share of each kind (``icm.classes.registry.OTHER_KINDS``); a kind left out is never drawn.
    kind_weights: dict[str, float] = dict(DEFAULT_OTHER_KINDS)
    #: Share of matters that are must-not-be-other hard positives (a terse claim note, an email
    #: quoting an invoice): named-class documents a weak classifier sends to ``other``.
    hard_positive_rate: float = Field(default=0.2, ge=0, le=1)
    #: Share of invoices that arrive with their dunning letter (a boundary pair).
    pair_rate: float = Field(default=0.35, ge=0, le=1)

    @field_validator("kind_weights")
    @classmethod
    def _kinds(cls, v: dict[str, float]) -> dict[str, float]:
        from .classes.registry import OTHER_KINDS

        unknown = sorted(set(v) - set(OTHER_KINDS))
        if unknown:
            raise ValueError(f"unknown other kinds {unknown}; known: {list(OTHER_KINDS)}")
        if any(not math.isfinite(w) or w < 0 for w in v.values()) or not sum(v.values()) > 0:
            raise ValueError("kind weights must be finite, not negative, with a positive total")
        return {k: w for k, w in sorted(v.items()) if w > 0}


#: The correspondence stream's default scenario mix (``icm.mail.correspondence.SCENARIOS``):
#: each of the nine subclasses gets the same expected share, 3 of every 27 documents (20 matters).
DEFAULT_CORRESPONDENCE_SCENARIOS = {
    "vendor_dispute": 1.0, "kickoff": 1.0, "policy_change": 1.0, "launch": 1.0, "courtesy": 3.0,
    "single_letter": 2.0, "single_demand": 2.0, "single_attorney_demand": 2.0, "single_memo": 1.0,
    "single_meeting": 2.0, "single_notice": 2.0, "single_press": 2.0,
}


class CorrespondenceMailConfig(BaseModel):
    """Typed correspondence for all nine subclasses, as threads (``icm.mail.correspondence``)."""

    model_config = ConfigDict(extra="forbid")

    #: How many correspondence matters (threads) to write beside the claims.
    n_matters: int = Field(default=0, ge=0, le=MAX_CLAIMS)
    #: Relative share of each scenario; a scenario left out is never drawn.
    scenario_weights: dict[str, float] = dict(DEFAULT_CORRESPONDENCE_SCENARIOS)
    #: Share of letters, demands, memos and notes (``other``) written by hand
    #: (``icm.mail.handwritten``). The hand shows in the PDF and page images.
    handwritten_rate: float = Field(default=0.2, ge=0.0, le=1.0)
    #: Chance a thread also carries one document of class ``other`` (a panning seed: the vendor's
    #: invoice in a dispute, a newsletter in a kickoff) that routing must leave in the ``other``
    #: bin however correspondence-like its neighbours are.
    panning_seed_rate: float = Field(default=0.0, ge=0.0, le=1.0)

    @field_validator("scenario_weights")
    @classmethod
    def _scenarios(cls, v: dict[str, float]) -> dict[str, float]:
        unknown = sorted(set(v) - set(DEFAULT_CORRESPONDENCE_SCENARIOS))
        if unknown:
            raise ValueError(f"unknown scenarios {unknown}; known: {sorted(DEFAULT_CORRESPONDENCE_SCENARIOS)}")
        if any(not math.isfinite(w) or w < 0 for w in v.values()) or not sum(v.values()) > 0:
            raise ValueError("scenario weights must be finite, not negative, with a positive total")
        return {k: w for k, w in sorted(v.items()) if w > 0}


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
    #: Text grade of every document (spec section 9): "T0" clean, "T1" PDF extraction, "T2" form
    #: flattening, "T3" OCR-like, "T4" heavy. The same config at each grade gives a paired set:
    #: the same claims, documents and filenames, only the text and its labels degraded.
    text_grade: str = "T0"
    #: Content noise (spec section 9, layer 1): the chance that each field a claimant writes on
    #: the cover letter or claim form is reformatted, misstated, made ambiguous or left unknown.
    #: Printed in the text and the PDF alike. 0 leaves every document as the claim states it.
    content_noise_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    #: Fill noise (spec section 9, layer 2): the chance that a document the claimant submitted
    #: arrived on paper: handwritten entries, a signature, the mailroom's RECEIVED stamp. It changes
    #: the PDF and page images, never the text, so it needs the pdf rendition.
    fill_noise_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    #: Chance a claim file arrives with a file defect: a conflicting, stray or duplicate attachment.
    file_defect_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    #: Chance a claim file's envelope also holds one unrelated piece of mail (``icm.mail.foreign``):
    #: a document of class ``other`` the DFE must flag ``foreign_document`` and detach to the bin.
    foreign_document_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    #: Image grade of the page images (spec section 9): "Q1" born-digital; "Q2" office scan,
    #: "Q3" mailroom scan, "Q4" fax, "Q5" phone photo. Q2-Q5 ship degraded page images and make
    #: ``doc_text`` what OCR (the tesseract binary) reads from them; they need renditions
    #: text, pdf and png, and text_grade T0 (the OCR text is the text's damage).
    image_grade: str = "Q1"
    #: Experiment sets (``icm.splits``): assigns every claim file to dev, calibration or the sealed
    #: held-out set and writes ``splits/<split_id>/`` in mailroom-dojo's format. Unset, the Hub
    #: split follows the mailroom rule and no set is assigned.
    splits: SplitConfig | None = None
    #: Non-claim mail for the ``other`` bin, beside the claims (``icm.mail.other``).
    other_mail: OtherMailConfig | None = None
    #: Typed correspondence, all nine subclasses as threads (``icm.mail.correspondence``).
    correspondence_mail: CorrespondenceMailConfig | None = None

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

    @field_validator("text_grade")
    @classmethod
    def _text_grade(cls, v: str) -> str:
        from .noise.text import GRADES

        if v not in GRADES:
            raise ValueError(f"text_grade must be one of {GRADES}; got {v!r}")
        return v

    @field_validator("image_grade")
    @classmethod
    def _image_grade(cls, v: str) -> str:
        from .noise.image import GRADES

        if v not in GRADES:
            raise ValueError(f"image_grade must be one of {GRADES}; got {v!r}")
        return v

    @model_validator(mode="after")
    def _grade_and_renditions(self) -> GenConfig:
        if self.fill_noise_rate and "pdf" not in self.renditions:
            raise ValueError("fill_noise_rate draws on the PDF and page images: add the pdf rendition")
        if self.image_grade != "Q1" and (self.renditions != ["text", "pdf", "png"] or self.text_grade != "T0"):
            raise ValueError(f"image_grade {self.image_grade} scans the page images and OCRs them: it needs "
                             "renditions [text, pdf, png] and text_grade T0")
        if self.text_grade != "T0" and self.renditions != ["text"]:
            # A text grade is damage done to the extracted text, not to the paper: the PDF of a
            # document would no longer state its doc_text. Render PDFs and images at T0.
            raise ValueError(f"text_grade {self.text_grade} degrades the text only; render pdf and png at T0")
        return self

    @model_validator(mode="after")
    def _defects_fit_the_lines(self) -> GenConfig:
        # A below-deductible defect needs a deductible to fall under: a config whose only defect
        # is that one, on lines with no deductible (life), could never draw a claim to put it on.
        # A claim is redrawn on its own line, so every selected line must offer one.
        kinds = {k for k in REGISTRY if not self.defect_weights or self.defect_weights.get(k, 0) > 0}
        bare = sorted(k for k, w in self.lob_weights.items()
                      if w > 0 and all(d * 100 < MIN_DEDUCTIBLE_CENTS for d in LINES[k].deductibles))
        if self.defect_rate and kinds == {"below_deductible"} and bare:
            raise ValueError(f"defect_weights selects only below_deductible, but {bare} has no deductible "
                             "to fall under; add another defect kind or leave that line out")
        return self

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
