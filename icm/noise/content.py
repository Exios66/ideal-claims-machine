"""Content noise: what the claimant writes wrongly or unclearly (spec section 9, layer 1).

Applied to a document's layout before it is rendered, so the text, the PDF and the labels all
print the same thing. It never changes the claim: the world stays exact, and each document
records what it still supports. Only documents the claimant writes (cover letter and claim
form) get it; carrier letters and reports are produced by systems.

Each affected field gets one treatment, recorded with the true value:

| Kind | On the page | Label |
|---|---|---|
| ``reformat`` | a date as 10/29/2026 or October 29, 2026; an amount as 4072.38 or USD 4,072.38 | the true value, status ``degraded`` (a reader normalises it) |
| ``misstate`` | a typo or transposed digits, at every place the field is printed | what the page says, status ``misstated``; the true value in the sidecar |
| ``ambiguous`` | two readings: one of several places differs, or a value written over another | unscored (``pending_annotation``), status ``ambiguous`` |
| ``unknown`` | the policy number not known ("See card", "Unknown") | absent, status ``absent`` |

A document whose core field is ambiguous or unknown is expected to go to review.
"""

from __future__ import annotations

import random
from datetime import date
from typing import Any

from ..render.layout import KV, Bullet, Doc, Line, Run, Section
from ..render.text import money as fmt_money
from ..schema import contract
from ..schema.labels import DocumentLabel, FieldLabel

#: Roles the claimant writes.
ROLES = ("cover_letter", "claim_form")
#: Fields a claimant can get wrong, by kind of value.
FIELDS = {
    "claim_number": "id", "policy_number": "id", "insured_party": "name",
    "date_of_loss": "date", "date_filed": "date", "claimed_amount": "money",
}
#: Treatments each kind of value can get, with weights.
KINDS = {
    "id": {"misstate": 3, "ambiguous": 1},
    "name": {"misstate": 3, "ambiguous": 1},
    "date": {"reformat": 4, "misstate": 2, "ambiguous": 1},
    "money": {"reformat": 4, "misstate": 1, "ambiguous": 1},
}
UNKNOWN_POLICY = ("See card", "Unknown", "Don't have it", "On file")
REVIEW_CAUSE = "reporting_incomplete"


# --- what a person writes -----------------------------------------------------------------------

def _transpose(rng: random.Random, text: str) -> str:
    """Swap two adjacent, different alphanumeric characters (``1234`` -> ``1324``)."""
    pairs = [i for i in range(len(text) - 1)
             if text[i].isalnum() and text[i + 1].isalnum() and text[i] != text[i + 1]]
    if not pairs:
        return text
    i = rng.choice(pairs)
    return text[:i] + text[i + 1] + text[i] + text[i + 2:]


def _typo(rng: random.Random, name: str) -> str:
    """A misspelt name: a letter dropped or doubled, or two letters swapped."""
    letters = [i for i in range(1, len(name)) if name[i].isalpha() and name[i - 1].isalpha()]
    if not letters:
        return name
    i = rng.choice(letters)
    kind = rng.choice(("drop", "double", "swap"))
    if kind == "drop":
        return name[:i] + name[i + 1:]
    if kind == "double":
        return name[:i] + name[i] + name[i:]
    return _transpose(rng, name)


def _reformat(kind: str, printed: str, value: Any, rng: random.Random) -> str:
    if kind == "date":
        d = date.fromisoformat(str(value))
        return rng.choice([f"{d.month:02d}/{d.day:02d}/{d.year}", f"{d.month}/{d.day}/{d.year}",
                           f"{d:%B} {d.day}, {d.year}", f"{d.day} {d:%b} {d.year}"])
    if kind == "money":
        cents = round(float(value) * 100)
        return rng.choice([f"{cents / 100:.2f}", f"USD {cents / 100:,.2f}", f"{cents / 100:,.2f} dollars",
                           fmt_money(cents).replace("$", "$ ")])
    return printed


def _misstate(kind: str, printed: str, value: Any, rng: random.Random) -> tuple[str, Any]:
    """A wrong form of the field, and the value the page then states."""
    if kind == "name":
        wrong = _typo(rng, printed)
        return wrong, wrong
    if kind == "date":
        d = date.fromisoformat(str(value))
        wrong = _transpose(rng, d.isoformat()[5:])  # month and day digits, as people slip
        try:
            stated = date.fromisoformat(f"{d.year}-{wrong}")
        except ValueError:  # an impossible date: the year is mistyped instead
            try:
                stated = d.replace(year=d.year - 1)
            except ValueError:  # 29 February, rolled into a year that is not a leap year
                stated = d.replace(year=d.year - 1, day=28)
        return stated.isoformat(), stated.isoformat()
    if kind == "money":
        cents = round(float(value) * 100)
        digits = str(cents)
        wrong_cents = int(_transpose(rng, digits)) if len(set(digits)) > 1 else cents + 100
        return fmt_money(wrong_cents), round(wrong_cents / 100, 2)
    wrong = _transpose(rng, printed)
    return wrong, wrong


