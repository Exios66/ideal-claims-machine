"""Determinism, the mailroom contract, and the audit catching what it should."""

import hashlib
import json
from pathlib import Path

import pytest
from icm import generate as generate_mod
from icm.audit.contract import audit
from icm.cli import main
from icm.config import GenConfig, load_config
from icm.export.mailroom import decode_gt_fields, write_dataset
from icm.generate import generate_claim
from icm.schema import contract
from icm.schema.extraction import ClaimExtraction
from icm.world import reference as ref

ROOT = Path(__file__).resolve().parents[1]


def digest(directory: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(directory.iterdir())}


def rows(directory: Path, name: str) -> list[dict]:
    return [json.loads(line) for line in (directory / name).read_text().splitlines()]


def test_same_config_same_bytes(cfg, tmp_path):
    write_dataset(cfg, tmp_path / "a")
    write_dataset(cfg, tmp_path / "b")
    assert digest(tmp_path / "a") == digest(tmp_path / "b")


def test_a_claim_does_not_depend_on_run_size(cfg):
    bigger = GenConfig.model_validate({**cfg.model_dump(), "n_claims": 5000})
    for index in (0, 17, 89):
        a, b = generate_claim(cfg, index), generate_claim(bigger, index)
        assert a.claim == b.claim and [d.doc_text for d in a.documents] == [d.doc_text for d in b.documents]


def test_different_seed_different_claims(cfg):
    other = GenConfig.model_validate({**cfg.model_dump(), "seed": cfg.seed + 1})
    assert generate_claim(cfg, 0).claim != generate_claim(other, 0).claim


def test_dataset_conforms_to_the_mailroom_contract(cfg, tmp_path):
    manifest = write_dataset(cfg, tmp_path)
    assert audit(tmp_path) == []
    truth = rows(tmp_path, "ground_truth.jsonl")
    assert len(truth) == manifest["files"]["default.jsonl"]["rows"]
    # every claim file holds at least its claim form and its determination letter
    assert len(truth) >= 2 * cfg.n_claims
    seen = {"determination": set(), "intent": set(), "claim_type": set()}
    for row in truth:
        native = decode_gt_fields(row["gt_fields"])
        extraction = ClaimExtraction.model_validate(native)
        presence = json.loads(row["gt_fields"]["gt_presence"])
        if row["group_role"] in ("determination_letter", "reservation_of_rights"):
            seen["determination"].add(extraction.coverage_determination)
        else:
            # only a letter determines coverage: forms, reports and attachments are labelled with none
            assert extraction.coverage_determination is None, row["filename"]
            assert presence["coverage_determination"] == "schema_documented_absence"
        seen["intent"].add(extraction.intent)
        seen["claim_type"].add(extraction.claim_type)
        assert set(presence) == set(contract.FIELD_TYPES)
    assert seen["determination"] == set(contract.DETERMINATIONS)
    assert seen["intent"] == {"claim_filing", "coverage_determination", "loss_report", "other"}
    assert seen["claim_type"] == {"auto", "property", "liability", "workers_comp", "life", "other"}


def test_spans_point_at_the_printed_value(cfg, tmp_path):
    write_dataset(cfg, tmp_path)
    text = {r["filename"]: r["doc_text"] for r in rows(tmp_path, "default.jsonl")}
    checked = 0
    for ext in rows(tmp_path, "extended.jsonl"):
        for label in ext["fields"].values():
            assert len(label["spans"]) == len(label["as_printed"])
            for (start, end), printed in zip(label["spans"], label["as_printed"]):
                assert text[ext["filename"]][start:end] == printed
                checked += 1
    assert checked > 10 * cfg.n_claims


def test_audit_catches_a_label_that_left_the_page(cfg, tmp_path):
    write_dataset(cfg, tmp_path)
    path = tmp_path / "ground_truth.jsonl"
    lines = path.read_text().splitlines()
    row = json.loads(lines[0])
    row["gt_fields"]["claim_number"] = "NOT-ON-THE-PAGE"
    row["gt_fields"]["coverage_determination"] = "maybe"
    path.write_text("\n".join([json.dumps(row), *lines[1:]]) + "\n")
    findings = "\n".join(audit(tmp_path))
    assert "claim_number value 'NOT-ON-THE-PAGE' is not in the text verbatim" in findings
    assert "break the extraction schema" in findings
    assert "sha256 differs from the manifest" in findings


def test_cli_smoke(tmp_path, capsys):
    out = tmp_path / "smoke"
    assert main(["generate", "--config", str(ROOT / "configs/smoke.yaml"), "--out", str(out)]) == 0
    assert main(["audit", str(out)]) == 0
    assert "0 finding(s)" in capsys.readouterr().out
    assert load_config(ROOT / "configs/smoke.yaml").n_claims == len(rows(out, "claims.jsonl"))


