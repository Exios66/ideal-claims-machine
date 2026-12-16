"""Typed correspondence (stack 13): all nine subclasses as threads, every field labelled by
construction and verbatim, urgency printed with its cue and never one value's, demand amounts
only on demands, threads kept whole in one set, a held-out-only layout, and nothing else in a
dataset changed by adding correspondence."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

import pytest
from icm import splits
from icm.audit.balance import coverage
from icm.audit.contract import audit
from icm.classes.registry import CORRESPONDENCE, CORRESPONDENCE_SUBCLASSES
from icm.config import (
    DEFAULT_CORRESPONDENCE_SCENARIOS,
    CorrespondenceMailConfig,
    GenConfig,
    OtherMailConfig,
)
from icm.export.mail import decode_fields
from icm.export.mailroom import write_dataset
from icm.mail.correspondence import (
    HELDOUT_ONLY,
    SCENARIOS,
    TEMPLATES,
    complete,
    generate_correspondence,
)
from pydantic import ValidationError

from .conftest import LOBS

N = 180
CFG = GenConfig(n_claims=12, seed=47, lob_weights={lob: 1.0 for lob in LOBS},
                correspondence_mail=CorrespondenceMailConfig(n_matters=N),
                splits=splits.SplitConfig(split_id="icm-test"))
CUES = {"time-sensitive": "Time-sensitive", "urgent": "URGENT", "critical": "CRITICAL"}


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("corr")
    write_dataset(CFG, out)
    return out


@pytest.fixture(scope="module")
def rows(dataset):
    text = {r["filename"]: r["doc_text"] for r in _read(dataset / "default.jsonl")}
    ext = {r["filename"]: r for r in _read(dataset / "extended.jsonl")}
    return [(gt, ext[gt["filename"]], text[gt["filename"]]) for gt in _read(dataset / "ground_truth.jsonl")
            if ext[gt["filename"]].get("stream") == "correspondence"]


def test_the_dataset_audits_clean(dataset):
    assert audit(dataset) == []


def test_every_subclass_is_written_and_labelled_verbatim(rows):
    subclasses = Counter(gt["expected_subclass"] for gt, _, _ in rows)
    assert set(subclasses) == set(CORRESPONDENCE_SUBCLASSES)
    # the default scenario mix gives each subclass about the same share
    assert max(subclasses.values()) < 2 * min(subclasses.values())
    for gt, ext, text in rows:
        assert (gt["expected"], gt["expected_specialist"]) == ("correspondence", CORRESPONDENCE.specialist)
        truth = decode_fields(gt["gt_fields"], dict(CORRESPONDENCE.field_types))
        assert truth["communication_type"] == gt["expected_subclass"]
        for field in ("sender", "communication_date", "subject_matter"):
            assert truth[field] and truth[field] in text, (gt["filename"], field)
        if truth["recipient"]:
            assert truth["recipient"] in text
        for field in ("action_items", "additional_recipients"):
            assert all(v in text for v in truth[field]), (gt["filename"], field)
        for field, label in ext["fields"].items():
            for (s, e), printed in zip(label["spans"], label["as_printed"]):
                assert text[s:e] == printed, (gt["filename"], field)


def test_demand_amounts_only_on_demands_and_printed(rows):
    for gt, _, text in rows:
        amount = decode_fields(gt["gt_fields"], dict(CORRESPONDENCE.field_types))["demand_amount"]
        if gt["expected_subclass"] in ("demand", "attorney_demand"):
            assert amount is not None and f"${float(amount):,.2f}" in text
            assert gt["gt_fields"]["intent"] == "payment_demand"
        else:
            assert amount is None


def test_urgency_is_printed_and_no_value_dominates(rows):
    by_sub: dict[str, Counter] = defaultdict(Counter)
    for gt, _, text in rows:
        urgency = gt["gt_fields"]["urgency"]
        by_sub[gt["expected_subclass"]][urgency] += 1
        if urgency in CUES and gt["expected_subclass"] != "press_release":
            assert CUES[urgency] in text, (gt["filename"], urgency)
        if gt["expected_subclass"] == "press_release":
            assert ("EMBARGOED" in text) == (urgency == "time-sensitive")
    for sub, counts in by_sub.items():
        assert len(counts) > 1 and max(counts.values()) / sum(counts.values()) < 0.9, (sub, counts)


def test_threads_stay_whole_and_linked(rows):
    matters: dict[str, list] = defaultdict(list)
    for gt, ext, _ in rows:
        matters[gt["matter_id"]].append((gt, ext))
    scenarios = Counter()
    for matter, docs in matters.items():
        scenario = {ext["expectations"]["scenario"] for _, ext in docs}
        assert len(scenario) == 1
        (scenario,) = scenario
        scenarios[scenario] += 1
        ordered = sorted(docs, key=lambda d: int(d[0]["thread_position"]))
        assert [gt["expected_subclass"] for gt, _ in ordered] == list(SCENARIOS[scenario])
        assert len({ext["set"] for _, ext in docs}) == 1
        dates = [gt["gt_fields"]["communication_date"] for gt, _ in ordered]
        assert dates == sorted(dates), matter
        ids = {gt["document_id"] for gt, _ in docs}
        for gt, _ in docs:
            assert set(gt["related_document_ids"]) == ids - {gt["document_id"]}
        if scenario == "vendor_dispute":
            amounts = {gt["gt_fields"]["demand_amount"] for gt, _ in docs} - {""}
            assert len(amounts) == 1, matter
    assert scenarios["vendor_dispute"] and scenarios["kickoff"] and scenarios["policy_change"]


def test_sets_are_exact_and_held_out_layouts_stay_held_out(dataset, rows):
    sets_of = {gt["matter_id"]: ext["set"] for gt, ext, _ in rows}
    assert Counter(sets_of.values()) == Counter(splits.sizes(N, CFG.splits.sets))
    variants = Counter((ext["expectations"]["variant"], ext["set"]) for _, ext, _ in rows)
    assert variants[("forwarded_email", "heldout")]
    assert not any(v in HELDOUT_ONLY and s != "heldout" for v, s in variants)
    for gt, ext, text in rows:
        assert gt["split"] == splits.hf_split(ext["set"])
        assert ("Forwarded message" in text) == (ext["expectations"]["variant"] == "forwarded_email")
    manifest = json.loads((dataset / "splits" / "icm-test" / "manifest.json").read_text())
    assert manifest["matters_by_stream"]["correspondence"] == splits.sizes(N, CFG.splits.sets)


def test_correspondence_writes_no_triage_rows(dataset):
    assert not (dataset / "other_bin.jsonl").exists()


def test_adding_correspondence_never_changes_anything_else(tmp_path):
    with_other = CFG.model_copy(update={"other_mail": OtherMailConfig(n_matters=40), "correspondence_mail": None})
    write_dataset(with_other, tmp_path / "a")
    write_dataset(with_other.model_copy(update={"correspondence_mail": CorrespondenceMailConfig(n_matters=50)}),
                  tmp_path / "b")
    for name in ("default.jsonl", "ground_truth.jsonl", "dfe.jsonl", "packages.jsonl", "bundles.jsonl",
                 "other_bin.jsonl"):
        b = [line for line in (tmp_path / "b" / name).read_text().splitlines()
             if "ICM-CORR-" not in line and "-correspondence-" not in line]
        assert b == (tmp_path / "a" / name).read_text().splitlines(), name


def test_floors_bind_every_subclass_only_with_the_correspondence_stream(tmp_path, dataset):
    def corr(failures):
        return [f for f in failures if f.startswith("correspondence/")]

    # with the stream: all nine subclasses are bound in every set, and all are met
    assert corr(coverage(dataset, floor=1)["failures"]) == []
    assert len(corr(coverage(dataset, floor=10_000)["failures"])) == 9 * 3
    # the other bin alone writes correspondence in passing (email, demand): unwritten subclasses are not bound
    write_dataset(CFG.model_copy(update={"correspondence_mail": None, "other_mail": OtherMailConfig(n_matters=60)}),
                  tmp_path)
    failures = corr(coverage(tmp_path, floor=10_000)["failures"])
    assert failures and {f.split(" ")[0] for f in failures} <= {"correspondence/email", "correspondence/demand"}


def test_every_template_renders_with_every_scenario():
    import random
    from datetime import date

    from icm.mail.correspondence import _thread

    for subclass, make in TEMPLATES.items():
        for scenario in SCENARIOS:
            t = _thread(random.Random(3), date(2026, 10, 1), heldout=True)
            if scenario == "kickoff":
                t.facts["project"] = "Larkspur"  # the kickoff memo, first in the thread, names it
            layout, values = make(t, scenario)
            variant = values.pop("_variant", subclass)
            assert values["communication_type"] == subclass and set(values) - {"_kind"} == set(CORRESPONDENCE.scored)
            if subclass in SCENARIOS[scenario]:
                # The topic and the tone are set once the template has written the document.
                values, _ = complete(t, scenario, subclass, variant, layout, values)
                assert set(values) == set(CORRESPONDENCE.field_types)
            assert values["intent"] in CORRESPONDENCE.vocabularies["intent"]


def test_generation_is_deterministic():
    first = [d.label.doc_text for m in generate_correspondence(CFG) for d in m.documents]
    assert first == [d.label.doc_text for m in generate_correspondence(CFG) for d in m.documents]


def test_the_default_scenarios_are_the_templates_scenarios():
    assert set(DEFAULT_CORRESPONDENCE_SCENARIOS) == set(SCENARIOS)
    assert {s for subs in SCENARIOS.values() for s in subs} == set(CORRESPONDENCE_SUBCLASSES)


@pytest.mark.parametrize("bad", [{"scenario_weights": {"lunch": 1.0}}, {"scenario_weights": {"kickoff": 0.0}},
                                 {"n_matters": -1}, {"scenario_weights": {"kickoff": float("nan")}}])
def test_bad_correspondence_configs_are_refused(bad):
    with pytest.raises(ValidationError):
        CorrespondenceMailConfig(**bad)
