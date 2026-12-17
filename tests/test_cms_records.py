"""CMS Medicare records: one record per claim, labelled the way the dataset labels its CMS rows."""

import re

import pytest
from icm.config import GenConfig
from icm.generate import generate, generate_claim
from icm.world import cms, medical

CMS = {"medicare_carrier": "carrier", "medicare_inpatient": "inpatient",
       "medicare_outpatient": "outpatient", "medicare_pde": "pde"}
DESCRIPTION = {
    "carrier": r"Physician/supplier professional services \d{4}-\d\d-\d\d to \d{4}-\d\d-\d\d; diagnoses \(ICD-9\): "
               r"[0-9EV]+(, [0-9EV]+)*; \d billed service lines\.",
    "outpatient": r"Outpatient facility services on \d{4}-\d\d-\d\d; diagnoses \(ICD-9\): .+; services \(HCPCS\): .+\.",
    "inpatient": r"Inpatient hospital stay from \S+ to \S+ \(\d+ covered days\), MS-DRG \d{3}\. "
                 r"Principal diagnoses \(ICD-9\): .+\.",
    "pde": r"Pharmacy fill of prescription drug product NDC 00000\d{6} \((30|90)\.0 units, (30|90)-day supply\) on \S+\.",
}
DOC_REF = r"provider NPI \d{10}|NDC 00000\d{6}|facility provider \d{4}[A-Z]{2}|HCPCS detail \(\d+ codes\)"


@pytest.mark.parametrize("lob,table", CMS.items())
def test_cms_record_matches_the_dataset_shape(lob, table):
    for gen in generate(GenConfig(n_claims=30, seed=5, lob_weights={lob: 1})):
        [doc] = gen.documents
        v = {k: f.value for k, f in doc.fields.items()}
        assert (doc.group_role, v["insurer"], v["claim_type"], v["intent"], v["coverage_determination"]) == (
            "claim_record", "CMS Medicare", "health", "claim_data_record", "approved")
        assert re.fullmatch(cms.CLAIM_PREFIX[table] + r"\d{12}", v["claim_number"])
        assert re.fullmatch(r"[0-9A-F]{16}", v["policy_number"])
        assert re.fullmatch(r"[A-Z]+, [A-Z]+", v["insured_party"])
        assert "2008-01-01" <= v["date_of_loss"] <= v["date_filed"] <= "2009-12-31"
        assert v["claimed_amount"] > 0 and (v["claimed_amount"] * 100) % 1000 == 0
        assert re.fullmatch(DESCRIPTION[table], v["damages_description"])
        assert v["supporting_documents"] and all(re.fullmatch(DOC_REF, s) for s in v["supporting_documents"])
        assert all(not medical.npi_is_valid(s.split()[-1]) for s in v["supporting_documents"] if "NPI" in s)
        assert 1 <= len(v["keywords"]) <= 8 and all(k in doc.doc_text for k in v["keywords"])
        for f in ("adjuster", "denial_reasons", "claim_checklist"):
            assert doc.fields[f].presence == "schema_documented_absence"
        for name in ("claim_number", "policy_number", "insured_party", "insurer", "date_of_loss", "date_filed",
                     "damages_description", "claimed_amount"):
            assert doc.fields[name].as_printed, name
            for text in doc.fields[name].as_printed:
                assert text in doc.doc_text
        assert gen.decision.determination == "approved" and gen.defect is None and gen.file_defect is None
        assert "Form CMS" not in doc.doc_text


def test_cms_documents_are_the_tables_documents():
    for lob, table in CMS.items():
        gen = generate_claim(GenConfig(n_claims=3, seed=2, lob_weights={lob: 1}), 1)
        kind = "part_d_statement" if table == "pde" else "medicare_summary_notice"
        assert gen.documents[0].doc_kind == kind
        assert ("Part D" in gen.documents[0].doc_text) == (table == "pde")


def test_cms_claim_numbers_never_collide():
    seen = set()
    for lob in CMS:
        cfg = GenConfig(n_claims=500, seed=1, lob_weights={lob: 1})
        for index in range(500):
            seen.add(generate_claim(cfg, index).claim.claim_number)
    assert len(seen) == 2000


