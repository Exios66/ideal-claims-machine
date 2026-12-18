"""Foreign documents and panning seeds (stack 16): unrelated mail in a claim file's envelope that
the DFE must flag ``foreign_document`` and detach to the ``other`` bin, and ``other`` documents
inside correspondence threads that routing must leave in the bin. Both are of class ``other``,
labelled by construction, in the right set, with a triage row; at rate 0 nothing changes."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from icm import splits
from icm.audit.contract import audit
from icm.classes.registry import OTHER
from icm.config import CorrespondenceMailConfig, GenConfig
from icm.export.mail import decode_fields
from icm.export.mailroom import write_dataset
from icm.mail import foreign
from icm.mail.correspondence import (
    PANNING_DEFAULT,
    PANNING_KINDS,
    SCENARIOS,
    generate_correspondence,
)
from icm.mail.other import HELDOUT_ONLY

from .conftest import LOBS

SETS = splits.SplitConfig(split_id="icm-test")
BASE = GenConfig(n_claims=40, seed=71, file_defect_rate=0.3, lob_weights={lob: 1.0 for lob in LOBS}, splits=SETS,
                 correspondence_mail=CorrespondenceMailConfig(n_matters=60))
CFG = BASE.model_copy(update={"foreign_document_rate": 0.4, "correspondence_mail": CorrespondenceMailConfig(
    n_matters=60, panning_seed_rate=0.4)})


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("fp")
    write_dataset(CFG, out)
    return out


@pytest.fixture(scope="module")
def rows(dataset):
    text = {r["filename"]: r["doc_text"] for r in _read(dataset / "default.jsonl")}
    ext = {r["filename"]: r for r in _read(dataset / "extended.jsonl")}
    return [(gt, ext[gt["filename"]], text[gt["filename"]]) for gt in _read(dataset / "ground_truth.jsonl")]


def test_the_dataset_audits_clean(dataset):
    assert audit(dataset) == []


def test_foreign_documents_are_other_mail_in_the_claims_set_and_package(dataset, rows):
    found = [(gt, ext) for gt, ext, _ in rows if ext.get("stream") == "foreign"]
    assert 8 <= len(found) <= 24  # 40 claim files at 0.4
    claim_sets = {gt["matter_id"]: ext["set"] for gt, ext, _ in rows if gt["group_role"] == "claim_form"}
    sizes = {gt["matter_id"]: int(gt["thread_size"]) for gt, _, _ in rows if gt["group_role"] == "claim_form"}
    packages = {p["matter_id"]: p for p in _read(dataset / "packages.jsonl")}
    for gt, ext in found:
        expect = ext["expectations"]
        assert (gt["expected"], gt["expected_specialist"]) == ("other", OTHER.specialist)
        assert gt["expected_subclass"] in foreign.KINDS and gt["matter_id"].startswith("ICM-FOREIGN-")
        assert ext["set"] == claim_sets[expect["arrived_with"]]
        assert 1 <= expect["after_position"] < sizes[expect["arrived_with"]]
        (entry,) = packages[expect["arrived_with"]]["foreign"]
        assert entry["document_id"] == gt["document_id"]
        assert (entry["flags"], entry["disposition"], entry["route_to"]) == (["foreign_document"], "detach", "other")
    assert sum(len(p.get("foreign", [])) for p in packages.values()) == len(found)


def test_panning_seeds_sit_in_threads_and_stay_other(rows):
    threads: dict[str, list] = {}
    for gt, ext, _ in rows:
        if ext.get("stream") == "correspondence":
            threads.setdefault(gt["matter_id"], []).append((gt, ext))
    seeded = 0
    for docs in threads.values():
        ordered = sorted(docs, key=lambda d: int(d[0]["thread_position"]))
        seeds = [(gt, ext) for gt, ext in ordered if gt["expected"] == "other"]
        assert len(seeds) <= 1
        for gt, ext in seeds:
            seeded += 1
            expect = ext["expectations"]
            assert expect["calibration_group"] == "panning_seed" and expect["seeded_in"] == "correspondence"
            assert gt["expected_subclass"] in PANNING_KINDS.get(expect["scenario"], PANNING_DEFAULT)
            assert int(gt["thread_position"]) > 1  # after the thread's first document
            # the rest of the thread is the scenario's, in order
            rest = [g["expected_subclass"] for g, _ in ordered if g["expected"] != "other"]
            assert rest == list(SCENARIOS[expect["scenario"]])
            assert expect["variant"] not in HELDOUT_ONLY.get(gt["expected_subclass"], ()) or ext["set"] == "heldout"
    assert 12 <= seeded <= 40  # 60 threads at 0.4


def test_every_other_document_has_its_triage_row(dataset, rows):
    bin_rows = {r["document_id"]: r for r in _read(dataset / "other_bin.jsonl")}
    others = {gt["document_id"]: (gt, ext) for gt, ext, _ in rows if gt["expected"] == "other"}
    assert set(bin_rows) == set(others)
    groups = Counter(r["calibration_group"] for r in bin_rows.values())
    assert set(groups) == {"foreign_document", "panning_seed"}
    for doc_id, row in bin_rows.items():
        gt, _ = others[doc_id]
        assert row["expected_other"] and row["reclaim_class"] == "none"
        assert row["triage_action"] == gt["gt_fields"]["triage_action"]


def test_their_labels_are_verbatim(rows):
    for gt, ext, text in rows:
        if gt["expected"] != "other":
            continue
        truth = decode_fields(gt["gt_fields"], dict(OTHER.field_types))
        assert truth["other_kind"] == gt["expected_subclass"]
        for field, label in ext["fields"].items():
            for (s, e), printed in zip(label["spans"], label["as_printed"]):
                assert text[s:e] == printed, (gt["filename"], field)


def test_claims_and_thread_documents_never_change(tmp_path, dataset):
    write_dataset(BASE, tmp_path)
    for name in ("default.jsonl", "ground_truth.jsonl", "dfe.jsonl", "bundles.jsonl", "claims.jsonl",
                 "file_defects.jsonl"):
        a = [line for line in (tmp_path / name).read_text().splitlines()
             if "-correspondence-" not in line and "ICM-CORR-" not in line]
        b = [line for line in (dataset / name).read_text().splitlines()
             if "-foreign-" not in line and "-correspondence-" not in line and "ICM-CORR-" not in line]
        assert a == b, name
    # packages only gain the foreign list
    plain = [{k: v for k, v in p.items() if k != "foreign"} for p in _read(dataset / "packages.jsonl")]
    assert plain == _read(tmp_path / "packages.jsonl")
    # threads keep every document's text; a seed only adds one
    def texts(cfg):
        return {(m.matter_id, d.label.doc_text) for m in generate_correspondence(cfg) for d in m.documents
                if d.doc_class != "other"}
    assert texts(BASE) == texts(CFG)


def test_rate_zero_leaves_the_config_record_alone():
    from icm.export.mailroom import config_record

    record = config_record(BASE)
    assert "foreign_document_rate" not in record and "panning_seed_rate" not in record["correspondence_mail"]
    record = config_record(CFG)
    assert record["foreign_document_rate"] == 0.4 and record["correspondence_mail"]["panning_seed_rate"] == 0.4


def test_the_audit_catches_a_package_that_drops_its_foreign_document(dataset, tmp_path):
    import shutil

    broken = tmp_path / "broken"
    shutil.copytree(dataset, broken)
    lines = []
    dropped = False
    for p in _read(dataset / "packages.jsonl"):
        if p.get("foreign") and not dropped:
            p["foreign"], dropped = [], True
        lines.append(json.dumps(p, ensure_ascii=False, sort_keys=True))
    (broken / "packages.jsonl").write_text("".join(line + "\n" for line in lines))
    findings = audit(broken)
    assert any("foreign document" in f and "not listed" in f for f in findings), findings


def test_the_audit_catches_a_foreign_document_listed_twice(dataset, tmp_path):
    import shutil

    broken = tmp_path / "broken"
    shutil.copytree(dataset, broken)
    packages = _read(dataset / "packages.jsonl")
    entry = next(e for p in packages for e in p.get("foreign", []))
    # Listed again under another claim file: its own listing still matches, the copy must not pass.
    other = next(p for p in packages if entry not in p.get("foreign", []))
    other["foreign"] = [*other.get("foreign", []), entry]
    (broken / "packages.jsonl").write_text(
        "".join(json.dumps(p, ensure_ascii=False, sort_keys=True) + "\n" for p in packages))
    findings = audit(broken)
    assert f"{entry['document_id']}: foreign document listed 2 times in packages" in findings, findings


@pytest.mark.parametrize("bad", [{"foreign_document_rate": 1.5}, {"foreign_document_rate": -0.1}])
def test_bad_foreign_rates_are_refused(bad):
    with pytest.raises(ValidationError):
        GenConfig(**bad)


def test_bad_panning_rates_are_refused():
    with pytest.raises(ValidationError):
        CorrespondenceMailConfig(panning_seed_rate=float("nan"))