def test_pipeline_input_carries_no_answers(cfg, tmp_path):
    write_dataset(cfg, tmp_path)
    for row in rows(tmp_path, "default.jsonl"):
        assert not {"icm_determination", "icm_reasons", "icm_defect"} & set(row["metadata"])
    sidecar = rows(tmp_path, "extended.jsonl")[0]
    assert {"determination", "reasons", "defect"} <= set(sidecar)


def test_renditions_config_is_validated():
    import pytest
    from pydantic import ValidationError

    assert GenConfig(renditions=["png", "pdf", "text"]).renditions == ["text", "pdf", "png"]
    for bad in (["pdf"], ["text", "png"], ["text", "tiff"]):
        with pytest.raises(ValidationError):
            GenConfig(renditions=bad)


def test_every_generated_field_is_labelled(cfg, tmp_path):
    """No generated document needs annotation: every scored field has a decided label."""
    manifest = write_dataset(cfg, tmp_path)
    completeness = manifest["label_completeness"]
    assert completeness["needs_annotation"] == 0
    assert completeness["field_labels"] == completeness["documents"] * len(contract.FIELD_TYPES)
    for row in rows(tmp_path, "ground_truth.jsonl"):
        presence = json.loads(row["gt_fields"]["gt_presence"])
        assert set(presence) == set(contract.FIELD_TYPES)
        assert set(presence.values()) <= set(contract.DECIDED_PRESENCE_CODES)


def test_audit_flags_an_undecided_label(cfg, tmp_path):
    write_dataset(cfg, tmp_path)
    path = tmp_path / "ground_truth.jsonl"
    lines = path.read_text().splitlines()
    row = json.loads(lines[0])
    presence = json.loads(row["gt_fields"]["gt_presence"])
    presence["adjuster"] = "pending_annotation"
    row["gt_fields"]["gt_presence"] = json.dumps(presence, sort_keys=True)
    lines[0] = json.dumps(row, ensure_ascii=False, sort_keys=True)
    path.write_text("".join(line + "\n" for line in lines))
    assert any("without a decided label" in f for f in audit(tmp_path))


def _edit_first_truth_row(root: Path, edit, where=lambda row: True) -> None:
    path = root / "ground_truth.jsonl"
    lines = path.read_text().splitlines()
    at = next(i for i, line in enumerate(lines) if where(json.loads(line)))
    row = json.loads(lines[at])
    edit(row)
    lines[at] = json.dumps(row, ensure_ascii=False, sort_keys=True)
    path.write_text("".join(line + "\n" for line in lines))


def test_claim_level_documents_carry_the_core_v4_fields(cfg, tmp_path):
    # The six lines plus a Medicare line, so claim_record documents are in the set.
    cfg = GenConfig.model_validate({**cfg.model_dump(), "lob_weights": {**cfg.lob_weights, "medicare_carrier": 1.0}})
    write_dataset(cfg, tmp_path)
    rows = [json.loads(line) for line in (tmp_path / "ground_truth.jsonl").read_text().splitlines()]
    assert set(contract.CLAIM_LEVEL_ROLES) <= {r["group_role"] for r in rows}
    for row in rows:
        if row["group_role"] in contract.CLAIM_LEVEL_ROLES:
            presence = json.loads(row["gt_fields"]["gt_presence"])
            assert all(presence[f] == "populated" for f in contract.CORE_FIELDS), row["filename"]

    def drop_date_filed(row):
        presence = json.loads(row["gt_fields"]["gt_presence"])
        presence["date_filed"] = "schema_documented_absence"
        row["gt_fields"]["gt_presence"] = json.dumps(presence, sort_keys=True)
        row["gt_fields"]["date_filed"] = ""

    _edit_first_truth_row(tmp_path, drop_date_filed, where=lambda r: r["group_role"] in contract.CLAIM_LEVEL_ROLES)
    assert any("lacks core v4 fields: ['date_filed']" in f for f in audit(tmp_path))


def test_subclasses_never_use_a_cms_source_table(cfg, tmp_path):
    assert not {contract.subclass_for(k) for k in ref.CLAIM_FILE_LINES} & set(contract.CMS_SOURCE_TABLES)
    write_dataset(cfg, tmp_path)
    _edit_first_truth_row(tmp_path, lambda row: row.update(expected_subclass="carrier"))
    assert any("is a CMS source table" in f for f in audit(tmp_path))


