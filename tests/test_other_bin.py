"""The ``other`` bin (stack 12): every kind labelled verbatim against the proposed other/core.v1,
the last-resort calibration groups (must be other, must not be other, boundary pairs), triage
expectations, per-stream experiment sets with held-out-only layouts, the primer, and claims
untouched by adding mail."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from icm import splits
from icm.audit.contract import audit
from icm.classes.registry import OTHER, OTHER_KINDS
from icm.config import GenConfig, OtherMailConfig
from icm.export.mailroom import write_dataset
from icm.mail.other import HELDOUT_ONLY, TEMPLATES, TRIAGE, generate_other

from .conftest import LOBS

LINES = {lob: 1.0 for lob in LOBS}
CFG = GenConfig(n_claims=12, seed=41, lob_weights=LINES, other_mail=OtherMailConfig(n_matters=160),
                splits=splits.SplitConfig(split_id="icm-test"))


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("other")
    write_dataset(CFG, out)
    return out


@pytest.fixture(scope="module")
def mail_rows(dataset):
    truth = {r["filename"]: r for r in _read(dataset / "ground_truth.jsonl")}
    ext = {r["filename"]: r for r in _read(dataset / "extended.jsonl")}
    return [(truth[n], ext[n]) for n in truth if ext[n].get("stream") == "other"]


def test_the_dataset_audits_clean(dataset):
    assert audit(dataset) == []


def test_every_field_of_every_class_counts_as_decided(dataset):
    completeness = json.loads((dataset / "manifest.json").read_text())["label_completeness"]
    assert completeness["needs_annotation"] == 0 and "missing" not in completeness["presence_codes"]


def test_every_kind_is_generated_and_labelled_verbatim(mail_rows, dataset):
    text = {r["filename"]: r["doc_text"] for r in _read(dataset / "default.jsonl")}
    others = [(gt, ext) for gt, ext in mail_rows if gt["expected"] == "other"]
    kinds = Counter(gt["expected_subclass"] for gt, _ in others)
    assert set(kinds) == set(OTHER_KINDS)
    assert kinds.most_common(1)[0][0] == "invoice"
    for gt, ext in others:
        assert gt["expected_specialist"] == OTHER.specialist == "digital_forensics_expert"
        presence = json.loads(gt["gt_fields"]["gt_presence"])
        assert set(presence) == set(OTHER.field_types)
        assert presence["other_kind"] == presence["triage_action"] == "populated"
        assert gt["gt_fields"]["other_kind"] == gt["expected_subclass"]
        assert gt["gt_fields"]["triage_action"] == TRIAGE[gt["expected_subclass"]]
        for field, label in ext["fields"].items():
            for (s, e), printed in zip(label["spans"], label["as_printed"]):
                assert text[gt["filename"]][s:e] == printed, (gt["filename"], field)


def test_calibration_groups(mail_rows):
    groups = Counter((gt["expected"], ext["expectations"]["calibration_group"]) for gt, ext in mail_rows)
    assert groups[("other", "must_be_other")] and groups[("other", "boundary_pair")]
    assert groups[("insurance_claim", "must_not_be_other")] and groups[("correspondence", "must_not_be_other")]
    assert groups[("correspondence", "boundary_pair")] == groups[("other", "boundary_pair")]
    for gt, ext in mail_rows:
        expect = ext["expectations"]
        if gt["expected"] == "other":
            assert expect["reclaim_class"] == "none" and expect["triage_action"] != "reclaim"
        else:
            assert (expect["triage_action"], expect["reclaim_class"]) == ("reclaim", gt["expected"])
            assert expect["other_risk"] in ("high", "medium")


def test_a_boundary_pair_is_one_invoice_and_its_demand(mail_rows):
    by_matter: dict[str, list] = {}
    for gt, ext in mail_rows:
        by_matter.setdefault(gt["matter_id"], []).append((gt, ext))
    pairs = [docs for docs in by_matter.values() if len(docs) == 2]
    assert pairs
    for docs in pairs:
        (inv, _), (demand, _) = sorted(docs, key=lambda d: d[0]["expected"] != "other")
        assert (inv["expected_subclass"], demand["expected"], demand["expected_subclass"]) == (
            "invoice", "correspondence", "demand")
        assert demand["gt_fields"]["sender"] == inv["gt_fields"]["issuer"]
        assert demand["gt_fields"]["demand_amount"] == inv["gt_fields"]["total_amount"]
        assert inv["gt_fields"]["reference_number"] in demand["gt_fields"]["subject_matter"]
        assert demand["gt_fields"]["intent"] == "payment_demand"
        assert inv["split"] == demand["split"]
        # the letter says the invoice is past its due date
        assert demand["gt_fields"]["communication_date"] > inv["gt_fields"]["due_date"]


def test_triage_rows_follow_the_last_resort_rule(dataset, mail_rows):
    rows = {r["document_id"]: r for r in _read(dataset / "other_bin.jsonl")}
    assert set(rows) == {gt["document_id"] for gt, _ in mail_rows}
    for gt, _ in mail_rows:
        row = rows[gt["document_id"]]
        assert row["expected_other"] == (gt["expected"] == "other")
        assert (row["triage_action"] == "reclaim") == (gt["expected"] != "other")


def test_each_stream_is_split_exactly_and_held_out_layouts_stay_held_out(dataset, mail_rows):
    sets_of: dict[str, set[str]] = {}
    for gt, ext in mail_rows:
        sets_of.setdefault(gt["matter_id"], set()).add(ext["set"])
        assert gt["split"] == splits.hf_split(ext["set"])
        variant = ext["expectations"].get("variant")
        if variant in HELDOUT_ONLY.get(gt["expected_subclass"], ()):
            assert ext["set"] == "heldout", gt["filename"]
    assert all(len(s) == 1 for s in sets_of.values())
    assert Counter(next(iter(s)) for s in sets_of.values()) == Counter(splits.sizes(160, CFG.splits.sets))
    variants = {ext["expectations"].get("variant") for gt, ext in mail_rows if ext["set"] == "heldout"}
    assert "utility_bill" in variants
    source = json.loads((dataset / "splits" / "icm-test" / "manifest.json").read_text())
    assert source["matters_by_stream"]["other"] == splits.sizes(160, CFG.splits.sets)


def test_adding_mail_never_changes_a_claim(dataset, tmp_path):
    write_dataset(CFG.model_copy(update={"other_mail": None}), tmp_path)
    for name in ("default.jsonl", "ground_truth.jsonl", "dfe.jsonl", "packages.jsonl", "bundles.jsonl"):
        claims = [line for line in (dataset / name).read_text().splitlines() if "ICM-OTHER-" not in line
                  and "-other-" not in line]
        assert claims == (tmp_path / name).read_text().splitlines(), name
    assert not (tmp_path / "other_bin.jsonl").exists()


def test_every_template_renders_on_its_own():
    import random
    from datetime import date

    from icm.mail.other import Ctx

    for kind, make in TEMPLATES.items():
        for variant in ("vendor_invoice", "past_due_invoice", "utility_bill") if kind == "invoice" else (kind,):
            doc, values = make(Ctx(random.Random(7), date(2026, 11, 1), variant))
            assert values["other_kind"] == kind and set(values) <= set(OTHER.field_types)


def test_generation_is_deterministic():
    first = [m.documents[0].label.doc_text for m in generate_other(CFG)]
    assert first == [m.documents[0].label.doc_text for m in generate_other(CFG)]


@pytest.mark.parametrize("bad", [{"kind_weights": {"memo": 1.0}}, {"kind_weights": {"invoice": 0.0}},
                                 {"n_matters": -1}, {"pair_rate": 1.5}])
def test_bad_other_configs_are_refused(bad):
    with pytest.raises(ValidationError):
        OtherMailConfig(**bad)


def test_the_primer_covers_every_kind_from_dev_only(dataset, tmp_path):
    from icm.classes.attachment import ATTACHMENT_KINDS
    from icm.primer import build_primer

    build_primer(dataset, tmp_path)
    other = json.loads((tmp_path / "other-templates.json").read_text())
    att = json.loads((tmp_path / "attachment-templates.json").read_text())
    assert [c["kind"] for c in other["kinds"]] == list(OTHER_KINDS)
    assert {c["kind"] for c in other["reclaim"]} == {"claim_note", "invoice_email", "dunning_letter"}
    assert [c["kind"] for c in att["kinds"]] == list(ATTACHMENT_KINDS)
    dev = {r["document_id"] for r in _read(dataset / "extended.jsonl") if r.get("set") == "dev"}
    shown = [e["document_id"] for doc in (other, att) for c in doc["kinds"] + doc.get("reclaim", []) for e in c["examples"]]
    assert shown and set(shown) <= dev
    primer = (tmp_path / "other-bin-primer.md").read_text()
    assert "final option" in primer
    assert not any(v.replace("_", " ") in primer.lower() for vs in HELDOUT_ONLY.values() for v in vs)


def test_a_past_due_notice_is_over_30_days_past_due():
    import random
    from datetime import date, timedelta

    from icm.mail.other import Ctx, invoice

    received = date(2026, 11, 1)
    for seed in range(40):
        _, values = invoice(Ctx(random.Random(seed), received, "past_due_invoice"))
        assert date.fromisoformat(values["due_date"]) + timedelta(days=30) < received
        _, values = invoice(Ctx(random.Random(seed), received, "vendor_invoice"))
        assert date.fromisoformat(values["due_date"]) > received
