"""Capture noise on page images, the Q1–Q5 grades of spec section 9, and OCR text read from them.

A scanned grade renders each page at 300 dpi, degrades it the way paper is degraded on its way
in, and ships the degraded page images. The document's ``doc_text`` is then what OCR
(Tesseract) actually reads from those images, never a simulation of it:

- Q1: born-digital pages (the default; the text is the clean text).
- Q2: a clean 300 dpi office scan: a slight tilt, paper tone, sensor noise.
- Q3: a typical mailroom scan at 200 dpi: skew, light blur, speckle.
- Q4: a fax: about 200 dpi (half that vertically in standard mode), bilevel, streaks.
- Q5: a phone photo: tilt, uneven light, blur, heavy compression.

Labels follow the OCR text by aligning it with the clean text (``align``): each clean character
is mapped to the OCR character it was read as, and the fields are graded exactly as text noise
grades them (``icm.noise.text.relabel``). OCR reads a two-column form row by row, so a value
can move; a value the alignment misses but OCR printed exactly is found where it is.

The synthetic-marking band stays on every shipped page. OCR reads a twin of each page with the
band blanked before degradation and degraded with the same draws, so the band never becomes
text (spec section 12).
"""

from __future__ import annotations

import difflib
import io
import os
import random
import shutil
import subprocess
from typing import Any

from .text import Degraded

GRADES = ("Q1", "Q2", "Q3", "Q4", "Q5")
#: Pages are rasterised at this resolution before degradation.
SCAN_DPI = 300
#: The marking band lies within this distance of the page's left edge (0.4in-0.7in, doc.css).
BAND_EDGE_IN = 0.85
TESSERACT_ARGS = ("--psm", "4", "-l", "eng")


def tesseract_version() -> str:
    if not shutil.which("tesseract"):
        return ""
    out = subprocess.run(["tesseract", "--version"], capture_output=True, text=True, check=True)
    return (out.stdout or out.stderr).splitlines()[0].strip()


def params_for(grade: str, rng: random.Random) -> dict[str, Any]:
    """The capture of ``grade`` and its strengths, drawn for one document."""
    if grade == "Q1":
        return {}
    p: dict[str, Any] = {"seed": rng.getrandbits(32)}
    if grade == "Q2":
        p |= {"dpi": 300, "angle": round(rng.uniform(-0.4, 0.4), 3), "paper": rng.randint(238, 250),
              "noise": round(rng.uniform(2, 5), 2)}
    elif grade == "Q3":
        p |= {"dpi": 200, "angle": round(rng.uniform(-1.5, 1.5), 3), "paper": rng.randint(225, 245),
              "noise": round(rng.uniform(5, 9), 2), "blur": round(rng.uniform(0.3, 0.7), 2),
              "speckle": round(rng.uniform(0.0005, 0.002), 5)}
    elif grade == "Q4":
        # standard mode transmits half the vertical resolution of fine mode (about 200 x 100 dpi)
        p |= {"dpi": 200, "fax_mode": rng.choice(["fine", "standard", "standard"]),
              "angle": round(rng.uniform(-1.0, 1.0), 3), "threshold": rng.randint(150, 185),
              "speckle": round(rng.uniform(0.001, 0.003), 5), "streaks": rng.randint(2, 6)}
    elif grade == "Q5":
        p |= {"dpi": 200, "angle": round(rng.uniform(-3.0, 3.0), 3), "light": round(rng.uniform(0.12, 0.3), 3),
              "blur": round(rng.uniform(0.5, 0.9), 2), "jpeg": rng.randint(35, 60),
              "noise": round(rng.uniform(3, 6), 2)}
    else:
        raise ValueError(f"unknown image grade {grade!r}")
    # Handling: a letter folded in three for its envelope, a staple, holes punched for a binder.
    chance = {"Q2": (0.2, 0.2, 0.1), "Q3": (0.5, 0.5, 0.3), "Q4": (0.3, 0.3, 0.1), "Q5": (0.7, 0.3, 0.1)}[grade]
    if rng.random() < chance[0]:
        p["folds"] = sorted(round(rng.uniform(0.3, 0.37) * k, 3) for k in (1, 2))  # page fractions
    if rng.random() < chance[1]:
        p["staple"] = round(rng.uniform(25, 60), 1)  # degrees
    if rng.random() < chance[2]:
        p["holes"] = rng.choice((2, 3))
    return p


