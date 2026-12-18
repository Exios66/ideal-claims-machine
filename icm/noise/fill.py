"""Fill noise: how a person filled the paper (spec section 9, layer 2).

A document that arrived on paper (chance ``fill_noise_rate``) is rendered the way it was filled
and received:

- the claimant's entries are handwritten: one writer per document, with their own hand (one of
  four vendored OFL handwriting fonts), ink, size and drift out of the boxes. A cover letter is
  handwritten throughout; on a form, the filled-in values are;
- a signature is scrawled over the signature line;
- the carrier's mailroom stamps it "RECEIVED" with the date it arrived, at a slant, over
  whatever is beneath.

Marks are images, never text, and handwriting is still the same characters: the PDF states
exactly ``doc_text``, so the text labels are unchanged. What fill noise changes is what a reader
of the page sees: on a scanned grade, OCR reads the handwriting (or does not) and the stamp
may cover a value, and the labels follow what OCR read.
"""

from __future__ import annotations

import base64
import io
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

FONTS = Path(__file__).resolve().parent.parent / "render" / "fonts"
#: CSS family → (file, size relative to the typed text: the hands differ in scale)
HANDS = {
    "ICM Hand Caveat": ("caveat-latin-400-normal.woff2", 1.32),
    "ICM Hand Kalam": ("kalam-latin-400-normal.woff2", 1.08),
    "ICM Hand Patrick": ("patrick-hand-latin-400-normal.woff2", 1.18),
    "ICM Hand Indie": ("indie-flower-latin-400-normal.woff2", 1.12),
}
INKS = {"blue": "#1f3c8f", "black": "#202020", "blue-black": "#26304f"}
STAMP_INKS = {"red": (176, 32, 38), "blue": (35, 62, 150), "violet": (96, 48, 140)}
#: Roles whose entries the claimant writes, and roles a mailroom stamps on arrival.
WRITTEN = ("cover_letter", "claim_form")
#: Handwritten correspondence (``icm.mail.handwritten``) keeps one hand for held-out matters
#: only, so a held-out page can be in a hand no dev or calibration page shows.
HELDOUT_HAND = "ICM Hand Indie"
#: What handwritten correspondence is written on.
PAPERS = ("lined", "notecard", "memo_pad")


def font_faces() -> str:
    return "".join(
        f'@font-face{{font-family:"{family}";src:url(data:font/woff2;base64,'
        f'{base64.b64encode((FONTS / file).read_bytes()).decode()}) format("woff2");}}'
        for family, (file, _) in HANDS.items()
    )


def plan(role: str, received: date, rng: random.Random, *, heldout: bool = False) -> dict[str, Any]:
    """How one paper document was filled and received. Only a held-out page is written in the
    held-out hand."""
    p: dict[str, Any] = {
        "stamp": {"ink": rng.choice(list(STAMP_INKS)), "angle": round(rng.uniform(-9, 9), 1),
                  "date": (received + timedelta(days=rng.randint(1, 4))).isoformat(),
                  "top": round(rng.uniform(0.0, 1.2), 2), "right": round(rng.uniform(0.0, 0.8), 2),
                  "seed": rng.getrandbits(32)},
    }
    if role in WRITTEN:
        hand = rng.choice(sorted(HANDS) if heldout else sorted(h for h in HANDS if h != HELDOUT_HAND))
        p["hand"] = {"font": hand, "ink": rng.choice(list(INKS)), "scale": round(HANDS[hand][1] * rng.uniform(0.95, 1.08), 3),
                     "drift_x": round(rng.uniform(-2, 6), 1), "drift_y": round(rng.uniform(-2, 2), 1),
                     "whole": role == "cover_letter"}
        p["signature"] = {"seed": rng.getrandbits(32), "ink": p["hand"]["ink"]}
    return p


