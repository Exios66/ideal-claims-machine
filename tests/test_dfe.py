"""The Digital Forensics Expert's expected output (``dfe.jsonl``) and the archive packages
(``packages.jsonl``): every attachment triaged, every key fact verbatim at its spans, each file
defect yielding exactly its flag and disposition, and each claim file packaged once."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from icm.audit.contract import audit
from icm.classes import attachment as spec
from icm.config import GenConfig
from icm.export.dfe import scored_fields
from icm.export.mailroom import write_dataset
from icm.schema import contract
from icm.templates.library import ALL

from .conftest import LOBS

CFG = GenConfig(n_claims=90, seed=31, file_defect_rate=0.6, lob_weights={lob: 1.0 for lob in LOBS})


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("dfe")
    write_dataset(CFG, out)
    return out


@pytest.fixture(scope="module")
def rows(dataset):
    return {r["filename"]: r for r in _read(dataset / "dfe.jsonl")}


# --- the spec ---------------------------------------------------------------------------------


def test_the_kinds_are_the_attachment_library():
    assert spec.ATTACHMENT_KINDS == tuple(ALL)
    assert set(spec.FACTS) == set(spec.ATTACHMENT_KINDS)


def test_fact_specs_use_known_types_and_fields():
    for kind, facts in spec.FACTS.items():
        names = [f.name for f in facts]
        assert len(names) == len(set(names)), kind
        for fact in facts:
            assert fact.type in {"id", "name", "date", "money", "label", "free_text", "entity_list"}, (kind, fact)
            assert fact.importance in spec.IMPORTANCE
            assert fact.supports is None or fact.supports in contract.FIELD_TYPES
        assert any(f.importance == "core" for f in facts), kind


# --- the expectations -------------------------------------------------------------------------


def test_the_dataset_audits_clean(dataset):
    assert audit(dataset) == []


def test_every_attachment_is_triaged(dataset, rows):
    truth = _read(dataset / "ground_truth.jsonl")
    attachments = {r["filename"] for r in truth if r["group_role"] in spec.ATTACHMENT_KINDS}
    assert set(rows) == attachments
    assert {r["attachment_kind"] for r in rows.values()} == set(spec.ATTACHMENT_KINDS)


def test_every_declared_fact_is_found_on_clean_text(dataset, rows):
    extended = {r["filename"]: r for r in _read(dataset / "extended.jsonl")}
    for name, row in rows.items():
        assert row["facts_not_legible"] == [], name
        entities = extended[name].get("attachment_entities", {})
        found = {f["name"] for f in row["key_facts"] if f["source"] == "attachment"}
        stated = {f.name for f in spec.FACTS[row["attachment_kind"]] if entities.get(f.name) not in (None, "", [])}
        assert found == stated, (name, stated - found)


def test_key_facts_are_verbatim_and_claim_fields_support_themselves(dataset, rows):
    text = {r["filename"]: r["doc_text"] for r in _read(dataset / "default.jsonl")}
    for name, row in rows.items():
        for fact in row["key_facts"]:
            assert fact["spans"] and len(fact["spans"]) == len(fact["as_printed"])
            assert all(text[name][s:e] == p for (s, e), p in zip(fact["spans"], fact["as_printed"]))
            if fact["source"] == "claim_field":
                assert fact["supports"] == fact["name"]
                assert fact["importance"] == ("core" if fact["name"] in contract.CORE_FIELDS else "supporting")


def test_an_estimate_total_supports_the_amount_claimed(rows):
    totals = [f for r in rows.values() if r["attachment_kind"] in ("repair_estimate", "contractor_estimate")
              for f in r["key_facts"] if f["name"] == "total"]
    assert totals and all(f["supports"] == "claimed_amount" and f["type"] == "money" for f in totals)


def test_each_file_defect_yields_exactly_its_flag_and_disposition(dataset, rows):
    extended = {r["filename"]: r for r in _read(dataset / "extended.jsonl")}
    ids = {r["filename"]: r["document_id"] for r in _read(dataset / "ground_truth.jsonl")}
    by_id = {v: k for k, v in ids.items()}
    seen = set()
    for name, row in rows.items():
        defect = extended[name].get("file_defect", {})
        kind = defect.get("file_defect")
        seen.add(kind)
        if kind == "conflict":
            assert row["flags"] == [spec.CONFLICT_FLAGS[defect["field"]]] and row["disposition"] == "review"
        elif kind == "stray":
            assert row["flags"] == ["stray"] and row["disposition"] == "detach"
            assert row["relation"]["belongs_to_claim"] is False
            assert row["relation"]["claim_number"] == defect["belongs_to_claim"]
        elif kind == "duplicate":
            assert row["flags"] == ["duplicate"] and row["disposition"] == "drop_duplicate"
            original = by_id[row["relation"]["duplicate_of"]]
            assert extended[original]["doc_kind"] == row["attachment_kind"] and original != name
        else:
            assert row["flags"] == [] and row["disposition"] == "keep"
            assert row["relation"]["belongs_to_claim"] is True
    assert {"conflict", "stray", "duplicate", None} <= seen


def test_packages_nest_the_attachments_under_the_claim_form(dataset, rows):
    truth = _read(dataset / "ground_truth.jsonl")
    by_matter: dict[str, list[dict]] = {}
    for r in truth:
        by_matter.setdefault(r["matter_id"], []).append(r)
    bundles = {b["document_id"]: b for b in _read(dataset / "bundles.jsonl")}
    packages = _read(dataset / "packages.jsonl")
    assert len(packages) == CFG.n_claims == len(by_matter)
    for package in packages:
        docs = {r["document_id"]: r for r in by_matter[package["matter_id"]]}
        assert docs[package["parent"]["document_id"]]["group_role"] == "claim_form"
        assert package["parent"]["class"] == contract.DOC_TYPE
        for member in package["attachments"] + package["detached"]:
            assert docs[member["document_id"]]["group_role"] in spec.ATTACHMENT_KINDS
        for member in package["carrier_documents"]:
            assert member["group_role"] in contract.CLAIM_LEVEL_ROLES
        claim_file = bundles[package["claim_file_bundle"]]
        assert {d["document_id"] for d in claim_file["documents"]} == set(docs)
        detached = [m for m in package["detached"]]
        assert all(rows[m["filename"]]["disposition"] == "detach" for m in detached)


def test_scored_view_is_verbatim(dataset, rows):
    text = {r["filename"]: r["doc_text"] for r in _read(dataset / "default.jsonl")}
    for name, row in rows.items():
        view = scored_fields(row)
        assert set(view) == set(spec.FIELD_TYPES)
        assert all(v in text[name] for v in view["key_facts"])
        assert len(view["key_facts"]) == len(set(view["key_facts"]))


def test_a_tampered_fact_is_found(dataset, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(dataset, copy)
    path = copy / "dfe.jsonl"
    lines = _read(path)
    fact = lines[0]["key_facts"][0]
    fact["spans"][0] = [fact["spans"][0][0] + 1, fact["spans"][0][1] + 1]
    lines[1]["disposition"] = "detach"
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in lines))
    found = audit(copy)
    assert any("not verbatim" in f for f in found)
    assert any("disposition" in f for f in found)


def test_under_heavy_noise_only_legible_facts_are_expected(tmp_path):
    cfg = GenConfig(n_claims=30, seed=3, text_grade="T4", content_noise_rate=0.4, lob_weights={lob: 1.0 for lob in LOBS})
    write_dataset(cfg, tmp_path)
    assert audit(tmp_path) == []
    rows = _read(tmp_path / "dfe.jsonl")
    assert any(r["facts_not_legible"] for r in rows)
    for row in rows:
        listed = {f["name"] for f in row["key_facts"] if f["source"] == "attachment"}
        assert not listed & set(row["facts_not_legible"])


def test_a_dropped_flag_a_short_span_list_and_a_wrong_parent_are_found(dataset, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(dataset, copy)
    path = copy / "dfe.jsonl"
    lines = _read(path)
    flagged = next(r for r in lines if r["flags"])
    flagged["flags"] = []
    with_facts = next(r for r in lines if r["key_facts"])
    with_facts["key_facts"][0]["as_printed"] = []
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in lines))
    packages = _read(copy / "packages.jsonl")
    package = next(p for p in packages if p["parent"] and p["attachments"])
    package["parent"], package["attachments"][0] = package["attachments"][0], package["parent"]
    (copy / "packages.jsonl").write_text("".join(json.dumps(p, sort_keys=True) + "\n" for p in packages))
    found = audit(copy)
    assert any("file defect calls for flag" in f for f in found)
    assert any("not verbatim" in f and with_facts["filename"] in f for f in found)
    assert any("has no claim form as its parent" in f for f in found)


def test_a_list_fact_shown_in_part_names_its_lost_items():
    from icm.export.dfe import own_facts

    kind = next(k for k, facts in spec.FACTS.items() if any(f.type == "entity_list" for f in facts))
    fact = next(f for f in spec.FACTS[kind] if f.type == "entity_list")
    found, lost = own_facts(kind, {fact.name: ["Ada Quill", "Bo Tern"]}, "Witness: Ada Quill. Witness: B0 Tem.")
    (listed,) = [f for f in found if f["name"] == fact.name]
    assert listed["value"] == ["Ada Quill"]
    assert lost == [f"{fact.name}[1]"]


def test_a_conflict_on_a_field_without_a_flag_is_found(dataset, tmp_path):
    """Regression (#11 review): a conflict's flag comes from its field, and a field with no flag
    skipped the check, so a conflict row could lose its flag and still audit clean."""
    copy = tmp_path / "copy"
    shutil.copytree(dataset, copy)
    rows = _read(copy / "extended.jsonl")
    row = next(r for r in rows if r.get("file_defect", {}).get("file_defect") == "conflict")
    row["file_defect"]["field"] = "policy_number"
    (copy / "extended.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    lines = _read(copy / "dfe.jsonl")
    next(r for r in lines if r["filename"] == row["filename"])["flags"] = []
    (copy / "dfe.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in lines))
    assert f"{row['filename']}: dfe the conflict on 'policy_number' has no forensic flag" in audit(copy)


def test_every_field_a_conflict_can_name_has_its_flag():
    from icm.scenarios.file_defects import CONFLICT_FIELDS

    assert set(CONFLICT_FIELDS) == set(spec.CONFLICT_FLAGS)
