"""Coverage of a dataset along the axes of spec section 7, and the cells a config requires.

The generator reports what it achieved on every axis and fails a run whose config requires a
value that no document reached, so an empty cell is never shipped by accident.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..scenarios.defects import REGISTRY
from ..schema import contract
from ..world.reference import LINES

#: Axis -> its closed set of values (``None``: open, any value may be required).
AXES: dict[str, tuple[str, ...] | None] = {
    "line": tuple(LINES),
    "claim_type": contract.CLAIM_TYPES,
    "subclass": tuple(dict.fromkeys(contract.SUBCLASS_BY_LINE.values())),
    "coverage_determination": contract.DETERMINATIONS,
    "intent": contract.INTENTS,
    "group_role": None,
    "doc_kind": None,
    "defect": ("clean", *REGISTRY),
}
#: Axes counted per claim; the others are counted per document.
CLAIM_AXES = ("line", "coverage_determination", "defect")


def check_required(required: dict[str, list[str]]) -> None:
    """Refuse an unknown axis or a value outside an axis's closed set."""
    for axis, values in required.items():
        if axis not in AXES:
            raise ValueError(f"require_coverage names unknown axis {axis!r}; known: {sorted(AXES)}")
        allowed = AXES[axis]
        bad = [v for v in values if allowed is not None and v not in allowed]
        if bad:
            raise ValueError(f"require_coverage.{axis} names values outside {list(allowed)}: {bad}")


class Coverage:
    """Counts per axis value; claims and documents are counted on their own axes."""

    def __init__(self) -> None:
        self.by_axis: dict[str, Counter[str]] = {axis: Counter() for axis in AXES}

    def add_claim(self, line: str, determination: str, defect: str) -> None:
        for axis, value in zip(CLAIM_AXES, (line, determination, defect)):
            self.by_axis[axis][value] += 1

    def add_document(self, claim_type: str, subclass: str, intent: str, group_role: str, doc_kind: str) -> None:
        for axis, value in (("claim_type", claim_type), ("subclass", subclass), ("intent", intent),
                            ("group_role", group_role), ("doc_kind", doc_kind)):
            self.by_axis[axis][value] += 1

    def missing(self, required: dict[str, list[str]]) -> dict[str, list[str]]:
        gaps = {axis: [v for v in values if not self.by_axis[axis][v]] for axis, values in required.items()}
        return {axis: values for axis, values in gaps.items() if values}

    def report(self) -> dict[str, Any]:
        return {
            "claim_axes": list(CLAIM_AXES),
            "by_axis": {axis: dict(sorted(counts.items())) for axis, counts in self.by_axis.items()},
        }