def handwritten_plan(received: date, rng: random.Random, *, heldout: bool, paper: str) -> dict[str, Any]:
    """A letter or note written by hand throughout, on ``paper``, signed, and stamped on arrival.
    The held-out-only hand is drawn only for a held-out matter."""
    assert paper in PAPERS, paper
    hands = sorted(HANDS) if heldout else sorted(h for h in HANDS if h != HELDOUT_HAND)
    hand = rng.choice(hands)
    ink = rng.choice(list(INKS))
    return {
        "stamp": {"ink": rng.choice(list(STAMP_INKS)), "angle": round(rng.uniform(-9, 9), 1),
                  "date": (received + timedelta(days=rng.randint(1, 4))).isoformat(),
                  "top": round(rng.uniform(0.0, 1.2), 2), "right": round(rng.uniform(0.0, 0.8), 2),
                  "seed": rng.getrandbits(32)},
        "hand": {"font": hand, "ink": ink, "scale": round(HANDS[hand][1] * rng.uniform(0.95, 1.08), 3),
                 "drift_x": round(rng.uniform(-2, 6), 1), "drift_y": round(rng.uniform(-2, 2), 1), "whole": True},
        "signature": {"seed": rng.getrandbits(32), "ink": ink},
        "paper": paper,
    }


#: Paper as a page background: an image under the text, never text itself.
_PAPER_CSS = {
    "lined": ("main.doc{background:linear-gradient(90deg,transparent 0.55in,#e8a0a0 0.55in,#e8a0a0 0.57in,"
              "transparent 0.57in),repeating-linear-gradient(180deg,transparent 0,transparent 0.31in,"
              "#a9c1e0 0.31in,#a9c1e0 0.325in);padding:0.325in 0 0 0.75in}"
              # Writing sits on the rules: one ruled line per line of text or blank line.
              "main.doc .ln,main.doc li{line-height:0.325in!important;margin:0!important;"
              "padding:0!important}"
              "main.doc .gap{height:0.325in!important;margin:0!important}"
              "main.doc ul.bl,main.doc section.sec{margin:0!important;padding-top:0!important}"),
    "notecard": ("main.doc{background:#fbf6e9;border:1px solid #d9cfb4;border-radius:6px;padding:0.5in;"
                 "max-width:5.5in;margin:0.4in auto}"),
    "memo_pad": ("main.doc{background:#fffbe0;border-top:0.35in solid #e9dc8c;padding:0.4in 0.5in;"
                 "max-width:6in;margin:0.3in auto}"),
}


def css(p: dict[str, Any]) -> str:
    rules = ["#icm-root{position:relative}",
             ".icm-stamp{position:absolute;z-index:5;pointer-events:none}"]
    hand = p.get("hand")
    if hand:
        style = (f'font-family:"{hand["font"]}",cursive!important;color:{INKS[hand["ink"]]}!important;'
                 f'font-size:{hand["scale"]}em!important;'
                 f'margin-left:{hand["drift_x"]}px;vertical-align:{-hand["drift_y"]}px;font-weight:normal!important;font-style:normal!important')
        # Drift by margin and baseline, never by positioning: a positioned element is painted in a
        # later layer, and the PDF's text would come out in another order than doc_text.
        if hand["whole"]:  # a handwritten letter: every line in the writer's hand
            rules.append(f'main.doc,main.doc *{{font-family:"{hand["font"]}",cursive!important;'
                         f'color:{INKS[hand["ink"]]}!important;font-weight:normal!important;font-style:normal!important}}')
            rules.append(f'main.doc{{font-size:{hand["scale"] * 10.2:.2f}pt}}')
        else:  # a form: the entries the claimant wrote in
            targets = ".kv .v, table.items td.a, ul.bl li, section.sec.text .sbody p.ln"
            rules.append(f"{targets}{{{style}}}")
            # Nothing inside an entry is bold or italic: a hand has no bold face, and Chromium would
            # fake one and embed it as a Type3 font, which is not a vendored font.
            inner = ", ".join(f"{t} *" for t in targets.split(", "))
            rules.append(f"{inner}{{font-weight:normal!important;font-style:normal!important}}")
    if p.get("paper"):
        # No printed letterhead mark on a handwritten page. Its templates put no text in the
        # header, so hiding it removes no word of doc_text.
        rules.append("main.doc header.lh{display:none}" + _PAPER_CSS[p["paper"]])
    if "signature" in p:
        sig = base64.b64encode(signature_png(p["signature"])).decode()
        # An empty in-flow box with the scrawl as its background: an image, never text, and not
        # positioned, so the line's text keeps its place in the PDF's reading order. Its negative
        # margin lets the words run on beneath it, as a signature crosses what is printed.
        rules.append(f'p.ln.signature::before{{content:"";display:inline-block;width:1.9in;height:0.5in;'
                     f'margin-right:-1.9in;vertical-align:0.02in;'
                     f'background:url(data:image/png;base64,{sig}) no-repeat left bottom/contain}}')
    return "".join(rules)