def test_a_cms_line_with_defects_on_does_not_raise_or_shift_other_claims():
    kw = {"n_claims": 40, "seed": 3, "defect_rate": 1.0, "file_defect_rate": 0.5, "foreign_document_rate": 1.0}
    mixed = GenConfig(lob_weights={"auto": 1, "medicare_carrier": 1, "medicare_pde": 1}, **kw)
    only = GenConfig(lob_weights={"auto": 1}, **kw)
    gens = list(generate(mixed))
    assert {g.claim.lob for g in gens} == {"auto", "medicare_carrier", "medicare_pde"}
    assert all(g.defect is None and g.file_defect is None for g in gens if g.claim.lob != "auto")
    assert all(g.defect is not None for g in gens if g.claim.lob == "auto")
    for index, gen in enumerate(gens):
        if gen.claim.lob != "auto":
            continue
        alone = generate_claim(only, index)
        assert gen.claim.model_dump() == alone.claim.model_dump()
        assert [d.doc_text for d in gen.documents] == [d.doc_text for d in alone.documents]


# ---- Task 4: export, packages, audit ----------------------------------------------------------

import json

from icm.audit.contract import audit
from icm.export.mailroom import write_dataset
from icm.schema import contract
from icm.world import reference as ref


def _rows(root, name):
    return [json.loads(x) for x in (root / name).read_text().splitlines() if x]


def _mutate_first(root, mutate, name="ground_truth.jsonl"):
    path = root / name
    lines = path.read_text().splitlines()
    row = json.loads(lines[0])
    gt = row["gt_fields"]
    presence = json.loads(gt["gt_presence"])
    mutate(gt, presence)
    gt["gt_presence"] = json.dumps(presence)
    path.write_text("\n".join([json.dumps(row), *lines[1:]]) + "\n")


def test_mixed_subclass_set_audits_clean(tmp_path):
    cfg = GenConfig(n_claims=96, seed=21, lob_weights={k: 1 for k in ref.LINES},
                    require_coverage={"subclass": list(dict.fromkeys(contract.SUBCLASS_BY_LINE.values()))})
    write_dataset(cfg, tmp_path)
    assert audit(tmp_path) == []


@pytest.mark.parametrize("mutate,finding", [
    (lambda gt, p: gt.update(claim_type="auto"), "claim_type"),
    (lambda gt, p: (gt.update(adjuster='Pat Doe'), p.update(adjuster="populated")), "adjuster"),
    (lambda gt, p: gt.update(supporting_documents='["provider 12345"]'), "supporting_documents"),
    (lambda gt, p: gt.update(insurer='Harbor Mutual'), "insurer"),
    (lambda gt, p: gt.update(intent="claim_filing"), "intent"),
    (lambda gt, p: (gt.update(denial_reasons='["Not covered"]'), p.update(denial_reasons="populated")), "denial_reasons"),
])
def test_cms_rows_breaking_the_variant_are_found(tmp_path, mutate, finding):
    write_dataset(GenConfig(n_claims=4, seed=3, lob_weights={"medicare_carrier": 1}), tmp_path)
    assert audit(tmp_path) == []
    _mutate_first(tmp_path, mutate)
    assert any(finding in f and "cms_desynpuf" in f for f in audit(tmp_path)), audit(tmp_path)


def test_a_valid_looking_npi_is_found(tmp_path):
    write_dataset(GenConfig(n_claims=4, seed=3, lob_weights={"medicare_carrier": 1}), tmp_path)
    row = _rows(tmp_path, "ground_truth.jsonl")[0]
    docs = json.loads(row["gt_fields"]["supporting_documents"])
    real = next(str(n) for n in range(1000000000, 1000000100) if medical.npi_is_valid(str(n)))
    docs[0] = f"provider NPI {real}"
    _mutate_first(tmp_path, lambda gt, p: gt.update(supporting_documents=json.dumps(docs)))
    assert any("Luhn" in f for f in audit(tmp_path))


