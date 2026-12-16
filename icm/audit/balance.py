"""``icm coverage``: what a generated dataset adds to the mailroom corpus, per class, subclass and
experiment set, and whether each scored field carries enough evidence to be admitted.

The baseline is a dojo split file (``splits/runbook-v2/assignments.jsonl``): one row per real
document with its ``doc_class``, ``subclass`` and ``set``. The report puts the generated rows
beside it, so a balance config can be checked against the gaps it was written to fill (spec:
synthetic documents add to the corpus, they never replace real ones).

Evidence, per class and field, from the generated ground truth, as dojo's field admission reads it:

- ``valued``: the share of documents whose label is ``populated``. A field valued on no document
  (correspondence ``demand_amount`` in the corpus: 0 of 751) cannot be calibrated.
- ``dominant``: for a label field, the share of its most frequent value among valued documents.
  A field one value dominates (correspondence ``urgency``: 0.884) scores a constant guess well.

A floor (``--floor``) is the least each class/subclass cell must hold in each set the dataset
writes, baseline plus generated, for every class the dataset writes: one number for every cell,
or per class and set (``correspondence/dev=30``, ``other=3``; the most specific key wins, and a
class no key names is not bound). A ceiling (``--max-dominant``) is the most one label value may
hold: one share for every class, or per class (``correspondence=0.9``; ``other``'s
``reclaim_class`` is ``none`` on every true other document by design). Either one missed makes the
command exit 1.
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from ..classes import REGISTRY, spec_for
from ..schema import contract

#: The config block whose stream writes every emitted subclass of a class. A class written only in
#: passing (correspondence from the other bin's boundary pairs) binds only the subclasses it wrote.
STREAM_OF_CLASS = {"correspondence": "correspondence_mail", "other": "other_mail"}

#: The set a document of a dataset without experiment sets is counted under: its Hub split.
UNASSIGNED = "unassigned:{split}"


def _asked_for_subclasses(config: dict[str, Any]) -> set[str]:
    """The insurance_claim subclasses of the lines the config weights above zero; a manifest with
    no ``lob_weights`` means the config default."""
    from ..config import GenConfig

    weights = config.get("lob_weights") or GenConfig.model_fields["lob_weights"].default
    return {contract.subclass_for(k) for k, w in weights.items() if w > 0 and k in contract.SUBCLASS_BY_LINE}


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _cells(rows: list[dict[str, Any]]) -> Counter[tuple[str, str, str]]:
    return Counter((r["doc_class"], r.get("subclass") or "", r["set"]) for r in rows)


def generated_assignments(dataset: Path) -> list[dict[str, Any]]:
    """One ``{id, doc_class, subclass, set}`` per generated document (packages are not corpus
    documents): from the dataset's split when it has one, else its Hub split."""
    manifest = json.loads((dataset / "manifest.json").read_text())
    truth = _read(dataset / "ground_truth.jsonl")
    ids = {r["document_id"] for r in truth}
    if manifest.get("experiment_sets"):
        rows = _read(dataset / manifest["experiment_sets"]["path"] / "assignments.jsonl")
        return [r for r in rows if r["id"] in ids]
    return [{"id": r["document_id"], "doc_class": r["expected"], "subclass": r["expected_subclass"],
             "set": UNASSIGNED.format(split=r["split"])} for r in truth]