def overlay(p: dict[str, Any]) -> str:
    s = p["stamp"]
    png = base64.b64encode(stamp_png(s)).decode()
    return (f'<img class="icm-stamp" alt="" style="top:{s["top"]}in;right:{s["right"]}in;width:2.1in" '
            f'src="data:image/png;base64,{png}">')


#: A date stamp's month, fixed: ``%b`` follows the process locale, which would change the stamp's
#: text and the PDF bytes of the same plan from one machine to another.
_MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def stamp_date(d: date) -> str:
    """A received stamp's date line (``MAR 05 2024``), the same under every locale."""
    return f"{_MONTHS[d.month - 1]} {d.day:02d} {d.year}"


def stamp_png(s: dict[str, Any]) -> bytes:
    """A mailroom date stamp: a ruled box, RECEIVED, the date, with uneven ink."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    rng = np.random.default_rng(s["seed"])
    w, h = 630, 250
    img = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(img)
    bold = ImageFont.truetype(str(FONTS / "LiberationSans-Bold.ttf"), 86)
    small = ImageFont.truetype(str(FONTS / "LiberationSans-Bold.ttf"), 52)
    draw.rounded_rectangle([8, 8, w - 8, h - 8], radius=22, outline=255, width=10)
    draw.text((w / 2, 82), "RECEIVED", font=bold, fill=255, anchor="mm")
    draw.text((w / 2, 178), stamp_date(date.fromisoformat(s["date"])), font=small, fill=255, anchor="mm")
    a = np.asarray(img, dtype=np.float32) / 255.0
    a *= rng.uniform(0.55, 1.0, a.shape) * (rng.random(a.shape) > 0.08)  # ink does not take evenly
    color = STAMP_INKS[s["ink"]]
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[..., :3] = color
    rgba[..., 3] = (a * 210).astype(np.uint8)
    out = Image.fromarray(rgba, "RGBA").rotate(s["angle"], resample=Image.Resampling.BICUBIC, expand=True)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def signature_png(s: dict[str, Any]) -> bytes:
    """A scrawled signature: a few connected loops and a trailing flourish."""
    import numpy as np
    from PIL import Image, ImageDraw

    rng = np.random.default_rng(s["seed"])
    w, h = 300, 80
    img = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    ink = tuple(int(INKS[s["ink"]][i:i + 2], 16) for i in (1, 3, 5)) + (235,)
    t = np.linspace(0, 1, 400)
    loops = rng.integers(4, 8)
    x = 20 + t * (w * 2 - 80) + 18 * np.sin(t * loops * 2 * np.pi + rng.uniform(0, 3))
    y = h + 30 * np.sin(t * loops * 4 * np.pi) * np.exp(-t * rng.uniform(0.2, 1.5)) + 18 * (t - 0.5) * rng.uniform(-1, 1)
    points = list(zip(x.tolist(), y.tolist()))
    draw.line(points, fill=ink, width=4, joint="curve")
    fx = np.linspace(x[-1], x[-1] - rng.uniform(150, 320), 60)
    fy = y[-1] + 25 + 6 * np.sin(np.linspace(0, np.pi, 60))
    draw.line(list(zip(fx.tolist(), fy.tolist())), fill=ink, width=3, joint="curve")
    out = img.resize((w, h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=False)
    return buf.getvalue()