@pytest.mark.parametrize("mutate", [
    lambda gt, p: gt.update(insurer='CMS Medicare'),
    lambda gt, p: gt.update(intent="claim_data_record"),
])
def test_non_cms_rows_may_not_claim_to_be_medicare(tmp_path, mutate):
    write_dataset(GenConfig(n_claims=4, seed=3, lob_weights={"auto": 1}), tmp_path)
    _mutate_first(tmp_path, mutate)
    assert any("not a CMS record" in f for f in audit(tmp_path))


def test_a_claim_note_with_a_cms_label_is_found(tmp_path):
    write_dataset(GenConfig(n_claims=4, seed=3, lob_weights={"auto": 1}), tmp_path)
    row = _rows(tmp_path, "ground_truth.jsonl")[0]
    assert row["expected_subclass"] == "auto"
    path = tmp_path / "ground_truth.jsonl"
    lines = path.read_text().splitlines()
    row["expected_subclass"] = "carrier"
    path.write_text("\n".join([json.dumps(row), *lines[1:]]) + "\n")
    assert any("CMS subclass" in f and "not a CMS record" in f for f in audit(tmp_path))


def _bundle_ids(root):
    return {r["matter_id"] for r in _rows(root, "packages.jsonl")}


def test_cms_matters_ship_no_packages(tmp_path):
    kw = {"n_claims": 24, "seed": 7, "bundles": ["claim_submission", "claim_file"], "foreign_document_rate": 1.0}
    mixed, alone = tmp_path / "mixed", tmp_path / "auto"
    cfg = GenConfig(lob_weights={"auto": 1, "medicare_inpatient": 1}, **kw)
    write_dataset(cfg, mixed)
    write_dataset(GenConfig(lob_weights={"auto": 1}, **kw), alone)
    claims = {c["claim"]["claim_id"]: c["claim"] for c in _rows(mixed, "claims.jsonl")}
    cms_matters = {r["matter_id"] for r in _rows(mixed, "ground_truth.jsonl")
                   if r["group_role"] == "claim_record"}
    assert cms_matters
    for name in ("packages.jsonl", "dfe.jsonl", "bundles.jsonl", "bundles_ground_truth.jsonl"):
        for row in _rows(mixed, name):
            blob = json.dumps(row)
            assert not any(m in blob for m in cms_matters), name
    assert audit(mixed) == [] and audit(alone) == []
    auto_idx = [c["index"] for c in claims.values() if c["lob"] == "auto"]
    assert auto_idx
    want = {r["matter_id"]: r for r in _rows(alone, "packages.jsonl")}
    got = {r["matter_id"]: r for r in _rows(mixed, "packages.jsonl")}
    assert got and all(got[m] == want[m] for m in got)
    assert len(got) == len(auto_idx)


def test_cms_matters_are_neither_foreign_nor_shifted(tmp_path):
    kw = {"n_claims": 20, "seed": 11, "bundles": ["claim_submission", "claim_file"], "foreign_document_rate": 1.0}
    mixed, alone = tmp_path / "mixed", tmp_path / "auto"
    write_dataset(GenConfig(lob_weights={"auto": 1, "medicare_carrier": 1}, **kw), mixed)
    write_dataset(GenConfig(lob_weights={"auto": 1}, **kw), alone)
    cms_idx = {c["claim"]["index"] for c in _rows(mixed, "claims.jsonl")
               if ref.LINES[c["claim"]["lob"]].cms_table}
    assert cms_idx
    from icm.export.mailroom import matter_of

    cfg = GenConfig(lob_weights={"auto": 1, "medicare_carrier": 1}, **kw)
    cms_matters = {matter_of(cfg, i) for i in cms_idx}
    foreign = [m for r in _rows(mixed, "packages.jsonl") for m in r.get("foreign", [])]
    assert foreign and not any(m["matter_id"].endswith(f"-{i:06d}") for m in foreign for i in cms_idx)
    assert not cms_matters & _bundle_ids(mixed)
    want = {r["matter_id"]: r for r in _rows(alone, "packages.jsonl")}
    got = {r["matter_id"]: r for r in _rows(mixed, "packages.jsonl")}
    # Same seed and indices: every auto matter present in both has the same package rows, foreign entries too.
    same_cfg_matter = {i: matter_of(cfg, i) for i in range(20) if i not in cms_idx}
    assert same_cfg_matter and all(got[m] == want[m] for m in same_cfg_matter.values())


