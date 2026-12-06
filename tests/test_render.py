"""Rendered PDFs and page images: they state exactly the words of doc_text, carry the synthetic
marking as an image, use only the vendored fonts, record provenance, and are reproducible."""

import hashlib
import json
from pathlib import Path

import pytest
from icm.audit.contract import audit
from icm.config import GenConfig
from icm.export.mailroom import write_dataset

playwright = pytest.importorskip("playwright.sync_api", reason="the render extra is not installed")


def _browser_available() -> bool:
    try:
        with playwright.sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:  # noqa: BLE001 - any failure to launch means there is no usable browser
        return False


pytestmark = pytest.mark.skipif(not _browser_available(), reason="no Chromium for Playwright")

from .conftest import LOBS

CFG = GenConfig(n_claims=10, seed=11, defect_rate=0.7, renditions=["text", "pdf", "png"],
                lob_weights={lob: 1.0 for lob in LOBS})


@pytest.fixture(scope="module")
def rendered(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("rendered")
    write_dataset(CFG, out)
    return out


def _records(root: Path) -> list[dict]:
    return [json.loads(line) for line in (root / "renditions.jsonl").read_text().splitlines()]


def test_rendered_dataset_passes_the_audit(rendered):
    assert audit(rendered) == []


def test_every_document_has_a_pdf_and_page_images(rendered):
    records = _records(rendered)
    filenames = [json.loads(line)["filename"] for line in (rendered / "default.jsonl").read_text().splitlines()]
    assert [r["filename"] for r in records] == filenames
    assert all(r["pages"] and (rendered / r["pdf"]["path"]).stat().st_size > 0 for r in records)


def test_marking_band_is_not_text(rendered):
    from icm.render.to_pdf import pdf_text

    for record in _records(rendered):
        text = " ".join(pdf_text((rendered / record["pdf"]["path"]).read_bytes()))
        assert "SYNTHETIC" not in text and "ideal-claims-machine" not in text


def test_audit_catches_a_pdf_that_says_something_else(rendered, tmp_path):
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(rendered, copy)
    first, second = _records(copy)[:2]
    # Swap two documents' PDFs and fix the recorded hashes, so only the content check can fail.
    a, b = copy / first["pdf"]["path"], copy / second["pdf"]["path"]
    data_a, data_b = a.read_bytes(), b.read_bytes()
    a.write_bytes(data_b)
    b.write_bytes(data_a)
    lines = (copy / "renditions.jsonl").read_text().splitlines()
    fixed = []
    for line in lines:
        record = json.loads(line)
        record["pdf"]["sha256"] = hashlib.sha256((copy / record["pdf"]["path"]).read_bytes()).hexdigest()
        fixed.append(json.dumps(record, ensure_ascii=False, sort_keys=True))
    (copy / "renditions.jsonl").write_text("".join(f + "\n" for f in fixed))
    findings = [f for f in audit(copy) if "does not state exactly the words" in f]
    assert len(findings) == 2


def test_audit_reports_a_missing_pdf_instead_of_raising(rendered, tmp_path):
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(rendered, copy)
    record = _records(copy)[0]
    (copy / record["pdf"]["path"]).unlink()
    findings = audit(copy)
    assert f"{record['filename']}: pdf is missing" in findings


def test_audit_catches_words_in_another_order(rendered, tmp_path):
    """The same words in a different order are a different document."""
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(rendered, copy)
    path = copy / "default.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    lines = rows[0]["doc_text"].split("\n")
    rows[0]["doc_text"] = "\n".join(lines[1:] + lines[:1])
    path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))
    findings = [f for f in audit(copy) if "does not state exactly the words" in f]
    assert findings == [f"{rows[0]['filename']}: pdf text does not state exactly the words of doc_text in order (first difference at word 0)"]


def test_pdf_metadata_is_pinned_and_states_provenance(rendered):
    from pypdf import PdfReader

    record = _records(rendered)[0]
    meta = PdfReader(rendered / record["pdf"]["path"]).metadata
    assert meta["/CreationDate"] == meta["/ModDate"] == "D:20261201000000Z"
    assert "synthetic" in meta["/Keywords"] and "Not a real insurance claim" in meta["/Subject"]


def test_same_config_same_pdf_and_png_bytes(rendered, tmp_path):
    again = tmp_path / "again"
    write_dataset(CFG, again)
    for record in _records(rendered):
        for rel in [record["pdf"]["path"], *(p["path"] for p in record["pages"])]:
            assert (rendered / rel).read_bytes() == (again / rel).read_bytes(), rel