# --- the layout ---------------------------------------------------------------------------------

def _run_lists(blocks: list) -> list[list[Run]]:
    out: list[list[Run]] = []
    for block in blocks:
        if isinstance(block, (Line, KV, Bullet)):
            out.append(block.runs)
        elif isinstance(block, Section):
            out += _run_lists(block.blocks)
    return out


def _occurrences(doc: Doc, name: str, printed: str) -> list[tuple[list[Run], int]]:
    return [(runs, i) for runs in _run_lists(doc.blocks) for i, run in enumerate(runs)
            if run.field == name and run.text == printed]


def apply(doc: Doc, label: DocumentLabel, rng: random.Random, rate: float) -> tuple[DocumentLabel, dict[str, Any]]:
    """Write content noise into ``doc`` (in place) and return its new label and record.

    The record lists each affected field with its treatment, what the page now says and the
    true value, plus the review expectation.
    """
    record: dict[str, Any] = {"fields": {}, "review_expected": False, "review_reason": ""}
    if label.group_role not in ROLES or rate <= 0:
        return label, record
    changes: dict[str, dict[str, Any]] = {}
    for name, kind in FIELDS.items():
        field = label.fields[name]
        if field.presence != "populated" or not field.as_printed or rng.random() >= rate:
            continue
        printed = field.as_printed[0]
        places = _occurrences(doc, name, printed)
        if not places:
            continue
        options = dict(KINDS[kind])
        if name == "policy_number":
            options["unknown"] = 2
        treatment = rng.choices(list(options), weights=list(options.values()))[0]
        change: dict[str, Any] = {"kind": treatment, "true": field.value, "true_printed": printed}
        if treatment == "reformat":
            new = _reformat(kind, printed, field.value, rng)
            targets, stated = places, field.value
        elif treatment == "misstate":
            new, stated = _misstate(kind, printed, field.value, rng)
            targets = places
        elif treatment == "unknown":
            new, stated = rng.choice(UNKNOWN_POLICY), None
            targets = places
        else:  # ambiguous: one place says something else
            new, _ = _misstate(kind, printed, field.value, rng)
            targets, stated = [rng.choice(places)], None
        if new == printed:
            continue
        if treatment == "ambiguous" and len(places) == 1:
            # Printed once: written over, both readings legible ("TC-00123775 / TC-00123757").
            runs, i = places[0]
            first, second = (new, printed) if rng.random() < 0.5 else (printed, new)
            runs[i:i + 1] = [Run(first, name), Run(" / "), Run(second, name)]
            new = f"{first} / {second}"
            targets = []
        for runs, i in targets:
            runs[i] = Run(new, None if treatment == "unknown" else name)
        change["printed"] = new
        change["stated"] = stated
        changes[name] = change
    if not changes:
        return label, record
    return _relabel(doc, label, changes), _record(label, changes)


def _relabel(doc: Doc, label: DocumentLabel, changes: dict[str, dict[str, Any]]) -> DocumentLabel:
    from ..render.to_text import render_text

    built = render_text(doc)
    fields: dict[str, FieldLabel] = {}
    for name, old in label.fields.items():
        spans, printed = built.spans.get(name, []), built.printed.get(name, [])
        change = changes.get(name)
        if change is None:
            fields[name] = old.model_copy(update={"spans": spans, "as_printed": printed})
        elif change["kind"] == "reformat":
            fields[name] = old.model_copy(update={"status": "degraded", "spans": spans, "as_printed": printed,
                                                  "canonical": [change["true_printed"]] * len(spans)})
        elif change["kind"] == "misstate":
            fields[name] = old.model_copy(update={"value": change["stated"], "status": "misstated",
                                                  "spans": spans, "as_printed": printed})
        elif change["kind"] == "unknown":
            fields[name] = FieldLabel(value=None, presence="schema_documented_absence", status="absent")
        else:
            fields[name] = FieldLabel(value=None, presence="pending_annotation", status="ambiguous",
                                      spans=spans, as_printed=printed)
    return label.model_copy(update={"doc_text": built.text(), "fields": fields})


def _record(label: DocumentLabel, changes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    lost = [n for n in contract.CORE_FIELDS if n in changes and changes[n]["kind"] in ("ambiguous", "unknown")]
    review = bool(lost)
    return {
        "fields": {n: {k: v for k, v in c.items() if k != "true_printed"} for n, c in sorted(changes.items())},
        "core_fields_lost": lost,
        "review_expected": review,
        "review_reason": REVIEW_CAUSE if review else "",
    }
