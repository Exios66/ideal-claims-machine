"""Content noise (spec section 9, layer 1): what a claimant writes wrongly or unclearly, printed
in the text and the PDF alike, labelled as the page states it, with the truth kept aside."""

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
from icm.generate import generate, generate_claim
from icm.noise import content
from icm.render.to_text import render_text
from icm.schema import contract

from .conftest import LOBS

CFG = GenConfig(n_claims=60, seed=41, defect_rate=0.5, content_noise_rate=0.5, lob_weights={lob: 1.0 for lob in LOBS})


@pytest.fixture(scope="module")
def claims():
    return list(generate(CFG))


@pytest.fixture(scope="module")
def dataset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("content")
    write_dataset(CFG, out)
    return out


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def _changes(claims):
    for gen in claims:
        for doc, layout, record in zip(gen.documents, gen.layouts, gen.content):
            for name, change in record["fields"].items():
                yield gen, doc, layout, name, change


def test_every_treatment_occurs(claims):
    kinds = {c["kind"] for *_, c in _changes(claims)}
    assert kinds == {"reformat", "misstate", "ambiguous", "unknown"}


def test_only_the_claimant_writes_noise(claims):
    for gen, doc, *_ in _changes(claims):
        assert doc.group_role in content.ROLES


def test_the_page_and_the_label_agree(claims):
    """The layout (and so the PDF) prints what the text says, and spans hold it."""
    for gen in claims:
        for doc, layout in zip(gen.documents, gen.layouts):
            assert render_text(layout).text() == doc.doc_text
            for label in doc.fields.values():
                for (s, e), printed in zip(label.spans, label.as_printed):
                    assert doc.doc_text[s:e] == printed


def test_each_treatment_is_labelled_as_the_page_states_it(claims):
    for gen, doc, _, name, change in _changes(claims):
        label = doc.fields[name]
        kind = change["kind"]
        if kind == "reformat":
            assert label.status == "degraded" and label.value == change["true"]
            assert set(label.as_printed) == {change["printed"]} and change["printed"] in doc.doc_text
        elif kind == "misstate":
            assert label.status == "misstated" and label.value == change["stated"] != change["true"]
            assert change["printed"] in doc.doc_text
        elif kind == "ambiguous":
            assert (label.status, label.presence) == ("ambiguous", "pending_annotation")
            assert len(set(label.as_printed)) == 2, "two readings on one page"
        else:
            assert name == "policy_number" and (label.status, label.presence) == ("absent", "schema_documented_absence")
            assert str(change["true"]) not in doc.doc_text


def test_the_claim_itself_never_changes(claims):
    clean = GenConfig(**{**CFG.model_dump(), "content_noise_rate": 0.0})
    for gen in claims[:20]:
        again = generate_claim(clean, gen.claim.index)
        assert again.claim == gen.claim and again.decision == gen.decision
        assert [d.doc_kind for d in again.documents] == [d.doc_kind for d in gen.documents]


def test_a_lost_core_field_goes_to_review(claims, dataset):
    truth = {r["filename"]: r for r in _read(dataset / "ground_truth.jsonl")}
    lost = 0
    for record in _read(dataset / "extended.jsonl"):
        written = record.get("content_noise")
        if written and written["core_fields_lost"]:
            lost += 1
            row = truth[record["filename"]]
            assert (row["review_expected"], row["expected_stage"]) == ("true", "review")
    assert lost


def test_the_dataset_conforms(dataset):
    assert audit(dataset) == []


def test_a_package_states_what_most_of_its_documents_say(dataset):
    documents = {r["document_id"]: r for r in _read(dataset / "extended.jsonl")}
    checked = 0
    for record in _read(dataset / "bundles.jsonl"):
        parts = [documents[d["document_id"]] for d in record["documents"]]
        values = [p["fields"]["claim_number"]["value"] for p in parts
                  if p["fields"]["claim_number"]["presence"] == "populated"]
        if len(set(values)) > 1:
            checked += 1
            top = max(values.count(v) for v in set(values))
            leaders = {v for v in values if values.count(v) == top}
            field = record["fields"]["claim_number"]
            if len(leaders) == 1:
                assert field["value"] == leaders.pop()
            else:
                assert (field["status"], field["presence"]) == ("ambiguous", "pending_annotation")
    assert checked


def test_audit_catches_a_misstatement_labelled_as_the_truth(dataset, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(dataset, copy)
    records = _read(copy / "extended.jsonl")
    record = next(r for r in records
                  if any(c["kind"] == "misstate" for c in r.get("content_noise", {}).get("fields", {}).values()))
    name = next(n for n, c in record["content_noise"]["fields"].items() if c["kind"] == "misstate")
    record["fields"][name]["status"] = "clear"
    (copy / "extended.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records))
    assert f"{record['filename']}: {name} was misstated on the page but is not labelled misstated" in audit(copy)


def test_zero_rate_changes_nothing():
    clean = GenConfig(n_claims=5, seed=41, lob_weights={lob: 1.0 for lob in LOBS})
    for index in range(5):
        gen = generate_claim(clean, index)
        assert all(not r["fields"] for r in gen.content)
        assert all(render_text(l).text() == d.doc_text for d, l in zip(gen.documents, gen.layouts))


def test_misstatements_look_like_slips():
    rng = random.Random(3)
    assert sorted(content._transpose(rng, "AB12345")) == sorted("AB12345")
    for _ in range(50):
        name = content._typo(rng, "Quinn Ashworth")
        assert name != "Quinn Ashworth" and abs(len(name) - len("Quinn Ashworth")) <= 1


def test_rate_is_validated():
    with pytest.raises(ValidationError):
        GenConfig(content_noise_rate=1.5)


def test_an_impossible_date_slip_stays_a_real_date(monkeypatch):
    monkeypatch.setattr(content, "_transpose", lambda rng, text: "99-99")
    text, stated = content._misstate("date", "2024-03-31", "2024-03-31", random.Random(0))
    assert text == stated == "2023-03-31"
    # 29 February cannot move to the previous year with replace(); that year is not a leap year.
    text, stated = content._misstate("date", "2024-02-29", "2024-02-29", random.Random(0))
    assert text == stated == "2023-02-28"
