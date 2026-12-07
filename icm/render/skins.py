"""Visual variety: a carrier keeps one identity across its documents; layouts vary per document.

Nothing here changes a word of a document, only how it is drawn, so ``doc_text`` and the labels
never depend on the skin.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..rng import substream

#: (accent, tint) pairs: dark enough for text on white, tints for header bars.
PALETTES = (
    ("#1f3a5f", "#e9eff6"),
    ("#5b2a3c", "#f5edf0"),
    ("#2b5a4c", "#e8f2ee"),
    ("#3b3b44", "#eeeef1"),
    ("#6a4a12", "#f6f0e3"),
    ("#2a4f7a", "#e8f0f8"),
    ("#6b2f1f", "#f7ece8"),
    ("#334a2a", "#ecf2e8"),
)
MARKS = ("ring", "diamond", "bars", "chevron", "square", "arc")
#: Palettes only held-out matters use (``icm.splits``): a held-out document never shares a carrier
#: colour scheme with a document a prompt was tuned or calibrated on.
HELDOUT_PALETTES = (
    ("#4a2f6b", "#f1ecf7"),
    ("#1f5a5f", "#e6f3f3"),
    ("#5a4a1f", "#f4f1e4"),
)


@dataclass(frozen=True)
class Skin:
    accent: str
    tint: str
    mark: str
    #: Carrier house font: "serif" or "sans".
    house_font: str
    letterhead: str  # "left" | "center" | "split"
    form_style: str  # "boxed" | "ruled"
    heading_style: str  # "bar" | "rule"
    density: str  # "regular" | "compact"


def pick_skin(seed: int, carrier: str, index: int, doc_kind: str, heldout: bool = False) -> Skin:
    house = substream(seed, "carrier-skin", carrier)
    accent, tint = house.choice(HELDOUT_PALETTES if heldout else PALETTES)
    mark = house.choice(MARKS)
    house_font = house.choice(("serif", "sans"))
    letterhead = house.choice(("left", "center", "split"))
    doc = substream(seed, "doc-skin", index, doc_kind)
    return Skin(
        accent=accent, tint=tint, mark=mark, house_font=house_font, letterhead=letterhead,
        form_style=doc.choice(("boxed", "ruled")), heading_style=doc.choice(("bar", "rule")),
        density=doc.choice(("regular", "regular", "compact")),
    )


def redraws(skin: Skin) -> Iterator[Skin]:
    """``skin``, then the same skin with its per-document choices varied (density first, then
    heading and form style), for a page a PDF reader misreads (``icm.render.to_pdf.draw_legibly``).
    The carrier's identity (palette, mark, house font, letterhead) never changes."""
    seen = []
    for form in (skin.form_style, *{"boxed", "ruled"} - {skin.form_style}):
        for heading in (skin.heading_style, *{"bar", "rule"} - {skin.heading_style}):
            for density in (skin.density, *{"regular", "compact"} - {skin.density}):
                candidate = replace(skin, density=density, heading_style=heading, form_style=form)
                if candidate not in seen:
                    seen.append(candidate)
                    yield candidate


def mark_svg(skin: Skin, size: int = 34) -> str:
    """A carrier mark made of shapes only, so it adds no text to the PDF."""
    a, t = skin.accent, skin.tint
    shapes = {
        "ring": f'<circle cx="17" cy="17" r="14" fill="none" stroke="{a}" stroke-width="5"/><circle cx="17" cy="17" r="5" fill="{a}"/>',
        "diamond": f'<rect x="7" y="7" width="20" height="20" transform="rotate(45 17 17)" fill="{a}"/><rect x="13" y="13" width="8" height="8" transform="rotate(45 17 17)" fill="{t}"/>',
        "bars": f'<rect x="3" y="6" width="6" height="22" fill="{a}"/><rect x="14" y="2" width="6" height="30" fill="{a}"/><rect x="25" y="10" width="6" height="18" fill="{a}"/>',
        "chevron": f'<path d="M3 26 L17 8 L31 26 L25 26 L17 16 L9 26 Z" fill="{a}"/><rect x="3" y="29" width="28" height="3" fill="{a}"/>',
        "square": f'<rect x="2" y="2" width="30" height="30" rx="5" fill="{a}"/><rect x="10" y="10" width="14" height="14" rx="2" fill="{t}"/>',
        "arc": f'<path d="M3 30 A14 14 0 0 1 31 30" fill="none" stroke="{a}" stroke-width="5"/><circle cx="17" cy="9" r="5" fill="{a}"/>',
    }
    return f'<svg class="mark" width="{size}" height="{size}" viewBox="0 0 34 34" aria-hidden="true">{shapes[skin.mark]}</svg>'