def test_cms_core_lost_to_text_noise_goes_to_review(tmp_path):
    write_dataset(GenConfig(n_claims=60, seed=4, text_grade="T4",
                            lob_weights={k: 1 for k in CMS}), tmp_path)
    gt_rows = _rows(tmp_path, "ground_truth.jsonl")
    lost = 0
    for row in gt_rows:
        presence = json.loads(row["gt_fields"]["gt_presence"])
        assert presence["adjuster"] == presence["denial_reasons"] == "schema_documented_absence"
        if any(presence[f] == "pending_annotation" for f in contract.CORE_FIELDS):
            lost += 1
            assert (row["review_expected"], row["review_reason"]) == ("true", "reporting_incomplete")
    assert lost, "T4 should destroy a core field somewhere"
    assert audit(tmp_path) == []


def test_claim_notes_draw_only_among_claim_file_lines(tmp_path):
    import random

    from icm.mail.boundary import claim_note

    cfg = GenConfig(lob_weights={"medicare_carrier": 1, "medicare_pde": 1})
    seen = set()
    for i in range(60):
        note = claim_note(cfg, i, f"m{i}", random.Random(i))
        seen.add(note.subclass)
        assert note.label.fields["insurer"].value != "CMS Medicare"
        assert note.label.fields["intent"].value == "claim_filing"
    assert seen and seen.isdisjoint(contract.CMS_SOURCE_TABLES)
    assert seen <= {contract.SUBCLASS_BY_LINE[k] for k in GenConfig().lob_weights}
    # With a claim-file line also weighted, only that line is drawn among the weighted ones.
    both = GenConfig(lob_weights={"medicare_carrier": 5, "life": 1})
    assert {claim_note(both, i, "m", random.Random(i)).subclass for i in range(30)} == {"life"}


def test_a_medicare_only_config_with_the_other_bin_has_claim_notes_on_claim_file_lines(tmp_path):
    from icm.config import OtherMailConfig

    write_dataset(GenConfig(n_claims=6, seed=9, lob_weights={"medicare_carrier": 1, "medicare_pde": 1},
                            other_mail=OtherMailConfig(n_matters=60, hard_positive_rate=1.0)), tmp_path)
    notes = [r for r in _rows(tmp_path, "ground_truth.jsonl") if r["group_role"] == "claim_note"]
    assert notes and all(r["expected_subclass"] not in contract.CMS_SOURCE_TABLES for r in notes)
    assert all(r["gt_fields"]["insurer"] != "CMS Medicare" and r["gt_fields"]["intent"] == "claim_filing"
               for r in notes)
    assert audit(tmp_path) == []


def test_cms_matters_are_assigned_to_sets_like_any_claim_matter(tmp_path):
    from icm import splits

    cfg = GenConfig(n_claims=60, seed=13, foreign_document_rate=0.5,
                    lob_weights={"auto": 1, **{k: 1 for k in CMS}},
                    splits=splits.SplitConfig(split_id="icm-cms",
                                              sets={"dev": 0.3, "calibration": 0.35, "heldout": 0.35}))
    write_dataset(cfg, tmp_path)
    cms_ids = {r["document_id"]: r for r in _rows(tmp_path, "ground_truth.jsonl") if r["group_role"] == "claim_record"}
    assert {r["expected_subclass"] for r in cms_ids.values()} == set(CMS.values())
    assigned = {r["id"]: r["set"] for r in _rows(tmp_path / "splits" / "icm-cms", "assignments.jsonl")}
    assert set(cms_ids) <= set(assigned)
    assert {assigned[i] for i in cms_ids} <= {"dev", "calibration", "heldout"}
    assert len({assigned[i] for i in cms_ids}) >= 2
    assert audit(tmp_path) == []
