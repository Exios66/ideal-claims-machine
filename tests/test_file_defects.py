"""Claim-file defects (spec section 7, cross-document; phase 5): a conflicting, stray or
duplicate attachment, registered, labelled as its page states it and routed to review."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from icm.audit.contract import audit
from icm.config import GenConfig
from icm.export.mailroom import write_dataset
from icm.generate import generate, generate_claim
from icm.scenarios import file_defects

from .conftest import LOBS

CFG = GenConfig(n_claims=90, seed=29, defect_rate=0.4, file_defect_rate=0.7, lob_weights={lob: 1.0 for lob in LOBS})


@pytest.fixture(scope="module")
def claims():
    return list(generate(CFG))


@pytest.fixture(scope="module")
def dataset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("file-defects")
    write_dataset(CFG, out)
    return out


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_every_kind_occurs_and_is_registered(claims):
    kinds = [g.file_defect["kind"] for g in claims if g.file_defect]
    assert set(kinds) == set(file_defects.KINDS)
    for gen in claims:
        touched = [i + 1 for i, f in enumerate(gen.file) if f]
        if gen.file_defect is None:
            assert not touched
        else:
            assert set(touched) <= set(gen.file_defect["positions"]) and touched


def test_the_claim_never_changes(claims):
    clean = CFG.model_copy(update={"file_defect_rate": 0.0})
    for gen in claims[:30]:
        again = generate_claim(clean, gen.claim.index)
        assert (again.claim, again.decision) == (gen.claim, gen.decision)
        untouched = [d.doc_text for d, f in zip(gen.documents, gen.file) if not f]
        if gen.file_defect and gen.file_defect["kind"] == "duplicate":
            untouched = [d.doc_text for d, f in zip(gen.documents, gen.file) if f.get("file_defect") != "duplicate"]
        if gen.file_defect is None or gen.file_defect["kind"] != "conflict":
            assert untouched == [d.doc_text for d in again.documents]


def test_a_conflict_is_labelled_as_the_page_states_it(claims):
    seen = 0
    for gen in claims:
        for doc, flag in zip(gen.documents, gen.file):
            if flag.get("file_defect") == "conflict":
                seen += 1
                label = doc.fields[flag["field"]]
                assert label.status == "misstated" and label.value == flag["stated"] != flag["true"]
                for (s, e), printed in zip(label.spans, label.as_printed):
                    assert doc.doc_text[s:e] == printed
    assert seen


def test_a_stray_states_another_claim(claims):
    for gen in claims:
        for doc, flag in zip(gen.documents, gen.file):
            if flag.get("file_defect") == "stray":
                assert flag["belongs_to_claim"] != gen.claim.claim_number
                assert gen.claim.claim_number not in doc.doc_text


def test_a_duplicate_is_the_same_document(claims):
    for gen in claims:
        for i, flag in enumerate(gen.file):
            if flag.get("file_defect") == "duplicate":
                original = gen.documents[flag["duplicate_of_position"] - 1]
                assert gen.documents[i].doc_text == original.doc_text and gen.documents[i].fields == original.fields


def test_contradicting_documents_and_their_packages_go_to_review(dataset):
    truth = {r["filename"]: r for r in _read(dataset / "ground_truth.jsonl")}
    for record in _read(dataset / "extended.jsonl"):
        flag = record.get("file_defect", {})
        row = truth[record["filename"]]
        if flag.get("file_defect") in ("conflict", "stray"):
            assert (row["review_expected"], row["review_reason"]) == ("true", file_defects.REVIEW_CAUSE)
        elif flag.get("file_defect") == "duplicate":
            assert row["review_reason"] != file_defects.REVIEW_CAUSE
    flagged = {r["document_id"]: r.get("file_defect", {}).get("file_defect") for r in _read(dataset / "extended.jsonl")}
    seen = 0
    for bundle in _read(dataset / "bundles_ground_truth.jsonl"):
        conflicted = any(flagged[d] in ("conflict", "stray") for d in bundle["related_document_ids"])
        seen += conflicted
        assert (bundle["review_reason"] == file_defects.REVIEW_CAUSE) == conflicted, bundle["filename"]
        if conflicted:
            assert (bundle["review_expected"], bundle["expected_stage"]) == ("true", "review")
    assert seen


def test_a_package_never_takes_a_value_from_a_stray(dataset):
    from icm.export.mailroom import decode_gt_fields

    claims = {c["claim"]["claim_id"]: c["claim"] for c in _read(dataset / "claims.jsonl")}
    strays = {r["claim_id"] for r in _read(dataset / "file_defects.jsonl") if r["kind"] == "stray"}
    compositions = {r["document_id"]: r for r in _read(dataset / "bundles.jsonl")}
    checked = 0
    for bundle in _read(dataset / "bundles_ground_truth.jsonl"):
        claim_id = compositions[bundle["document_id"]]["claim_id"]
        if claim_id not in strays:
            continue
        claim, values = claims[claim_id], decode_gt_fields(bundle["gt_fields"])
        for name, want in (("insured_party", claim["insured"]["name"]), ("date_of_loss", claim["loss"]["date_of_loss"]),
                           ("policy_number", claim["policy"]["number"])):
            if values.get(name) is not None:
                checked += 1
                assert values[name] == want, (bundle["filename"], name)
    assert checked


def test_the_dataset_conforms_and_is_deterministic(dataset, tmp_path):
    assert audit(dataset) == []
    write_dataset(CFG, tmp_path)
    for name in ("default.jsonl", "ground_truth.jsonl", "extended.jsonl", "file_defects.jsonl", "bundles_ground_truth.jsonl"):
        assert (tmp_path / name).read_bytes() == (dataset / name).read_bytes(), name


def test_rate_is_validated():
    with pytest.raises(ValidationError):
        GenConfig(file_defect_rate=2.0)