def test_hub_export_layout(cfg, tmp_path):
    import pytest

    pq = pytest.importorskip("pyarrow.parquet", reason="pyarrow not installed (the [hub] extra)")
    from icm.export.hub import SPLITS, export_hub, shard_path

    write_dataset(cfg, tmp_path / "data")
    summary = export_hub(tmp_path / "data", tmp_path / "hub")
    export_hub(tmp_path / "data", tmp_path / "hub2")
    files = sorted(p.relative_to(tmp_path / "hub").as_posix() for p in (tmp_path / "hub").rglob("*") if p.is_file())
    assert files == sorted(["manifest.txt", *(shard_path(c, s) for c in ("default", "ground_truth") for s in SPLITS)])
    for rel in files:
        assert (tmp_path / "hub" / rel).read_bytes() == (tmp_path / "hub2" / rel).read_bytes(), rel
    manifest = (tmp_path / "hub" / "manifest.txt").read_text()
    for rel in (f for f in files if f != "manifest.txt"):  # the manifest lists every shard, not itself
        assert f"  {rel}  {hashlib.sha256((tmp_path / 'hub' / rel).read_bytes()).hexdigest()}" in manifest
    truth = pq.read_table(tmp_path / "hub" / shard_path("ground_truth", "train")).to_pylist()
    assert all(r["split"] == "train" and json.loads(r["gt_fields"])["gt_presence"] for r in truth)
    assert sum(summary["shards"].values()) == 2 * summary["rows"]


def test_hub_export_refuses_a_dataset_that_fails_the_audit(cfg, tmp_path):
    import pytest

    pytest.importorskip("pyarrow", reason="pyarrow not installed (the [hub] extra)")
    from icm.export.hub import export_hub

    write_dataset(cfg, tmp_path / "data")
    _edit_first_truth_row(tmp_path / "data", lambda row: row.update(expected_subclass="carrier"))
    with pytest.raises(SystemExit, match="audit finding"):
        export_hub(tmp_path / "data", tmp_path / "hub")


def _edit_rows(root: Path, name: str, edit) -> None:
    path = root / name
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    edit(lines)
    path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in lines))


def test_audit_catches_a_repeated_input_document(cfg, tmp_path):
    write_dataset(cfg, tmp_path)
    _edit_rows(tmp_path, "default.jsonl", lambda rows: rows.append(dict(rows[0])))
    assert "default.jsonl repeats a filename" in audit(tmp_path)


def test_audit_reports_bad_values_instead_of_crashing(cfg, tmp_path):
    write_dataset(cfg, tmp_path)

    def corrupt(rows):
        rows[0]["gt_fields"]["claimed_amount"] = "not-money"
        rows[1]["gt_fields"]["supporting_documents"] = json.dumps([7])

    _edit_rows(tmp_path, "ground_truth.jsonl", corrupt)
    findings = audit(tmp_path)
    assert any("'not-money' is not an amount" in f for f in findings)
    assert any("supporting_documents entry 7 is not text" in f for f in findings)


def test_audit_checks_the_payable_amount(cfg, tmp_path):
    write_dataset(cfg, tmp_path)

    def overpay(rows):
        rows[0]["decision"]["payable_cents"] += 100

    _edit_rows(tmp_path, "claims.jsonl", overpay)
    assert any("stored decision does not match re-derivation" in f for f in audit(tmp_path))


@pytest.mark.parametrize("weights", [
    {"lob_weights": {"auto": -1.0, "property": 2.0}},
    {"lob_weights": {"auto": float("inf")}},
    {"lob_weights": {"auto": float("nan")}},
    {"lob_weights": {"auto": 1e308, "property": 1e308}},
    {"defect_weights": {"late_notice": -1.0}},
    {"defect_weights": {"late_notice": float("nan")}},
    {"defect_weights": {"late_notice": float("inf")}},
    {"defect_weights": {"over_limit": 0.0}},
    {"n_claims": 900_001},
])
def test_config_rejects_weights_random_choices_would_mishandle(weights):
    with pytest.raises(ValueError):
        GenConfig.model_validate(weights)


def test_zero_weights_still_leave_choices_out():
    GenConfig.model_validate({"lob_weights": {"auto": 0.0, "property": 1.0},
                              "defect_weights": {"late_notice": 0.0, "over_limit": 1.0}})


def test_a_selected_defect_is_never_silently_skipped():
    cfg = GenConfig(n_claims=60, seed=3, defect_rate=1.0, lob_weights={"liability": 1.0},
                    defect_weights={"below_deductible": 1.0})
    for index in range(cfg.n_claims):
        gen = generate_claim(cfg, index)
        assert gen.defect is not None and gen.defect.kind == "below_deductible"


