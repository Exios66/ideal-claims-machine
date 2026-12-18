"""Fill noise (spec section 9, layer 2): paper documents with handwritten entries, a signature and
a RECEIVED stamp, drawn in the PDF and page images without changing a word of the text."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
from pydantic import ValidationError

from icm.audit.contract import audit
from icm.config import GenConfig
from icm.export.mailroom import write_dataset
from icm.noise import fill, image

playwright = pytest.importorskip("playwright.sync_api", reason="the render extra is not installed")

from .test_render import _browser_available  # noqa: E402

pytestmark = pytest.mark.skipif(not _browser_available(), reason="no Chromium for Playwright")

LINES = {lob: 1.0 for lob in ("auto", "property", "liability", "workers_comp", "life", "travel")}
CFG = GenConfig(n_claims=8, seed=13, renditions=["text", "pdf", "png"], lob_weights=LINES, fill_noise_rate=0.8)


@pytest.fixture(scope="module")
def paper(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("paper")
    write_dataset(CFG, out)
    return out


@pytest.fixture(scope="module")
def digital(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("digital")
    write_dataset(CFG.model_copy(update={"fill_noise_rate": 0.0}), out)
    return out


def _records(root: Path) -> list[dict]:
    return [json.loads(line) for line in (root / "renditions.jsonl").read_text().splitlines()]


def test_paper_documents_pass_the_audit(paper):
    """The audit checks every PDF states exactly doc_text and uses only vendored fonts."""
    assert audit(paper) == []


def test_fill_noise_never_changes_the_text_or_the_labels(paper, digital):
    for name in ("default.jsonl", "ground_truth.jsonl", "extended.jsonl", "bundles_ground_truth.jsonl"):
        assert (paper / name).read_bytes() == (digital / name).read_bytes(), name


def test_only_what_the_claimant_sends_arrives_on_paper(paper, digital):
    from icm.export.bundles import SUBMISSION_ROLES

    filled = [r for r in _records(paper) if "fill_noise" in r]
    assert filled
    for record in _records(paper):
        planned = record.get("fill_noise")
        if planned is None:
            continue
        assert record["group_role"] in SUBMISSION_ROLES
        assert ("hand" in planned) == (record["group_role"] in fill.WRITTEN)
        assert "stamp" in planned
    assert any("hand" in r["fill_noise"] for r in filled) and any("hand" not in r["fill_noise"] for r in filled)
    # a filled document's PDF differs from its born-digital twin; carrier letters never change
    clean = {r["filename"]: r for r in _records(digital)}
    for record in _records(paper):
        same = record["pdf"]["sha256"] == clean[record["filename"]]["pdf"]["sha256"]
        if "fill_noise" in record:
            assert not same, record["filename"]


def test_handwriting_uses_a_vendored_hand(paper):
    from pypdf import PdfReader

    hands = set()
    for record in _records(paper):
        if "hand" not in record.get("fill_noise", {}):
            continue
        for page in PdfReader(paper / record["pdf"]["path"]).pages:
            for ref in page.get("/Resources", {}).get("/Font", {}).values():
                name = str(ref.get_object().get("/BaseFont", "")).lstrip("/").split("+")[-1]
                if name in ("Caveat-Regular", "Kalam-Regular", "PatrickHand-Regular", "IndieFlower"):
                    hands.add(name)
    assert hands


def test_same_paper_same_bytes(paper, tmp_path):
    write_dataset(CFG, tmp_path)
    for record in _records(paper):
        assert (tmp_path / record["pdf"]["path"]).read_bytes() == (paper / record["pdf"]["path"]).read_bytes()


def test_marks_are_reproducible_images():
    plan = fill.plan("claim_form", __import__("datetime").date(2026, 11, 1), random.Random(5))
    assert fill.stamp_png(plan["stamp"]) == fill.stamp_png(plan["stamp"])
    assert fill.signature_png(plan["signature"]) == fill.signature_png(plan["signature"])
    assert plan["stamp"]["date"] > "2026-11-01", "a document is stamped after it was sent"


def test_paper_handling_marks_the_scan():
    from PIL import Image

    blank = Image.new("L", (850, 1100), 255)
    marked = image._handle(blank, {"folds": [0.33, 0.66], "staple": 40.0, "holes": 3})
    assert marked.getextrema()[0] < 100 and blank.getextrema() == (255, 255)
    assert image._handle(blank, {}) is blank


def test_fill_noise_needs_the_pdf():
    with pytest.raises(ValidationError, match="add the pdf rendition"):
        GenConfig(fill_noise_rate=0.5)


def test_the_received_stamp_date_does_not_follow_the_locale():
    """The stamp's month was ``%b``, which follows the process locale (``MÄR`` under de_DE), so
    the same plan rendered different text and PDF bytes on another machine."""
    import locale
    from datetime import date

    from icm.noise.fill import stamp_date

    english = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    assert [stamp_date(date(2024, m, 5)) for m in range(1, 13)] == [f"{m} 05 2024" for m in english]
    saved = locale.setlocale(locale.LC_TIME)
    for name in ("de_DE.UTF-8", "fr_FR.UTF-8", "es_ES.UTF-8"):
        try:
            locale.setlocale(locale.LC_TIME, name)
        except locale.Error:
            continue
        try:
            assert stamp_date(date(2024, 3, 5)) == "MAR 05 2024"
            assert stamp_date(date(2024, 12, 5)) == "DEC 05 2024"
        finally:
            locale.setlocale(locale.LC_TIME, saved)
