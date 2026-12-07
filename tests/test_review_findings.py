"""Findings from the repository-wide review before the first published release, each held as a
rule: a document of any class that noise leaves without a core field goes to review; the
held-out hand never writes on dev or calibration paper; the Hub keeps every row's metadata; the
audit refuses dialable phone numbers and unreserved domains, malformed labels and lost bundles."""

from __future__ import annotations

import json
import random
import shutil
from datetime import date
from pathlib import Path

import pytest
from icm import splits
from icm.audit.contract import audit, audit_fiction
from icm.classes.registry import CORRESPONDENCE
from icm.config import CorrespondenceMailConfig, GenConfig
from icm.export.mailroom import write_dataset
from icm.noise import fill
from icm.noise.image import align
from icm.noise.text import relabel

from .conftest import LOBS

T4 = GenConfig(n_claims=4, seed=61, lob_weights={lob: 1.0 for lob in LOBS}, text_grade="T4",
               correspondence_mail=CorrespondenceMailConfig(n_matters=120))


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture(scope="module")
def noisy(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("t4")
    write_dataset(T4, out)
    return out


def test_correspondence_that_loses_a_core_field_to_text_noise_goes_to_review(noisy):
    assert audit(noisy) == []
    extended = {r["filename"]: r for r in _read(noisy / "extended.jsonl")}
    lost = routed = 0
    for row in _read(noisy / "ground_truth.jsonl"):
        if row["expected"] != CORRESPONDENCE.key:
            continue
        status = {f: l.get("status", "clear") for f, l in extended[row["filename"]]["fields"].items()}
        if any(status.get(f) == "unreadable" for f in CORRESPONDENCE.core_fields):
            lost += 1
            routed += (row["review_expected"], row["expected_stage"]) == ("true", "review")
    assert lost and routed == lost


def test_a_scanned_letter_whose_ocr_loses_the_sender_goes_to_review():
    from icm.mail.correspondence import generate_correspondence

    cfg = T4.model_copy(update={"text_grade": "T0"})
    doc = next(d for m in generate_correspondence(cfg) for d in m.documents
               if d.label.fields["sender"].presence == "populated")
    sender = doc.label.fields["sender"].value
    read = doc.label.doc_text.replace(sender, "#" * len(sender))
    _, record = relabel(doc.label, align(doc.label.doc_text, read, {}), CORRESPONDENCE.core_fields)
    assert "sender" in record["unreadable_core_fields"] and record["review_expected"]
    # The claim's core fields alone, as before the fix, never see a sender.
    _, before = relabel(doc.label, align(doc.label.doc_text, read, {}))
    assert not before["review_expected"] or "sender" not in before["unreadable_core_fields"]


def test_the_held_out_hand_writes_only_on_held_out_paper():
    received = date(2026, 3, 2)
    for seed in range(400):
        assert fill.plan("claim_form", received, random.Random(seed))["hand"]["font"] != fill.HELDOUT_HAND
    hands = {fill.plan("claim_form", received, random.Random(seed), heldout=True)["hand"]["font"]
             for seed in range(400)}
    assert fill.HELDOUT_HAND in hands


def test_a_mail_row_keeps_its_metadata_through_the_hub(tmp_path):
    pq = pytest.importorskip("pyarrow.parquet", reason="pyarrow not installed")
    from icm.export.hub import export_hub

    cfg = GenConfig(n_claims=3, seed=5, lob_weights={lob: 1.0 for lob in LOBS},
                    correspondence_mail=CorrespondenceMailConfig(n_matters=12),
                    splits=splits.SplitConfig(split_id="icm-test"))
    write_dataset(cfg, tmp_path / "data")
    export_hub(tmp_path / "data", tmp_path / "hub")
    rows = [r for path in sorted((tmp_path / "hub" / "parquet" / "default").rglob("*.parquet")) for r in pq.read_table(path).to_pylist()]
    related = {r["filename"]: (r.get("metadata") or {}).get("related_document_ids") for r in rows}
    written = {r["filename"]: r["metadata"]["related_document_ids"]
               for r in _read(tmp_path / "data" / "default.jsonl") if "related_document_ids" in r["metadata"]}
    assert written and all(related[i] == v for i, v in written.items())


@pytest.mark.parametrize(("text", "found"), [
    ("Call (312) 555-0142 or write to ap@ledger.example.", []),
    ("See www.harbor-supply.test for terms.", []),
    ("Call (312) 482-0142.", ["phone number (312) 482-0142"]),
    ("Questions: 312-555-0199 or 312.555.0200", ["phone number 312.555.0200"]),
    ("Reply to j.ortiz@gmail.com", ["gmail.com"]),
    ("https://pay.acme-invoices.com/x", ["pay.acme-invoices.com"]),
])
def test_the_audit_refuses_what_could_reach_a_real_person(text, found):
    findings = audit_fiction([{"filename": "x.txt", "doc_text": text}])
    assert len(findings) == len(found) and all(f in g for f, g in zip(found, findings))


@pytest.fixture(scope="module")
def clean(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("clean")
    write_dataset(GenConfig(n_claims=3, seed=9, lob_weights={lob: 1.0 for lob in LOBS},
                            correspondence_mail=CorrespondenceMailConfig(n_matters=6)), out)
    assert audit(out) == []
    return out


def _edit(src: Path, dst: Path, name: str, change) -> Path:
    shutil.copytree(src, dst)
    rows = _read(dst / name)
    letter = next(r["filename"] for r in _read(src / "ground_truth.jsonl") if r["expected"] == CORRESPONDENCE.key)
    change(next(r for r in rows if r["filename"] == letter))
    (dst / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
    return dst


def test_the_audit_reports_a_planted_phone_number(clean, tmp_path):
    def plant(row):
        row["doc_text"] += "\nCall (415) 867-5309.\n"

    findings = audit(_edit(clean, tmp_path / "d", "default.jsonl", plant))
    assert any("(415) 867-5309 is not in the 555-0100 to 555-0199 range" in f for f in findings)


def test_the_audit_reports_malformed_class_labels_instead_of_crashing(clean, tmp_path):
    def spoil(row):
        row["gt_fields"]["gt_presence"] = "{not json"

    findings = audit(_edit(clean, tmp_path / "d", "ground_truth.jsonl", spoil))
    assert any("gt_fields do not decode" in f for f in findings)


def test_the_audit_reports_a_bundle_without_its_composition(clean, tmp_path):
    shutil.copytree(clean, tmp_path / "d")
    rows = _read(tmp_path / "d" / "bundles.jsonl")
    (tmp_path / "d" / "bundles.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows[1:]))
    findings = audit(tmp_path / "d")
    assert f"{rows[0]['filename']}: bundle row without a composition record in bundles.jsonl" in findings


def test_a_config_whose_only_defect_cannot_fit_a_line_is_refused():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match=r"\['life'\] has no deductible"):
        GenConfig(n_claims=4, lob_weights={"auto": 1.0, "life": 1.0}, defect_weights={"below_deductible": 1.0})
    GenConfig(n_claims=4, lob_weights={"auto": 1.0}, defect_weights={"below_deductible": 1.0})
    GenConfig(n_claims=4, lob_weights={"life": 1.0}, defect_weights={"below_deductible": 1.0}, defect_rate=0.0)


def test_a_handwritten_memo_names_the_threads_project_for_the_messages_after_it():
    from icm.mail.correspondence import PROJECTS, generate_correspondence

    cfg = GenConfig(n_claims=1, seed=3, correspondence_mail=CorrespondenceMailConfig(
        n_matters=400, handwritten_rate=1.0, scenario_weights={"kickoff": 1.0}))
    checked = 0
    for matter in generate_correspondence(cfg):
        named = [{p for p in PROJECTS if f"Project {p}" in d.label.doc_text} for d in matter.documents]
        if matter.documents[0].layout.doc_kind == "memo_reply":
            checked += 1
            assert all(len(n) == 1 for n in named) and len(set().union(*named)) == 1, named
    assert checked


def test_the_gallery_refuses_a_set_without_page_images(clean, tmp_path):
    from icm.gallery.build import build_gallery

    shutil.copytree(clean, tmp_path / "d")
    names = [r["filename"] for r in _read(clean / "default.jsonl")]
    (tmp_path / "d" / "renditions.jsonl").write_text(
        "".join(json.dumps({"filename": n, "pdf": {"path": f"pdf/{n}.pdf"}, "pages": []}) + "\n" for n in names))
    with pytest.raises(SystemExit, match="no page images"):
        build_gallery(tmp_path / "d", tmp_path / "gallery")