def test_checklist_entries_are_printed_in_the_letter(cfg, tmp_path):
    write_dataset(cfg, tmp_path)
    truth = {r["filename"]: r for r in rows(tmp_path, "ground_truth.jsonl")}
    for row in rows(tmp_path, "default.jsonl"):
        checklist = decode_gt_fields(truth[row["filename"]]["gt_fields"])["claim_checklist"]
        for entry in checklist:
            assert entry in row["doc_text"], (row["filename"], entry)


def test_the_last_redraw_is_kept_when_it_is_eligible(monkeypatch):
    calls = {"n": 0}
    real = generate_mod._selectable

    def selectable(cfg, claim):
        calls["n"] += 1
        if calls["n"] <= generate_mod.MAX_REDRAWS:
            return []
        return real(cfg, claim)

    monkeypatch.setattr(generate_mod, "_selectable", selectable)
    gen = generate_claim(GenConfig(n_claims=1, seed=1, defect_rate=1.0), 0)
    assert calls["n"] == generate_mod.MAX_REDRAWS + 1
    assert gen.defect is not None


def test_redraws_still_fail_when_nothing_eligible_is_drawn(monkeypatch):
    monkeypatch.setattr(generate_mod, "_selectable", lambda cfg, claim: [])
    with pytest.raises(ValueError, match="none of the selected defect kinds"):
        generate_claim(GenConfig(n_claims=1, seed=1, defect_rate=1.0), 0)


def test_audit_reports_labels_that_do_not_decode(cfg, tmp_path):
    write_dataset(cfg, tmp_path)

    def corrupt(rows):
        rows[0]["gt_fields"]["denial_reasons"] = "["
        rows[1]["gt_fields"]["gt_presence"] = "{"
        rows[2]["gt_fields"]["gt_presence"] = "[]"

    _edit_rows(tmp_path, "ground_truth.jsonl", corrupt)
    findings = audit(tmp_path)
    assert sum("gt_fields do not decode" in f for f in findings) == 2
    assert any("gt_presence is not a mapping" in f for f in findings)


def test_audit_checks_the_normalized_text_digest(cfg, tmp_path):
    write_dataset(cfg, tmp_path)

    def corrupt(rows):
        rows[0]["normalized_text_sha256"] = "0" * 64

    _edit_rows(tmp_path, "ground_truth.jsonl", corrupt)
    assert any("normalized_text_sha256 does not match the text" in f for f in audit(tmp_path))


def test_audit_checks_the_determination_label_against_the_claim(cfg, tmp_path):
    write_dataset(cfg, tmp_path)
    changed = []

    def corrupt(rows):
        for row in rows:
            if decode_gt_fields(row["gt_fields"])["coverage_determination"] == "approved":
                row["gt_fields"]["coverage_determination"] = "pending"  # a valid word, the wrong answer
                changed.append(row["filename"])
                return

    _edit_rows(tmp_path, "ground_truth.jsonl", corrupt)
    assert changed
    findings = audit(tmp_path)
    assert any(f.startswith(changed[0]) and "is not the claim's re-derived determination 'approved'" in f
               for f in findings)


def test_every_checklist_entry_has_its_printed_span(cfg, tmp_path):
    write_dataset(cfg, tmp_path)
    for ext in rows(tmp_path, "extended.jsonl"):
        label = ext["fields"]["claim_checklist"]
        assert label["as_printed"] == (label["value"] or []), ext["filename"]


def test_audit_reports_a_letter_with_no_claim_link(cfg, tmp_path):
    write_dataset(cfg, tmp_path)
    truth = {r["filename"]: decode_gt_fields(r["gt_fields"]) for r in rows(tmp_path, "ground_truth.jsonl")}
    letter = next(name for name, native in truth.items() if native["coverage_determination"])

    def corrupt(lines):
        for row in lines:
            if row["filename"] == letter:
                row["metadata"] = None

    _edit_rows(tmp_path, "default.jsonl", corrupt)
    assert any(f.startswith(letter) and "has no claim to check against" in f for f in audit(tmp_path))


def test_audit_reports_a_label_with_more_spans_than_printed_values(cfg, tmp_path):
    """Spans and printed values pair one to one: a label that loses a printed value must not
    have its unmatched span skipped by the pairing."""
    write_dataset(cfg, tmp_path)
    path = tmp_path / "extended.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    row = next(r for r in rows if any(label["spans"] for label in r["fields"].values()))
    field = next(f for f, label in row["fields"].items() if label["spans"])
    row["fields"][field]["as_printed"] = row["fields"][field]["as_printed"][:-1]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    spans = len(row["fields"][field]["spans"])
    assert f"{row['filename']}: {field} has {spans} spans for {spans - 1} printed values" in audit(tmp_path)
