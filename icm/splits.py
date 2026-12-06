"""Experiment sets: which of dev, calibration and held-out each matter belongs to.

mailroom-dojo evaluates on named sets (its runbook-v2 split: ``dev``, ``calibration``,
``heldout``, plus a ``pool``), loaded by ``mailroom_labels.splits`` from an ``assignments.jsonl``
and a manifest. A configured ``splits`` block makes this generator assign every matter (a claim
file and every document and package in it) to one set and write that file, so a generated set
imports the same way the real one does.

- **The unit is the matter.** A claim file's documents and packages share text, so they always
  share a set; a set never holds part of a matter.
- **Exact sizes.** Each set gets its share of the matters by largest remainder, so a weight of
  0.3 over 100 matters is 30 of them, not "about 30".
- **The Hub split follows the set.** ``heldout`` is ``test``, every other set ``train``, so the
  sealed set never trains anything. Without a ``splits`` block the mailroom rule
  (``md5(filename) % 10``) applies, unchanged.
- **Held-out isolation.** A held-out matter draws its carrier colours from palettes the other
  sets never see (``render.skins.HELDOUT_PALETTES``), so a held-out score measures documents a
  tuned prompt has not met. Held-out-only document kinds and hands follow with the classes
  that bring them (scope doc, stacks 12-14).
- **Sealing.** A ``split_id`` names one draw. Regenerating with different weights, counts or
  seeds is a different draw: give it a new ``split_id`` (``icm-v1``, ``icm-v2``, ...) rather
  than overwrite a sealed held-out set.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, field_validator

from .rng import substream

if TYPE_CHECKING:  # pragma: no cover
    from .config import GenConfig

#: dojo's row schema and the sets of its runbook-v2 split.
ROW_SCHEMA = "mailroom.experiment_split/v1"
DEFAULT_SETS = {"dev": 0.3, "calibration": 0.35, "heldout": 0.35}
HELDOUT = "heldout"
#: dojo's set-name rule (``mailroom_labels.splits._SET_NAME``): lower case, digits, ``_`` and ``-``.
_SET_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


class SplitConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The name of this draw, and of the directory written under ``splits/``.
    split_id: str = "icm-v1"
    #: Relative size of each set. ``heldout`` is the sealed set.
    sets: dict[str, float] = dict(DEFAULT_SETS)

    @field_validator("split_id")
    @classmethod
    def _split_id(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,63}", v):
            raise ValueError(f"split_id must be lower case letters, digits, '.' and '-'; got {v!r}")
        return v

    @field_validator("sets")
    @classmethod
    def _sets(cls, v: dict[str, float]) -> dict[str, float]:
        bad = [k for k in v if not _SET_NAME.match(k)]
        if bad:
            raise ValueError(f"set names must match {_SET_NAME.pattern}; got {bad}")
        if any(not math.isfinite(w) or w < 0 for w in v.values()) or not 0 < sum(v.values()) < math.inf:
            raise ValueError(f"set weights must be finite, not negative, with a positive total; got {v}")
        if HELDOUT not in v:
            raise ValueError(f"sets must include {HELDOUT!r}, the sealed set")
        return dict(sorted(v.items()))


def sizes(n: int, weights: dict[str, float]) -> dict[str, int]:
    """Split ``n`` matters by weight, exactly: floors, then the largest remainders (ties by name)."""
    total = sum(weights.values())
    raw = {k: n * w / total for k, w in weights.items()}
    out = {k: math.floor(x) for k, x in raw.items()}
    for k in sorted(raw, key=lambda k: (-(raw[k] - out[k]), k))[: n - sum(out.values())]:
        out[k] += 1
    return dict(sorted(out.items()))


@lru_cache(maxsize=16)
def _assignment(seed: int, n: int, split_id: str, weights: tuple[tuple[str, float], ...]) -> tuple[str, ...]:
    counts = sizes(n, dict(weights))
    labels = [name for name, count in counts.items() for _ in range(count)]
    substream(seed, "split-sets", split_id).shuffle(labels)
    return tuple(labels)


def set_of(cfg: "GenConfig", index: int) -> str | None:
    """The set of claim matter ``index``, or None when the config defines no sets."""
    if cfg.splits is None:
        return None
    return _assignment(cfg.seed, cfg.n_claims, cfg.splits.split_id, tuple(cfg.splits.sets.items()))[index]


def stream_sizes(cfg: "GenConfig") -> dict[str, int]:
    """Matters per stream: the claim files, and each stream of other mail the config asks for."""
    out = {"claims": cfg.n_claims}
    if cfg.other_mail is not None and cfg.other_mail.n_matters:
        out["other"] = cfg.other_mail.n_matters
    if cfg.correspondence_mail is not None and cfg.correspondence_mail.n_matters:
        out["correspondence"] = cfg.correspondence_mail.n_matters
    return out


def set_of_stream(cfg: "GenConfig", stream: str, index: int) -> str | None:
    """The set of matter ``index`` of ``stream``. Each stream is split on its own, by the same
    weights and exactly, so every set holds its share of every stream."""
    if stream in ("claims", "foreign"):  # a foreign document is in its claim file's set
        return set_of(cfg, index)
    if cfg.splits is None:
        return None
    n = stream_sizes(cfg)[stream]
    return _assignment(cfg.seed, n, f"{cfg.splits.split_id}/{stream}", tuple(cfg.splits.sets.items()))[index]


def hf_split(set_name: str) -> str:
    """The Hub split of a set: the sealed set is ``test``; the rest train."""
    return "test" if set_name == HELDOUT else "train"


def token_band(text: str) -> str:
    """dojo's length band (runbook-v2 ``band``), from an estimate of four characters a token."""
    tokens = len(text) / 4
    for limit, name in ((4_000, "<=4k"), (16_000, "<=16k"), (32_000, "<=32k")):
        if tokens <= limit:
            return name
    return ">32k"


def assignment_row(*, document_id: str, doc_class: str, subclass: str, set_name: str, matter_id: str,
                   doc_text: str) -> dict[str, Any]:
    """One ``assignments.jsonl`` row, with the runbook-v2 columns."""
    return {
        "band": token_band(doc_text),
        "component": matter_id,
        "doc_class": doc_class,
        "hf_split": hf_split(set_name),
        "id": document_id,
        "set": set_name,
        "subclass": subclass,
        "tuned": False,
        "unit": f"{doc_class}/{subclass}",
        "unit_kind": "subclass",
    }
