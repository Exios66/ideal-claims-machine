"""Scanned image grades Q2–Q5 (spec section 9): degraded page images shipped, doc_text read from
them by real OCR, labels aligned to what OCR read, the marking band never read as text, and
the same claims at every grade."""

from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

import pytest
from icm.audit.contract import audit
from icm.config import GenConfig
from icm.export.mailroom import write_dataset
from icm.generate import generate_claim
from icm.noise import image
from icm.noise.text import EMPTY_CAUSE, Degraded, _span_status, relabel
from pydantic import ValidationError


def _scans_available() -> bool:
    """Chromium and tesseract, needed only by the tests that render and OCR a page."""
    if not shutil.which("tesseract"):
        return False
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    try:
        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:  # noqa: BLE001 - any launch failure means no browser
        return False


needs_scan = pytest.mark.skipif(
    not _scans_available(), reason="scanned grades need Playwright Chromium and tesseract")

CFG = GenConfig(n_claims=2, seed=7, defect_rate=0.5, renditions=["text", "pdf", "png"],
                lob_weights={"auto": 1.0, "workers_comp": 1.0}, bundles=["claim_file"])
SCANNED = ("Q2", "Q3", "Q4", "Q5")


@pytest.fixture(scope="module")
def scans(tmp_path_factory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("scans")
    out = {}
    for grade in ("Q1", *SCANNED):
        out[grade] = root / grade
        write_dataset(CFG.model_copy(update={"image_grade": grade}), out[grade])
    return out


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.mark.parametrize("grade", SCANNED)
@needs_scan
def test_every_scanned_grade_passes_the_audit(scans, grade):
    assert audit(scans[grade]) == []


@pytest.mark.parametrize("grade", SCANNED)
@needs_scan
def test_scans_are_paired_with_the_born_digital_set(scans, grade):
    from icm.render.to_pdf import pdf_text

    assert (scans[grade] / "claims.jsonl").read_bytes() == (scans["Q1"] / "claims.jsonl").read_bytes()
    ours, clean = _read(scans[grade] / "renditions.jsonl"), _read(scans["Q1"] / "renditions.jsonl")
    assert [r["filename"] for r in ours] == [r["filename"] for r in clean]
    for scan, born in zip(ours, clean):
        # the PDF is the same born-digital document (its metadata names the config, so bytes differ)
        assert pdf_text((scans[grade] / scan["pdf"]["path"]).read_bytes()) == \
            pdf_text((scans["Q1"] / born["pdf"]["path"]).read_bytes())
        assert len(scan["pages"]) == len(born["pages"])
        assert {p["grade"] for p in scan["pages"]} == {grade}
        assert all(f"/{grade}/" in p["path"] for p in scan["pages"])
        assert scan["clean_text"] == next(r["doc_text"] for r in _read(scans["Q1"] / "default.jsonl")
                                          if r["filename"] == scan["filename"])
    rows = _read(scans[grade] / "default.jsonl")
    assert {r["metadata"]["icm_quality_grade"] for r in rows} == {grade}


@pytest.mark.parametrize("grade", SCANNED)
@needs_scan
def test_the_marking_band_is_never_read_as_text(scans, grade):
    for row in _read(scans[grade] / "default.jsonl"):
        assert "SYNTHETIC" not in row["doc_text"].upper() and "claims-machine" not in row["doc_text"]


@needs_scan
def test_ocr_text_is_what_the_pipeline_gets_and_labels_follow_it(scans):
    rows = {r["filename"]: r for r in _read(scans["Q3"] / "default.jsonl")}
    clean = {r["filename"]: r["clean_text"] for r in _read(scans["Q3"] / "renditions.jsonl")}
    differs = 0
    for record in _read(scans["Q3"] / "extended.jsonl"):
        text = rows[record["filename"]]["doc_text"]
        differs += text != clean[record["filename"]]
        for label in record["fields"].values():
            for (start, end), printed in zip(label["spans"], label["as_printed"]):
                assert text[start:end] == printed
        assert set(record["scan_noise"]) >= {"completeness", "extractability", "statuses", "params"}
    assert differs, "OCR reproduced every document exactly, so nothing was read from the images"


@needs_scan
def test_scanned_pages_are_degraded_images(scans):
    from PIL import Image

    q1, q4 = _read(scans["Q1"] / "renditions.jsonl")[0], _read(scans["Q4"] / "renditions.jsonl")[0]
    clean = Image.open(scans["Q1"] / q1["pages"][0]["path"])
    fax = Image.open(scans["Q4"] / q4["pages"][0]["path"])
    assert clean.mode == "RGB" and fax.mode == "1", "a fax is bilevel"
    assert q4["image_noise"]["dpi"] == 200 and fax.width == round(8.5 * 200)


@needs_scan
def test_same_scan_same_bytes(scans, tmp_path):
    write_dataset(CFG.model_copy(update={"image_grade": "Q5"}), tmp_path)
    for name in ("default.jsonl", "ground_truth.jsonl", "extended.jsonl", "renditions.jsonl"):
        assert (tmp_path / name).read_bytes() == (scans["Q5"] / name).read_bytes(), name


@needs_scan
def test_manifest_records_the_ocr_engine(scans):
    manifest = json.loads((scans["Q3"] / "manifest.json").read_text())
    assert manifest["ocr_engine"]["engine"].startswith("tesseract ")
    assert "ocr_engine" not in json.loads((scans["Q1"] / "manifest.json").read_text())


@needs_scan
def test_scanned_truth_scores_perfectly_under_dojo(scans):
    pytest.importorskip("mailroom_dojo.field_scoring", reason="mailroom-dojo not installed")
    from icm.export.mailroom import decode_gt_fields
    from icm.schema import contract
    from mailroom_dojo.field_scoring import score_extraction
    from mailroom_dojo.profile import load_scoring_profile

    from .test_mailroom_dojo import CLIENT

    if not (CLIENT / "scoring.yaml").is_file():
        pytest.skip("mailroom-dojo checkout not available")
    profile = load_scoring_profile(CLIENT / "scoring.yaml")
    for grade in ("Q4", "Q5"):
        text = {r["filename"]: r["doc_text"] for r in _read(scans[grade] / "default.jsonl")}
        for row in _read(scans[grade] / "ground_truth.jsonl"):
            truth = decode_gt_fields(row["gt_fields"])
            result = score_extraction(profile, contract.DOC_TYPE, truth, truth, doc_text=text[row["filename"]],
                                      subclass=row["expected_subclass"])
            if result.overall_score is None:  # OCR left nothing to score
                assert row["review_expected"] == "true", row["filename"]
                continue
            assert result.overall_score == 1.0, (grade, row["filename"], result.field_scores)


# --- units -----------------------------------------------------------------------------------


def test_alignment_of_an_exact_read_is_clear_everywhere():
    doc = generate_claim(CFG, 0).documents[0]
    scanned, record = relabel(doc, image.align(doc.doc_text, doc.doc_text, {}))
    assert scanned.fields == doc.fields or all(
        scanned.fields[n].status == doc.fields[n].status for n in doc.fields)
    assert record["completeness"] == record["extractability"] == 1.0 and not record["review_expected"]


def test_a_value_read_in_another_column_is_found_where_ocr_put_it():
    doc = next(d for d in generate_claim(CFG, 0).documents if d.group_role == "claim_form")
    number = doc.fields["claim_number"].value
    # OCR read the claim number at the end, out of its place
    read = doc.doc_text.replace(number, "") + "\n" + number
    scanned, _ = relabel(doc, image.align(doc.doc_text, read, {}))
    label = scanned.fields["claim_number"]
    assert label.status == "clear" and label.presence == "populated"
    assert all(read[s:e] == number for s, e in label.spans)


def test_a_page_ocr_cannot_read_goes_to_review_as_an_empty_document():
    doc = next(d for d in generate_claim(CFG, 0).documents if d.group_role == "claim_form")
    scanned, record = relabel(doc, image.align(doc.doc_text, "", {}))
    assert scanned.doc_text == "" and record["review_expected"] and record["review_reason"] == EMPTY_CAUSE
    assert all(f.status in ("unreadable", "absent", "clear") for f in scanned.fields.values())
    assert all(f.presence != "populated" or not doc.fields[n].spans for n, f in scanned.fields.items())


def test_grade_parameters_are_drawn_per_document_and_reproducible():
    a = image.params_for("Q4", random.Random(1))
    assert a == image.params_for("Q4", random.Random(1)) and a != image.params_for("Q4", random.Random(2))
    assert image.params_for("Q1", random.Random(1)) == {}


def test_image_grade_is_validated():
    with pytest.raises(ValidationError, match="image_grade must be one of"):
        GenConfig(image_grade="Q9")
    with pytest.raises(ValidationError, match="needs renditions"):
        GenConfig(image_grade="Q3")
    with pytest.raises(ValidationError, match="needs renditions"):
        GenConfig(image_grade="Q3", renditions=["text", "pdf", "png"], text_grade="T2")


def test_a_moved_value_is_not_read_from_inside_a_longer_token():
    clean = "Claim 100 filed"
    start = clean.index("100")
    buried = Degraded("reference 1000 only", [-1] * len(clean), {}, search_moved=True)
    status, _ = _span_status(clean, buried, start, start + 3)
    assert status != "clear"
    placed = Degraded("the number landed here\n100", [-1] * len(clean), {}, search_moved=True)
    status, span = _span_status(clean, placed, start, start + 3)
    assert status == "clear" and placed.text[span[0]:span[1]] == "100"
    twice = Degraded("100\n100", [-1] * len(clean), {}, search_moved=True)
    status, _ = _span_status(clean, twice, start, start + 3)
    assert status != "clear"
