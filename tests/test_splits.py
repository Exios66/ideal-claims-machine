"""Experiment sets (dev, calibration, held-out): every matter in one set, exact sizes, the sealed
set on the Hub's ``test`` split, a held-out look the other sets never see, and output unchanged
when no sets are configured."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from icm import splits
from icm.audit.contract import audit
from icm.classes import REGISTRY, spec_for
from icm.config import GenConfig
from icm.export.mailroom import split_of, write_dataset
from icm.render import skins
from icm.schema import contract
from pydantic import ValidationError

from .conftest import LOBS

SETS = {"dev": 0.3, "calibration": 0.35, "heldout": 0.35}
CFG = GenConfig(n_claims=40, seed=17, lob_weights={lob: 1.0 for lob in LOBS},
                splits=splits.SplitConfig(split_id="icm-test", sets=SETS))


@pytest.fixture(scope="module")
def dataset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("splits")
    write_dataset(CFG, out)
    return out


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


# --- the size rule ----------------------------------------------------------------------------


@pytest.mark.parametrize("n", [0, 1, 2, 7, 10, 99, 100, 101, 1000])
def test_sizes_are_exact(n):
    got = splits.sizes(n, SETS)
    assert sum(got.values()) == n
    for name, w in SETS.items():
        assert abs(got[name] - n * w) < 1


def test_sizes_break_ties_by_name():
    assert splits.sizes(1, {"b": 1.0, "a": 1.0}) == {"a": 1, "b": 0}
    assert splits.sizes(100, {"dev": 0.3, "calibration": 0.35, "heldout": 0.35}) == {
        "calibration": 35, "dev": 30, "heldout": 35}


@pytest.mark.parametrize("bad", [
    {"dev": 1.0},                                 # no held-out set
    {"dev": 0.5, "Held": 0.5, "heldout": 0.1},    # not a set name
    {"heldout": 0.0},                             # no positive total
    {"dev": -1.0, "heldout": 1.0},                # negative
    {"dev": float("nan"), "heldout": 1.0},        # not finite
])
def test_bad_sets_are_refused(bad):
    with pytest.raises(ValidationError):
        splits.SplitConfig(sets=bad)


@pytest.mark.parametrize("bad", ["", "ICM-v1", "icm v1", "-icm", "x" * 65])
def test_bad_split_ids_are_refused(bad):
    with pytest.raises(ValidationError):
        splits.SplitConfig(split_id=bad)


def test_assignment_is_deterministic_and_matches_the_sizes():
    drawn = [splits.set_of(CFG, i) for i in range(CFG.n_claims)]
    assert drawn == [splits.set_of(CFG, i) for i in range(CFG.n_claims)]
    assert Counter(drawn) == Counter(splits.sizes(CFG.n_claims, SETS))
    other_seed = CFG.model_copy(update={"seed": CFG.seed + 1})
    assert drawn != [splits.set_of(other_seed, i) for i in range(CFG.n_claims)]


def test_without_sets_nothing_is_assigned():
    assert splits.set_of(GenConfig(n_claims=3), 0) is None


def test_hub_split_follows_the_set():
    assert splits.hf_split("heldout") == "test"
    assert {splits.hf_split(s) for s in ("dev", "calibration", "pool")} == {"train"}


@pytest.mark.parametrize(("chars", "band"), [(0, "<=4k"), (16_000, "<=4k"), (16_004, "<=16k"),
                                             (64_004, "<=32k"), (128_004, ">32k")])
def test_token_band(chars, band):
    assert splits.token_band("x" * chars) == band


# --- the written split ------------------------------------------------------------------------


def test_the_dataset_audits_clean(dataset):
    assert audit(dataset) == []


def test_every_document_and_package_has_one_set(dataset):
    rows = _read(dataset / "splits" / "icm-test" / "assignments.jsonl")
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    expected = {r["document_id"] for r in _read(dataset / "ground_truth.jsonl")}
    expected |= {r["document_id"] for r in _read(dataset / "bundles_ground_truth.jsonl")}
    assert set(ids) == expected
    assert {r["set"] for r in rows} <= set(SETS)
    assert ids == sorted(ids)


def test_a_matter_never_spans_two_sets(dataset):
    sets_of: dict[str, set[str]] = {}
    for row in _read(dataset / "splits" / "icm-test" / "assignments.jsonl"):
        sets_of.setdefault(row["component"], set()).add(row["set"])
    assert len(sets_of) == CFG.n_claims
    assert all(len(s) == 1 for s in sets_of.values())
    matters = Counter(next(iter(s)) for s in sets_of.values())
    assert matters == Counter(splits.sizes(CFG.n_claims, SETS))


def test_rows_carry_the_runbook_columns(dataset):
    want = {"band", "component", "doc_class", "hf_split", "id", "set", "subclass", "tuned", "unit", "unit_kind"}
    for row in _read(dataset / "splits" / "icm-test" / "assignments.jsonl"):
        assert set(row) == want
        assert row["hf_split"] == splits.hf_split(row["set"])
        assert row["unit"] == f"{row['doc_class']}/{row['subclass']}"
        assert row["doc_class"] in REGISTRY
        assert row["subclass"] in spec_for(row["doc_class"]).subclasses


def test_the_hub_split_and_extended_rows_follow_the_set(dataset):
    assigned = {r["id"]: r["set"] for r in _read(dataset / "splits" / "icm-test" / "assignments.jsonl")}
    extended = {r["filename"]: r for r in _read(dataset / "extended.jsonl")}
    for row in _read(dataset / "ground_truth.jsonl"):
        assert extended[row["filename"]]["set"] == assigned[row["document_id"]]
        assert row["split"] == splits.hf_split(assigned[row["document_id"]])
        assert split_of(row["filename"]) == row["split"]


def test_the_source_manifest_matches_the_file(dataset):
    import hashlib

    directory = dataset / "splits" / "icm-test"
    source = json.loads((directory / "manifest.json").read_text())
    assert source["files"]["assignments.jsonl"] == hashlib.sha256(
        (directory / "assignments.jsonl").read_bytes()).hexdigest()
    counted = Counter(r["set"] for r in _read(directory / "assignments.jsonl"))
    assert source["sizes"] == {k: counted.get(k, 0) for k in SETS}
    assert source["schema"] == splits.ROW_SCHEMA and source["retired"] == {}
    assert len(source["dataset"]["revision"]) == 40
    top = json.loads((dataset / "manifest.json").read_text())
    assert top["experiment_sets"]["split_id"] == "icm-test"
    assert "splits/icm-test/assignments.jsonl" in top["files"]


def test_a_tampered_split_is_found(dataset, tmp_path):
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(dataset, copy)
    path = copy / "splits" / "icm-test" / "assignments.jsonl"
    rows = _read(path)
    rows[0]["set"] = next(s for s in SETS if s != rows[0]["set"])
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    found = audit(copy)
    assert any("does not hash" in f for f in found)
    assert any("split across experiment sets" in f or "disagrees" in f for f in found)


# --- held-out isolation -----------------------------------------------------------------------


def test_held_out_palettes_are_never_used_elsewhere():
    assert not set(skins.HELDOUT_PALETTES) & set(skins.PALETTES)
    for i in range(30):
        for heldout in (False, True):
            skin = skins.pick_skin(7, f"Carrier {i}", i, "claim_form", heldout=heldout)
            pool = skins.HELDOUT_PALETTES if heldout else skins.PALETTES
            assert (skin.accent, skin.tint) in pool


# --- no sets: unchanged output ----------------------------------------------------------------


def test_without_sets_the_manifest_carries_no_split(tmp_path):
    manifest = write_dataset(GenConfig(n_claims=3, seed=2), tmp_path)
    assert "splits" not in manifest["config"] and "experiment_sets" not in manifest
    assert not (tmp_path / "splits").exists()
    assert all("set" not in r for r in _read(tmp_path / "extended.jsonl"))


# --- icm coverage -----------------------------------------------------------------------------


def test_coverage_puts_the_generated_sets_beside_a_baseline(dataset, tmp_path):
    from icm.audit.balance import coverage

    baseline = tmp_path / "assignments.jsonl"
    baseline.write_text("".join(json.dumps(r) + "\n" for r in [
        {"id": "a", "doc_class": "insurance_claim", "subclass": "auto", "set": "dev"},
        {"id": "b", "doc_class": "correspondence", "subclass": "email", "set": "pool"},
    ]))
    report = coverage(dataset, baseline)
    assert report["sets"] == ["calibration", "dev", "heldout", "pool"]
    cells = {(c["doc_class"], c["subclass"], c["set"]): c for c in report["cells"]}
    generated = Counter((r["expected"], r["expected_subclass"], json.loads(
        (dataset / "extended.jsonl").read_text().splitlines()[i])["set"])
        for i, r in enumerate(_read(dataset / "ground_truth.jsonl")))
    assert sum(c["generated"] for c in report["cells"]) == sum(generated.values())
    assert cells[("insurance_claim", "auto", "dev")]["baseline"] == 1
    assert cells[("correspondence", "email", "pool")] == {
        "doc_class": "correspondence", "subclass": "email", "set": "pool", "baseline": 1, "generated": 0, "total": 1}
    assert report["failures"] == []
    stats = report["evidence"]["insurance_claim"]
    assert stats["claim_number"]["valued"] > 0 and 0 < stats["claim_type"]["dominant"] <= 1


def test_coverage_fails_a_missed_floor_or_ceiling(dataset):
    from icm.audit.balance import coverage

    report = coverage(dataset, floor=10_000, max_dominant=0.0)
    assert any("< floor 10000" in f for f in report["failures"])
    assert any("insurance_claim.claim_type" in f for f in report["failures"])
    # A floor binds only the subclasses of lines the config weights: no failure names the others.
    asked = {contract.subclass_for(k) for k, w in CFG.lob_weights.items() if w > 0}
    named = {f.split()[0].split("/")[1] for f in report["failures"] if f.startswith("insurance_claim/")}
    assert named <= asked and not any("/carrier " in f for f in report["failures"])


def test_a_floor_binds_only_the_lines_the_config_weights(tmp_path):
    from icm.audit.balance import coverage

    write_dataset(GenConfig(n_claims=6, seed=3, lob_weights={"auto": 1.0}), tmp_path)
    report = coverage(tmp_path, floor=1)
    assert report["failures"] == []
    # A weighted line the dataset failed to produce still fails the floor.
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    manifest["config"]["lob_weights"]["medicare_pde"] = 1.0
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    assert [f for f in coverage(tmp_path, floor=1)["failures"] if f.startswith("insurance_claim/pde ")]
