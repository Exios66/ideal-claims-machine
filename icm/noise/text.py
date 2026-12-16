"""Text capture noise: the T1–T4 ladder of spec section 9.

The clean text (T0) is what a born-digital PDF gives. Each grade damages it the way text is
damaged on its way to a pipeline, never changing the truth of the claim:

- T1, PDF text extraction: lines re-wrapped at the page width, page footers and a repeated
  header at each page break.
- T2, form flattening: T1, plus a label and its value split onto separate lines, indentation
  lost, list bullets read as checkbox glyphs.
- T3, OCR-like: T2, plus character confusions (0/O, 1/l, 5/S, m/rn ...), dropped and doubled
  spaces, words hyphenated across line breaks.
- T4, heavy: T3 at a higher rate, plus a fax header line, lines lost and lines garbled.

Every edit keeps, for each character, the index of the clean character it came from (or -1
for an inserted one). That is how labels follow the damage: each span is mapped onto the
damaged text, its printed value re-read from there, and the field graded (``relabel``):

- ``clear``: some span still prints the value exactly; the value is scored.
- ``degraded``: the value is still there but damaged (most of its characters survive); the
  true value is scored, since a careful reader recovers it.
- ``unreadable``: every span lost or garbled; the field is left unscored
  (``pending_annotation``) and the document may be routed to review.

Parameters are drawn per document from ranges, recorded, and depend only on the seed.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any

from ..schema import contract
from ..schema.labels import DocumentLabel, FieldLabel

GRADES = ("T0", "T1", "T2", "T3", "T4")

#: A damaged span still counts as the value when at least this share of its characters
#: survives unchanged; below it the span is unreadable.
DEGRADED_MIN_SURVIVAL = 0.6
#: A document whose stated fields are readable below this share is expected to go to review.
REVIEW_COMPLETENESS = 0.8
#: The review cause (mailroom-dojo ``review_causes``) for a document that lost what it reports.
REVIEW_CAUSE = "reporting_incomplete"
#: The review cause for a document whose text came back empty (OCR read nothing from the scan).
EMPTY_CAUSE = "empty_document"

#: OCR confusions: each character and what it may be misread as.
CONFUSIONS = {
    "0": "O", "O": "0", "1": "l", "l": "1", "I": "l", "5": "S", "S": "5", "8": "B", "B": "8",
    "2": "Z", "6": "b", "e": "c", "c": "e", "a": "o", "o": "a", "h": "b", "n": "h", "u": "v",
    ",": ".", ".": ",", "-": "~",
}
#: Misread as two characters.
SPLITS = {"m": "rn", "w": "vv", "d": "cl"}
GARBLE = "#%&@?*"

_KV = re.compile(r"^(\s*)([^:\n]{1,40}):( +)\S")
_BULLET = re.compile(r"^(\s*)- ")


@dataclass
class Line:
    """One line of the tape: characters, each with the clean index it came from (-1 inserted),
    and the clean index of the newline that ends it (-1 inserted, None for a last line with none)."""

    chars: list[str]
    origin: list[int]
    end: int | None = -1

    @classmethod
    def inserted(cls, text: str) -> Line:
        return cls(list(text), [-1] * len(text), -1)

    def text(self) -> str:
        return "".join(self.chars)


def to_lines(text: str) -> list[Line]:
    lines, start = [], 0
    for i, ch in enumerate(text):
        if ch == "\n":
            lines.append(Line(list(text[start:i]), list(range(start, i)), i))
            start = i + 1
    if start < len(text):
        lines.append(Line(list(text[start:]), list(range(start, len(text))), None))
    return lines


def from_lines(lines: list[Line]) -> tuple[str, list[int]]:
    chars: list[str] = []
    origin: list[int] = []
    for line in lines:
        chars += line.chars
        origin += line.origin
        if line.end is not None:
            chars.append("\n")
            origin.append(line.end)
    return "".join(chars), origin


# --- edits -----------------------------------------------------------------------------------

def flatten(lines: list[Line], rng: random.Random, p: float) -> list[Line]:
    """Form flattening: ``Label: value`` split onto two lines, indentation lost, bullets read
    as checkbox glyphs."""
    out = []
    for line in lines:
        text = line.text()
        lead = len(text) - len(text.lstrip(" "))
        if lead:
            line = Line(line.chars[lead:], line.origin[lead:], line.end)
            text = text[lead:]
        bullet = _BULLET.match(text)
        if bullet:
            line.chars[bullet.end() - 2] = "☐"  # ballot box, as extraction gives a check box
        m = _KV.match(text)
        if m and rng.random() < p:
            colon = m.end(2) + 1  # just after the ':'
            gap = m.end(3)
            out.append(Line(line.chars[:colon], line.origin[:colon], line.origin[colon]))
            out.append(Line(line.chars[gap:], line.origin[gap:], line.end))
        else:
            out.append(line)
    return out


def wrap(lines: list[Line], rng: random.Random, width: int, hyphenate: float) -> list[Line]:
    """Re-wrap lines longer than ``width`` at a space (the space becomes the line break), or
    mid-word with an inserted hyphen."""
    out = []
    for line in lines:
        while len(line.chars) > width:
            cut = max((i for i in range(1, width) if line.chars[i] == " "), default=-1)
            word_start = cut + 1
            word_len = next((i for i in range(word_start, len(line.chars)) if line.chars[i] == " "),
                            len(line.chars)) - word_start
            if cut <= 0:  # no space to break at: a hard break
                out.append(Line(line.chars[:width], line.origin[:width], -1))
                line = Line(line.chars[width:], line.origin[width:], line.end)
            elif hyphenate and word_len >= 8 and width - word_start >= 4 and rng.random() < hyphenate:
                at = width - 1
                out.append(Line(line.chars[:at] + ["-"], line.origin[:at] + [-1], -1))
                line = Line(line.chars[at:], line.origin[at:], line.end)
            else:
                out.append(Line(line.chars[:cut], line.origin[:cut], line.origin[cut]))
                line = Line(line.chars[cut + 1:], line.origin[cut + 1:], line.end)
        out.append(line)
    return out


def paginate(lines: list[Line], every: int) -> list[Line]:
    """Page footers and the first line repeated as a running header at each page break."""
    header = next((l.text() for l in lines if l.text().strip()), "")
    pages = max(1, -(-len(lines) // every))
    out: list[Line] = []
    for n in range(pages):
        out += lines[n * every:(n + 1) * every]
        if out and out[-1].end is None:
            out[-1].end = -1
        out.append(Line.inserted(f"Page {n + 1} of {pages}"))
        if n + 1 < pages:
            out.append(Line.inserted(header))
    out[-1].end = None if lines and lines[-1].end is None else -1
    return out


def ocr(lines: list[Line], rng: random.Random, rate: float) -> list[Line]:
    """Character confusions, dropped and doubled spaces."""
    out = []
    for line in lines:
        chars: list[str] = []
        origin: list[int] = []
        for ch, o in zip(line.chars, line.origin):
            r = rng.random()
            if ch == " ":
                if r < rate / 2:
                    continue
                chars.append(ch)
                origin.append(o)
                if r > 1 - rate / 4:
                    chars.append(" ")
                    origin.append(-1)
            elif ch in SPLITS and r < rate / 3:
                a, b = SPLITS[ch]
                chars += [a, b]
                origin += [o, -1]
            elif ch in CONFUSIONS and r < rate:
                chars.append(CONFUSIONS[ch])
                origin.append(o)
            else:
                chars.append(ch)
                origin.append(o)
        out.append(Line(chars, origin, line.end))
    return out


def drop_lines(lines: list[Line], rng: random.Random, p: float) -> list[Line]:
    """Lines lost in transmission (never the first)."""
    kept = lines[:1] + [l for l in lines[1:] if rng.random() >= p or not l.text().strip()]
    if lines and lines[-1].end is None and kept[-1].end is not None:
        kept[-1].end = None
    return kept


def garble(lines: list[Line], rng: random.Random, n: int) -> tuple[list[Line], list[int]]:
    """``n`` lines whose letters and digits are noise; returns the garbled line numbers."""
    candidates = [i for i, l in enumerate(lines) if sum(c.isalnum() for c in l.chars) >= 4]
    picked = sorted(rng.sample(candidates, min(n, len(candidates))))
    for i in picked:
        lines[i].chars = [rng.choice(GARBLE) if c.isalnum() else c for c in lines[i].chars]
    return lines, picked


def fax_header(rng: random.Random, as_of: str, pages: int) -> Line:
    # 555-01xx numbers are reserved for fiction (spec section 12).
    number = f"(555) 555-01{rng.randrange(100):02d}"
    return Line.inserted(f"FROM: {number}    {as_of} {rng.randrange(8, 18):02d}:{rng.randrange(60):02d}"
                         f"    P.001/{pages:03d}")


# --- grades ----------------------------------------------------------------------------------

def params_for(grade: str, rng: random.Random) -> dict[str, Any]:
    """The edits of ``grade`` and their strengths, drawn for one document."""
    if grade == "T0":
        return {}
    p: dict[str, Any] = {"width": rng.randint(68, 96), "page_lines": rng.randint(38, 56), "hyphenate": 0.0}
    if grade in ("T2", "T3", "T4"):
        p["flatten"] = round(rng.uniform(0.5, 0.9), 3)
    if grade in ("T3", "T4"):
        p["width"] = rng.randint(60, 80)
        p["hyphenate"] = 0.5
        p["ocr_rate"] = round(rng.uniform(0.01, 0.03) if grade == "T3" else rng.uniform(0.04, 0.08), 4)
    if grade == "T4":
        p["drop_lines"] = round(rng.uniform(0.02, 0.05), 4)
        p["garble_lines"] = rng.randint(1, 3)
        p["fax_header"] = True
    return p


@dataclass
class Degraded:
    text: str
    #: For each clean character, its index in ``text`` or -1 when it was lost.
    new_pos: list[int]
    params: dict[str, Any]
    garbled_lines: list[int] = field(default_factory=list)
    #: OCR reads columns in another order than the clean text: a value the alignment did not
    #: keep in place, but that the text still prints exactly once as its own token, is taken
    #: where it is printed. A copy buried in a longer token, or two copies, is not.
    search_moved: bool = False


def degrade(text: str, grade: str, rng: random.Random, as_of: str) -> Degraded:
    params = params_for(grade, rng)
    lines = to_lines(text)
    garbled: list[int] = []
    if params:
        if "flatten" in params:
            lines = flatten(lines, rng, params["flatten"])
        lines = wrap(lines, rng, params["width"], params["hyphenate"])
        pages = max(1, -(-len(lines) // params["page_lines"]))
        lines = paginate(lines, params["page_lines"])
        if "ocr_rate" in params:
            lines = ocr(lines, rng, params["ocr_rate"])
        if "drop_lines" in params:
            lines = drop_lines(lines, rng, params["drop_lines"])
            lines, garbled = garble(lines, rng, params["garble_lines"])
        if params.get("fax_header"):
            lines = [fax_header(rng, as_of, pages)] + lines
    new_text, origin = from_lines(lines)
    new_pos = [-1] * len(text)
    for i, o in enumerate(origin):
        if o >= 0:
            new_pos[o] = i
    return Degraded(new_text, new_pos, params, garbled)


def _unique_bounded_span(text: str, needle: str) -> tuple[int, int] | None:
    """Where ``needle`` occurs once as its own token, or None if it is missing or ambiguous.

    A hit inside a longer token does not count: the digits of one amount inside a different
    amount would otherwise be labelled as a clear read of the shorter value. Two separate
    tokens with the same text are ambiguous, so neither is used.
    """
    if not needle:
        return None
    found: tuple[int, int] | None = None
    start = 0
    while True:
        at = text.find(needle, start)
        if at < 0:
            return found
        end = at + len(needle)
        before = text[at - 1] if at else ""
        after = text[end] if end < len(text) else ""
        if not before.isalnum() and not after.isalnum():
            if found is not None:
                return None
            found = (at, end)
        start = at + 1


def _span_status(clean: str, d: Degraded, s: int, e: int) -> tuple[str, tuple[int, int] | None]:
    status, span = _mapped_status(clean, d, s, e)
    if status != "clear" and d.search_moved:
        moved = _unique_bounded_span(d.text, clean[s:e])
        if moved is not None:
            return "clear", moved
    return status, span


def _mapped_status(clean: str, d: Degraded, s: int, e: int) -> tuple[str, tuple[int, int] | None]:
    positions = [d.new_pos[o] for o in range(s, e) if d.new_pos[o] >= 0]
    if not positions:
        return "unreadable", None
    ns, ne = min(positions), max(positions) + 1
    if d.text[ns:ne] == clean[s:e]:
        return "clear", (ns, ne)
    kept = sum(1 for o in range(s, e) if d.new_pos[o] >= 0 and d.text[d.new_pos[o]] == clean[o])
    # A span whose characters were read far apart (another column came between) is not this value.
    if kept / (e - s) < DEGRADED_MIN_SURVIVAL or ne - ns > 2 * (e - s) + 8:
        return "unreadable", (ns, ne)
    return "degraded", (ns, ne)


#: Labels of the document as a whole: damage to the text never relabels them (as with a claim's
#: ``claim_type`` and ``intent``).
DOCUMENT_LEVEL_FIELDS = frozenset({"content_topic", "sentiment_label"})


def _relabel_field(name: str, label: FieldLabel, clean: str, d: Degraded) -> FieldLabel:
    if name in DOCUMENT_LEVEL_FIELDS:
        return label
    if not label.spans:
        return label
    graded = []  # (canonical, status, new span)
    canonical = label.canonical or label.as_printed
    for (s, e), canon in zip(label.spans, canonical):
        status, span = _span_status(clean, d, s, e)
        graded.append((canon, status, span))
    live = [(c, st, sp) for c, st, sp in graded if st != "unreadable"]
    if label.presence != "populated":  # unscored already (ambiguous): its spans follow the text
        return label.model_copy(update={"spans": [sp for _, _, sp in live],
                                        "as_printed": [d.text[sp[0]:sp[1]] for _, _, sp in live],
                                        "canonical": [c for c, _, _ in live] if label.canonical else []})

    def built(value: Any, status: str, keep: list) -> FieldLabel:
        if label.status in ("misstated", "degraded") and status == "clear":
            status = label.status  # what the claimant wrote is still what the page says
        return FieldLabel(value=value, presence="populated", status=status,
                          spans=[sp for _, _, sp in keep], as_printed=[d.text[sp[0]:sp[1]] for _, _, sp in keep],
                          canonical=[c for c, _, _ in keep])

    # A list field (any class) holds a list, empty or not; the claim schema's are contract.LIST_FIELDS.
    listed = isinstance(label.value, list)
    unreadable = FieldLabel(value=[] if listed else None, presence="pending_annotation", status="unreadable")
    if listed:
        printed_entries = {c for c, _, _ in graded}
        alive = {c for c, _, _ in live}
        value = [v for v in label.value if v not in printed_entries or v in alive]
        if not value:
            return unreadable
        lost = any(v not in value for v in label.value)
        clear = {c for c, st, _ in live if st == "clear"}
        status = "clear" if not lost and all(v in clear or v not in printed_entries for v in value) else "degraded"
        return built(value, status, live)
    if not live:
        return unreadable
    status = "clear" if any(st == "clear" for _, st, _ in live) else "degraded"
    return built(label.value, status, live)


def relabel(doc: DocumentLabel, d: Degraded,
            core_fields: tuple[str, ...] = contract.CORE_FIELDS) -> tuple[DocumentLabel, dict[str, Any]]:
    """The document's labels on the damaged text, and its grades (spec section 9)."""
    fields = {n: _relabel_field(n, l, doc.doc_text, d) for n, l in doc.fields.items()}
    stated = [n for n, l in doc.fields.items() if l.presence == "populated" and l.spans]
    statuses = {n: fields[n].status for n in stated}
    readable = [n for n in stated if statuses[n] != "unreadable"]
    clear = [n for n in stated if statuses[n] == "clear"]
    completeness = round(len(readable) / len(stated), 4) if stated else 1.0
    extractability = round(len(clear) / len(stated), 4) if stated else 1.0
    # The document's own class's core fields: a letter that loses its sender goes to review too.
    lost_core = [n for n in core_fields if statuses.get(n) == "unreadable"]
    empty = not d.text.strip()
    review = empty or bool(lost_core) or completeness < REVIEW_COMPLETENESS
    record = {
        "params": d.params,
        "garbled_lines": d.garbled_lines,
        "completeness": completeness,
        "extractability": extractability,
        "statuses": dict(sorted(statuses.items())),
        "unreadable_core_fields": lost_core,
        "review_expected": review,
        "review_reason": EMPTY_CAUSE if empty else REVIEW_CAUSE if review else "",
    }
    return doc.model_copy(update={"doc_text": d.text, "fields": fields}), record


def apply_grade(doc: DocumentLabel, grade: str, rng: random.Random, as_of: str,
                core_fields: tuple[str, ...] = contract.CORE_FIELDS) -> tuple[DocumentLabel, dict[str, Any]]:
    """``doc`` at text grade ``grade``: damaged text, labels that follow it, and its record."""
    if grade == "T0":
        return doc, {"params": {}, "garbled_lines": [], "completeness": 1.0, "extractability": 1.0,
                     "statuses": {}, "unreadable_core_fields": [], "review_expected": False, "review_reason": ""}
    return relabel(doc, degrade(doc.doc_text, grade, rng, as_of), core_fields)
