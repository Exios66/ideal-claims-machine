"""Claim packages: one input holding all of a claim's documents, labelled as a whole."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from icm.audit.contract import audit
from icm.config import GenConfig
from icm.export.bundles import SEPARATOR, SUBMISSION_ROLES
from icm.export.mailroom import decode_gt_fields, write_dataset
from icm.schema import contract
from icm.schema.extraction import ClaimExtraction

from .conftest import LOBS

CFG = GenConfig(n_claims=80, seed=31, defect_rate=0.7, lob_weights={lob: 1.0 for lob in LOBS})


def _rows(root: Path, name: str) -> list[dict]:
    return [json.loads(line) for line in (root / name).read_text().splitlines()]


@pytest.fixture(scope="module")
def data(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("bundled")
    write_dataset(CFG, out)
    return out


def test_two_packages_per_claim_and_the_audit_passes(data):
    assert audit(data) == []
    truth = _rows(data, "bundles_ground_truth.jsonl")
    assert len(truth) == 2 * CFG.n_claims
    assert {r["group_role"] for r in truth} == {"claim_submission", "claim_file"}


def test_package_text_is_every_document_in_arrival_order(data):
    docs = {r["document_id"]: r for r in _rows(data, "ground_truth.jsonl")}
    texts = {r["filename"]: r["doc_text"] for r in _rows(data, "default.jsonl")}
    bundle_text = {r["filename"]: r["doc_text"] for r in _rows(data, "bundles_default.jsonl")}
    for record in _rows(data, "bundles.jsonl"):
        parts = [docs[d["document_id"]] for d in record["documents"]]
        assert bundle_text[record["filename"]] == SEPARATOR.join(texts[p["filename"]] for p in parts)
        positions = [int(p["thread_position"]) for p in parts]
        assert positions == sorted(positions)
        if record["kind"] == "claim_submission":
            assert {p["group_role"] for p in parts} <= SUBMISSION_ROLES
            assert "claim_form" in {p["group_role"] for p in parts}
        else:
            assert len(parts) == sum(1 for d in docs.values() if d["matter_id"] == record["matter_id"])


def test_package_labels_state_the_claim(data):
    claims = {json.loads(line)["claim"]["claim_id"]: json.loads(line) for line in (data / "claims.jsonl").read_text().splitlines()}
    records = {r["filename"]: r for r in _rows(data, "bundles.jsonl")}
    for row in _rows(data, "bundles_ground_truth.jsonl"):
        native = decode_gt_fields(row["gt_fields"])
        ClaimExtraction.model_validate(native)
        claim = claims[records[row["filename"]]["claim_id"]]
        assert native["claim_number"] == claim["claim"]["claim_number"]
        assert all(native[f] not in (None, []) for f in contract.CORE_FIELDS), row["filename"]
        if row["group_role"] == "claim_file":
            assert native["coverage_determination"] == claim["decision"]["determination"]
            assert native["intent"] == "coverage_determination"
        else:
            assert native["coverage_determination"] is None and native["denial_reasons"] == []
            assert native["intent"] == "claim_filing"


def test_package_split_and_matter_match_its_documents(data):
    docs = {r["document_id"]: r for r in _rows(data, "ground_truth.jsonl")}
    for row in _rows(data, "bundles_ground_truth.jsonl"):
        parts = [docs[i] for i in row["related_document_ids"]]
        assert {p["split"] for p in parts} == {row["split"]}
        assert {p["matter_id"] for p in parts} == {row["matter_id"]}


def test_audit_catches_a_package_that_drops_a_document(data, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(data, copy)
    path = copy / "bundles_default.jsonl"
    rows = _rows(copy, "bundles_default.jsonl")
    at = next(i for i, r in enumerate(rows) if r["doc_text"].count(SEPARATOR) >= 2)
    pieces = rows[at]["doc_text"].split(SEPARATOR)
    rows[at]["doc_text"] = SEPARATOR.join(pieces[:-1])
    path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))
    findings = audit(copy)
    assert any(f.startswith(rows[at]["filename"]) and "not its documents' text in order" in f for f in findings)


def test_bundles_can_be_turned_off(tmp_path):
    write_dataset(GenConfig(n_claims=3, seed=2, bundles=[]), tmp_path)
    assert not (tmp_path / "bundles.jsonl").exists()
    assert audit(tmp_path) == []


def test_hub_export_of_packages(data, tmp_path):
    pytest.importorskip("pyarrow", reason="pyarrow not installed (the [hub] extra)")
    from icm.export.hub import export_hub

    summary = export_hub(data, tmp_path / "hub", bundles=True)
    assert summary["rows"] == 2 * CFG.n_claims
    assert "(claim packages)" in (tmp_path / "hub" / "manifest.txt").read_text()