def test_gallery_lists_every_document_with_its_labels(rendered, tmp_path):
    from icm.gallery.build import build_gallery

    summary = build_gallery(rendered, tmp_path / "gallery", include_pdfs=True)
    data = json.loads((tmp_path / "gallery" / "data.js").read_text().removeprefix("window.ICM_DATA=").rstrip(";\n"))
    assert summary["documents"] == len(data["docs"]) == len(_records(rendered))
    assert summary["labels"]["needs_annotation"] == 0
    for doc in data["docs"]:
        assert len(doc["fields"]) == 17 and doc["images"]
        assert all((tmp_path / "gallery" / im["full"]).exists() for im in doc["images"])
        assert (tmp_path / "gallery" / doc["pdf"]).exists()
    assert (tmp_path / "gallery" / "contact_sheet.pdf").exists()
    # every claim file links its two packages, each a PDF of all its documents
    assert set(data["packages"]) == {d["matter"] for d in data["docs"]}
    for packages in data["packages"].values():
        assert [p["kind"] for p in packages] == ["claim_submission", "claim_file"]
        assert all((tmp_path / "gallery" / p["pdf"]).exists() for p in packages)


def test_package_pdf_is_its_documents_in_order(rendered):
    from pypdf import PdfReader

    records = {r["document_id"]: r for r in _records(rendered)}
    for bundle in (json.loads(line) for line in (rendered / "bundles.jsonl").read_text().splitlines()):
        reader = PdfReader(rendered / bundle["pdf"]["path"])
        parts = [records[d["document_id"]] for d in bundle["documents"]]
        assert len(reader.pages) == sum(len(p["pages"]) for p in parts) == len(bundle["pages"])
        assert bundle["pages"] == [page for p in parts for page in p["pages"]]
        from icm.render.to_pdf import PROVENANCE_SUBJECT

        assert reader.metadata["/Subject"] == PROVENANCE_SUBJECT


def test_audit_reports_rendered_files_it_cannot_index(rendered, tmp_path):
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(rendered, copy)
    lines = (copy / "renditions.jsonl").read_text().splitlines()
    (copy / "renditions.jsonl").write_text("".join(line + "\n" for line in lines[1:]))
    assert any("renditions.jsonl has no record for 1 document" in f for f in audit(copy))
    (copy / "renditions.jsonl").unlink()
    assert "renditions.jsonl is missing: the rendered PDFs and page images cannot be audited" in audit(copy)


def test_renderer_stops_playwright_when_the_browser_fails_to_start(monkeypatch):
    from icm.render import to_pdf

    stopped = []

    class Driver:
        class chromium:
            @staticmethod
            def launch():
                raise RuntimeError("no browser")

        def stop(self):
            stopped.append(True)

    class Factory:
        def start(self):
            return Driver()

    monkeypatch.setattr(playwright, "sync_playwright", lambda: Factory())
    with pytest.raises(RuntimeError, match="no browser"), to_pdf.PdfRenderer():
        pass
    assert stopped == [True]


def test_standalone_field_keeps_its_indent():
    from icm.render.layout import KV, F
    from icm.render.to_html import _kv_cell

    assert 'style="padding-left:2ch"' in _kv_cell(KV("Total", [F("claimed_amount", "$1.00")], indent="  "), "form")
    assert "style=" not in _kv_cell(KV("Total", [F("claimed_amount", "$1.00")]), "form")


def test_gallery_shows_every_class_its_set_and_the_dfe_archive(tmp_path):
    """A mixed dataset (claim files, the other bin, typed and handwritten correspondence): each
    document lists its own class's fields, its set and how it was written; claim files alone
    count as claim files and carry their nested archive package."""
    from icm import splits
    from icm.classes import spec_for
    from icm.config import CorrespondenceMailConfig, OtherMailConfig
    from icm.gallery.build import build_gallery

    cfg = GenConfig(n_claims=3, seed=13, defect_rate=0.7, renditions=["text", "pdf", "png"],
                    splits=splits.SplitConfig(split_id="icm-test"),
                    other_mail=OtherMailConfig(n_matters=6),
                    correspondence_mail=CorrespondenceMailConfig(n_matters=6, handwritten_rate=0.5))
    write_dataset(cfg, tmp_path / "data")
    summary = build_gallery(tmp_path / "data", tmp_path / "gallery")
    data = json.loads((tmp_path / "gallery" / "data.js").read_text().removeprefix("window.ICM_DATA=").rstrip(";\n"))
    docs = data["docs"]
    assert set(summary["by_class"]) == {"insurance_claim", "other", "correspondence"}
    assert summary["labels"]["needs_annotation"] == 0
    for doc in docs:
        assert [f["name"] for f in doc["fields"]] == list(spec_for(doc["class"]).field_types), doc["filename"]
        assert doc["set"] in ("dev", "calibration", "heldout") and doc["images"]
        assert bool(doc["line"]) == (doc["stream"] == "claims")
    assert {d["handwritten"] for d in docs if d["class"] == "correspondence"} == {"typed", "handwritten"}
    claim_files = {d["matter"] for d in docs if d["stream"] == "claims"}
    assert summary["claim_files"] == len(claim_files) == 3
    assert set(data["archive"]) == claim_files
    role = {d["id"]: d["group_role"] for d in docs}
    for matter, package in data["archive"].items():
        assert role[package["parent"]["document_id"]] == "claim_form"
        assert {d["document_id"] for d in [package["parent"], *package["attachments"]]} <= {
            d["id"] for d in docs if d["matter"] == matter}