def degrade_page(png: bytes, p: dict[str, Any], page: int, *, blank_band: bool = False) -> bytes:
    """One page at 300 dpi, degraded by ``p``; returns PNG bytes at the grade's resolution."""
    import numpy as np
    from PIL import Image, ImageFilter

    rng = np.random.default_rng([p["seed"], page])
    image = Image.open(io.BytesIO(png)).convert("L")
    if blank_band:
        edge = int(BAND_EDGE_IN * SCAN_DPI)
        image.paste(255, (0, 0, edge, image.height))
    image = _handle(image, p)
    image = image.rotate(p["angle"], resample=Image.Resampling.BICUBIC, fillcolor=255)
    scale = p["dpi"] / SCAN_DPI
    if scale != 1:
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    if p.get("fax_mode") == "standard":  # every other scan line is lost, then shown doubled
        height = image.height
        image = image.resize((image.width, height // 2), Image.Resampling.BOX)
        image = image.resize((image.width, height), Image.Resampling.NEAREST)
    a = np.asarray(image, dtype=np.float32)
    if "paper" in p:  # paper tone: white becomes the paper's grey
        a = a * (p["paper"] / 255.0)
    if "light" in p:  # uneven light: a gradient across the page, as from a lamp to one side
        h, w = a.shape
        gx = np.linspace(1.0, 1.0 - p["light"], w, dtype=np.float32)
        gy = np.linspace(1.0 - p["light"] / 3, 1.0, h, dtype=np.float32)
        a = a * gy[:, None] * gx[None, :]
    if "noise" in p:
        a = a + rng.normal(0, p["noise"], a.shape).astype(np.float32)
    image = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "L")
    if "blur" in p:
        image = image.filter(ImageFilter.GaussianBlur(p["blur"]))
    a = np.asarray(image).copy()
    if "speckle" in p:
        mask = rng.random(a.shape) < p["speckle"]
        a[mask] = np.where(rng.random(int(mask.sum())) < 0.5, 0, 255).astype(np.uint8)
    if "threshold" in p:
        a = np.where(a < p["threshold"], 0, 255).astype(np.uint8)
    if "streaks" in p:  # fax streaks: thin horizontal lines, dark or dropped out
        h, w = a.shape
        for _ in range(p["streaks"]):
            y = int(rng.integers(0, h - 2))
            x0 = int(rng.integers(0, w // 2))
            x1 = int(rng.integers(x0 + w // 8, w))
            a[y:y + int(rng.integers(1, 3)), x0:x1] = 0 if rng.random() < 0.6 else 255
    image = Image.fromarray(a, "L")
    if "jpeg" in p:
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=p["jpeg"])
        image = Image.open(io.BytesIO(buf.getvalue())).convert("L")
    if "threshold" in p:
        image = image.convert("1", dither=Image.Dither.NONE)
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=False, dpi=(p["dpi"], p["dpi"]))
    return out.getvalue()


def _handle(image: Any, p: dict[str, Any]) -> Any:
    """Folds, a staple and punch holes on the 300 dpi page, before it is scanned."""
    from PIL import ImageDraw

    if not {"folds", "staple", "holes"} & set(p):
        return image
    image = image.copy()
    draw = ImageDraw.Draw(image)
    w, h = image.size
    for fraction in p.get("folds", ()):
        y = int(h * fraction)
        draw.line([(0, y), (w, y)], fill=150, width=3)  # the crease's shadow
        draw.line([(0, y + 3), (w, y + 3)], fill=235, width=2)  # and its lit edge
    if "staple" in p:
        import math

        cx, cy, half = int(0.45 * SCAN_DPI), int(0.35 * SCAN_DPI), int(0.22 * SCAN_DPI)
        dx, dy = half * math.cos(math.radians(p["staple"])), half * math.sin(math.radians(p["staple"]))
        draw.line([(cx - dx, cy - dy), (cx + dx, cy + dy)], fill=60, width=9)
    for k in range(p.get("holes", 0)):
        cy = int(h * ((k + 1) / (p["holes"] + 1)))
        r = int(0.125 * SCAN_DPI)
        draw.ellipse([int(0.25 * SCAN_DPI) - r, cy - r, int(0.25 * SCAN_DPI) + r, cy + r], fill=40)
    return image


def ocr(png: bytes) -> str:
    """What Tesseract reads from one page image. Single-threaded, so the text is reproducible."""
    if not shutil.which("tesseract"):
        raise RuntimeError("scanned image grades need the tesseract binary (apt install tesseract-ocr)")
    out = subprocess.run(["tesseract", "stdin", "stdout", *TESSERACT_ARGS], input=png, capture_output=True,
                         check=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    return out.stdout.decode("utf-8").replace("\f", "").strip("\n")


def align(clean: str, read: str, params: dict[str, Any]) -> Degraded:
    """Map each clean character to the OCR character it was read as (-1 when not read)."""
    new_pos = [-1] * len(clean)
    matcher = difflib.SequenceMatcher(None, clean, read, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                new_pos[i1 + k] = j1 + k
    return Degraded(read, new_pos, params, search_moved=True)