def evidence(dataset: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """``{class: {field: {documents, valued, dominant, dominant_value}}}`` over the ground truth."""
    by_class: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in _read(dataset / "ground_truth.jsonl"):
        by_class[row["expected"]].append(row)
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for key, rows in sorted(by_class.items()):
        spec = spec_for(key)
        fields: dict[str, dict[str, Any]] = {}
        for name, kind in spec.field_types.items():
            values = [r["gt_fields"].get(name, "") for r in rows
                      if json.loads(r["gt_fields"]["gt_presence"]).get(name) == "populated"]
            stat: dict[str, Any] = {"documents": len(rows), "valued": round(len(values) / len(rows), 4)}
            if kind == "label" and values:
                value, count = Counter(values).most_common(1)[0]
                stat |= {"dominant": round(count / len(values), 4), "dominant_value": value}
            fields[name] = stat
        out[key] = fields
    return out


def floor_of(floor: int | dict[str, int], cls: str, set_name: str) -> int:
    """The floor of one cell: ``floor`` itself, or its most specific key (``class/set``, ``class``,
    ``*/set``, ``*``) when it is per class and set."""
    if isinstance(floor, int):
        return floor
    for key in (f"{cls}/{set_name}", cls, f"*/{set_name}", "*"):
        if key in floor:
            return floor[key]
    return 0


def _check_floor(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"a floor must be a whole number of documents, 0 or more; got {what}={value!r}")
    return value


def _check_ceiling(value: Any, what: str) -> float:
    # A NaN ceiling would never be exceeded, so the check would pass silently: refuse it.
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 <= value <= 1:
        raise ValueError(f"a ceiling must be a share from 0 to 1; got {what}={value!r}")
    return float(value)


def check_limits(floor: Any = 0, max_dominant: Any = None) -> None:
    """Refuse a floor that is not a whole number >= 0 and a ceiling that is not a share in [0, 1]."""
    for key, value in (floor.items() if isinstance(floor, dict) else [("floor", floor)]):
        _check_floor(value, key)
    if max_dominant is not None:
        for key, value in (max_dominant.items() if isinstance(max_dominant, dict)
                           else [("max_dominant", max_dominant)]):
            _check_ceiling(value, key)


def parse_floors(specs: list[str], kind: type = int) -> Any:
    """``["30"]`` → 30; ``["correspondence/dev=30", "other=3"]`` → per class and set. ``kind``
    float reads ceilings the same way (``["0.9"]``, ``["correspondence=0.9"]``). A floor must be
    a whole number >= 0, a ceiling a share in [0, 1]; anything else raises ``ValueError``."""
    check = _check_floor if kind is int else _check_ceiling

    def read(text: str, what: str) -> Any:
        try:
            value = kind(text)
        except ValueError:
            raise ValueError(f"expected a number for {what}; got {text!r}") from None
        return check(value, what)

    if len(specs) == 1 and "=" not in specs[0]:
        return read(specs[0], "value")
    out: dict[str, Any] = {}
    for spec in specs:
        key, sep, value = spec.partition("=")
        if not sep or not key:
            raise ValueError(f"expected N or CLASS[/SET]=N; got {spec!r}")
        out[key] = read(value, key)
    return out


def coverage(dataset: str | Path, baseline: str | Path | None = None, *, floor: int | dict[str, int] = 0,
             max_dominant: float | dict[str, float] | None = None) -> dict[str, Any]:
    """The report (see the module docstring), with ``failures`` listing every floor or ceiling missed."""
    check_limits(floor, max_dominant)
    dataset = Path(dataset)
    ours = _cells(generated_assignments(dataset))
    base = _cells(_read(Path(baseline))) if baseline else Counter()
    sets = sorted({s for _, _, s in ours} | {s for _, _, s in base})
    pairs = sorted({(c, sc) for c, sc, _ in ours} | {(c, sc) for c, sc, _ in base})
    # A class this generator writes is checked on every subclass its stream writes, present or not.
    config = json.loads((dataset / "manifest.json").read_text()).get("config", {})
    bound: dict[str, set[str]] = {}
    for key in sorted({c for c, _, _ in ours} & set(REGISTRY)):
        stream = STREAM_OF_CLASS.get(key)
        bound[key] = (set(spec_for(key).emitted_subclasses) if stream is None or config.get(stream)
                      else {sc for c, sc, _ in ours if c == key})
        if key == contract.DOC_TYPE:
            # A floor binds only what the config asks for: the subclasses of lines it weights.
            bound[key] &= _asked_for_subclasses(config)
        pairs = sorted(set(pairs) | {(key, sc) for sc in bound[key]})
    our_sets = {s for _, _, s in ours}
    table = []
    failures: list[str] = []
    for cls, sub in pairs:
        for name in sets:
            b, g = base[(cls, sub, name)], ours[(cls, sub, name)]
            table.append({"doc_class": cls, "subclass": sub, "set": name, "baseline": b, "generated": g,
                          "total": b + g})
            # A floor binds the subclasses and sets this dataset writes, never the corpus alone.
            written = sub in bound.get(cls, ())
            least = floor_of(floor, cls, name)
            if least and written and name in our_sets and b + g < least:
                failures.append(f"{cls}/{sub or '-'} in {name}: {b + g} < floor {least}")
    found = evidence(dataset)
    if max_dominant is not None:
        for cls, fields in found.items():
            ceiling = (max_dominant if not isinstance(max_dominant, dict)
                       else max_dominant.get(cls, max_dominant.get("*")))
            if ceiling is None:
                continue
            for field, stat in fields.items():
                if stat.get("dominant", 0) > ceiling:
                    failures.append(f"{cls}.{field}: {stat['dominant_value']!r} holds {stat['dominant']} "
                                    f"of valued documents > {ceiling}")
    return {
        "dataset": str(dataset),
        "baseline": str(baseline) if baseline else None,
        "sets": sets,
        "cells": table,
        "evidence": found,
        "failures": failures,
    }
