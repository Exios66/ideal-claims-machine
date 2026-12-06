"""Text noise, the T1–T4 ladder (spec section 9): paired grades of the same claims, labels that
follow the damage, unreadable fields left unscored and routed to review, and an audit that
catches a grade that lies about what its text still says."""

from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from icm.audit.contract import audit
from icm.config import GenConfig
from icm.export.mailroom import write_dataset
from icm.generate import generate_claim
from icm.noise import text as noise
from icm.schema import contract

from .conftest import LOBS

GRADES = noise.GRADES
CFG = GenConfig(n_claims=40, seed=31, defect_rate=0.7, lob_weights={lob: 1.0 for lob in LOBS})


@pytest.fixture(scope="module")
def graded(tmp_path_factory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("graded")
    out = {}
    for grade in GRADES:
        out[grade] = root / grade
        write_dataset(CFG.model_copy(update={"text_grade": grade}), out[grade])
    return out


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.mark.parametrize("grade", GRADES)
def test_every_grade_passes_the_audit(graded, grade):
    assert audit(graded[grade]) == []


def test_grades_are_paired_on_the_same_claims_and_files(graded):
    clean = graded["T0"]
    for grade in GRADES[1:]:
        assert (graded[grade] / "claims.jsonl").read_bytes() == (clean / "claims.jsonl").read_bytes()
        for name in ("ground_truth.jsonl", "bundles_ground_truth.jsonl"):
            ours, theirs = _read(graded[grade] / name), _read(clean / name)
            assert [(r["filename"], r["document_id"], r["split"], r["matter_id"]) for r in ours] == \
                   [(r["filename"], r["document_id"], r["split"], r["matter_id"]) for r in theirs]
        default = _read(graded[grade] / "default.jsonl")
        assert {r["metadata"]["icm_quality_grade"] for r in default} == {grade}
        changed = sum(a["doc_text"] != b["doc_text"] for a, b in zip(default, _read(clean / "default.jsonl")))
        assert changed == len(default), f"{grade} left {len(default) - changed} documents clean"


def test_same_grade_same_bytes(graded, tmp_path):
    write_dataset(CFG.model_copy(update={"text_grade": "T4"}), tmp_path)
    for name in ("default.jsonl", "ground_truth.jsonl", "extended.jsonl", "bundles_default.jsonl", "manifest.json"):
        assert (tmp_path / name).read_bytes() == (graded["T4"] / name).read_bytes(), name


def test_heavier_grades_leave_less_to_read(graded):
    def mean(grade, key):
        records = [r["text_noise"] for r in _read(graded[grade] / "extended.jsonl")] if grade != "T0" else []
        return sum(r[key] for r in records) / len(records) if records else 1.0

    extract = [mean(g, "extractability") for g in GRADES]
    complete = [mean(g, "completeness") for g in GRADES]
    assert extract[0] == 1.0 and extract[1] < 1.0 and extract[3] < extract[1] and extract[4] < extract[3]
    assert complete[:4] == [1.0] * 4 and complete[4] < 1.0, "only T4 destroys fields"


def test_unreadable_fields_are_unscored_and_lost_core_fields_go_to_review(graded):
    truth = {r["filename"]: r for r in _read(graded["T4"] / "ground_truth.jsonl")}
    seen_review = 0
    for record in _read(graded["T4"] / "extended.jsonl"):
        row = truth[record["filename"]]
        presence = json.loads(row["gt_fields"]["gt_presence"])
        for field, label in record["fields"].items():
            assert (label["status"] == "unreadable") == (presence[field] == "pending_annotation"), field
        lost = record["text_noise"]["unreadable_core_fields"]
        assert lost == [f for f in contract.CORE_FIELDS if record["fields"][f]["status"] == "unreadable"]
        if lost:
            seen_review += 1
            assert (row["review_expected"], row["expected_stage"], row["review_reason"]) == (
                "true", "review", noise.REVIEW_CAUSE)
    assert seen_review, "T4 should lose a core field somewhere in 40 claims"


def test_degraded_fields_keep_the_true_value(graded):
    clean = {r["filename"]: r for r in _read(graded["T0"] / "ground_truth.jsonl")}
    degraded = 0
    for grade in ("T3", "T4"):
        truth = {r["filename"]: r for r in _read(graded[grade] / "ground_truth.jsonl")}
        for record in _read(graded[grade] / "extended.jsonl"):
            for field, label in record["fields"].items():
                if label["status"] == "degraded" and field not in contract.LIST_FIELDS:
                    degraded += 1
                    assert truth[record["filename"]]["gt_fields"][field] == clean[record["filename"]]["gt_fields"][field]
                    assert label["as_printed"] != label["canonical"]
    assert degraded


def test_a_package_reads_a_field_any_document_still_states(graded):
    """A field one document lost is still the package's when another document states it."""
    documents = {r["document_id"]: r for r in _read(graded["T4"] / "extended.jsonl")}
    rescued = 0
    for record in _read(graded["T4"] / "bundles.jsonl"):
        parts = [documents[d["document_id"]] for d in record["documents"]]
        for field in contract.CORE_FIELDS:
            statuses = [p["fields"][field]["status"] for p in parts]
            if "unreadable" in statuses and any(s in ("clear", "degraded") for s in statuses):
                rescued += 1
                assert record["fields"][field]["presence"] == "populated", (record["filename"], field)
    assert rescued


def test_audit_catches_an_unreadable_field_that_is_still_scored(graded, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(graded["T4"], copy)
    rows = _read(copy / "ground_truth.jsonl")
    extended = {r["filename"]: r for r in _read(copy / "extended.jsonl")}
    row = next(r for r in rows if "pending_annotation" in r["gt_fields"]["gt_presence"])
    presence = json.loads(row["gt_fields"]["gt_presence"])
    field = next(f for f, code in presence.items() if code == "pending_annotation")
    presence[field] = "schema_documented_absence"
    row["gt_fields"]["gt_presence"] = json.dumps(presence, sort_keys=True)
    (copy / "ground_truth.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))
    assert extended[row["filename"]]["fields"][field]["status"] == "unreadable"
    assert f"{row['filename']}: unreadable fields are still scored: [{field!r}]" in audit(copy)


def test_audit_catches_a_lost_core_field_not_routed_to_review(graded, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(graded["T4"], copy)
    rows = _read(copy / "ground_truth.jsonl")
    row = next(r for r in rows if r["review_expected"] == "true")
    row.update(review_expected="false", expected_stage="archived", review_reason="")
    (copy / "ground_truth.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))
    assert any(f.startswith(f"{row['filename']}: core fields") and "not routed to review" in f for f in audit(copy))


def test_audit_catches_a_degraded_span_that_moved(graded, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(graded["T3"], copy)
    records = _read(copy / "extended.jsonl")
    record = next(r for r in records if r["fields"]["damages_description"]["status"] == "degraded")
    span = record["fields"]["damages_description"]["spans"][0]
    span[0] += 1
    span[1] += 1
    (copy / "extended.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records))
    assert f"{record['filename']}: damages_description span does not hold its printed value" in audit(copy)


# --- the edit tape ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["", "a", "a\n", "one\ntwo", "one\n\ntwo\n", "\n\n"])
def test_tape_round_trips(text):
    assert noise.from_lines(noise.to_lines(text)) == (text, list(range(len(text))))


@pytest.mark.parametrize("grade", GRADES[1:])
def test_every_surviving_character_maps_back(grade):
    doc = generate_claim(CFG, 2).documents[0]
    d = noise.degrade(doc.doc_text, grade, random.Random(4), "2026-12-01")
    for clean_index, new_index in enumerate(d.new_pos):
        if new_index >= 0 and grade in ("T1", "T2"):
            # no character confusions below T3: a kept character is the same character, or the
            # space or newline a line break or flattening turned it into, or a bullet read as a box
            assert d.text[new_index] == doc.doc_text[clean_index] or d.text[new_index] in " \n\u2610"
    assert sorted(i for i in d.new_pos if i >= 0) == [i for i in d.new_pos if i >= 0], "edits never reorder text"


def test_t0_is_the_clean_document():
    doc = generate_claim(CFG, 1).documents[0]
    same, record = noise.apply_grade(doc, "T0", random.Random(0), "2026-12-01")
    assert same is doc and not record["review_expected"]


def test_fax_header_uses_a_reserved_number():
    line = noise.fax_header(random.Random(3), "2026-12-01", 2).text()
    assert line.startswith("FROM: (555) 555-01") and line.endswith("P.001/002")


def test_text_grade_is_validated():
    with pytest.raises(ValidationError, match="text_grade must be one of"):
        GenConfig(text_grade="T9")
    with pytest.raises(ValidationError, match="degrades the text only"):
        GenConfig(text_grade="T3", renditions=["text", "pdf"])
