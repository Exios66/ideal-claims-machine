"""Handwritten correspondence (stack 14): letters, demands, notecards and memo replies written by
hand, about a fifth of the eligible subclasses by default, labelled verbatim like typed mail,
with one hand drawn only for held-out matters and the hand and paper in the PDF only."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from icm import splits
from icm.audit.contract import audit
from icm.classes.registry import CORRESPONDENCE
from icm.config import CorrespondenceMailConfig, GenConfig
from icm.export.mail import decode_fields
from icm.export.mailroom import write_dataset
from icm.mail import handwritten
from icm.mail.correspondence import generate_correspondence
from icm.noise.fill import HANDS, HELDOUT_HAND

SETS = splits.SplitConfig(split_id="icm-test")


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def _cfg(n: int, rate: float, **kw) -> GenConfig:
    return GenConfig(n_claims=2, seed=53, splits=SETS,
                     correspondence_mail=CorrespondenceMailConfig(n_matters=n, handwritten_rate=rate), **kw)


def test_about_a_fifth_of_the_eligible_subclasses_are_handwritten():
    counts, written = Counter(), Counter()
    for matter in generate_correspondence(_cfg(1500, 0.2)):
        for doc in matter.documents:
            counts[doc.subclass] += 1
            written[doc.subclass] += doc.expect["handwritten"]
    assert set(written) - {s for s, n in written.items() if n == 0} == set(handwritten.TEMPLATES)
    for subclass in handwritten.TEMPLATES:
        assert 0.14 < written[subclass] / counts[subclass] < 0.26, (subclass, written[subclass], counts[subclass])


def test_the_held_out_hand_is_held_out_only():
    cfg = _cfg(600, 0.5)
    hands = Counter()
    for matter in generate_correspondence(cfg):
        set_name = splits.set_of_stream(cfg, "correspondence", matter.index)
        for doc in matter.documents:
            if doc.expect["handwritten"]:
                assert doc.fill["hand"]["font"] == doc.expect["hand"] and doc.fill["paper"] == doc.expect["paper"]
                hands[(doc.expect["hand"], set_name == splits.HELDOUT)] += 1
    assert hands[(HELDOUT_HAND, True)] and not hands[(HELDOUT_HAND, False)]
    assert {h for h, _ in hands} == set(HANDS)


def test_handwriting_off_writes_none():
    assert not any(d.expect["handwritten"] or d.fill for m in generate_correspondence(_cfg(120, 0.0))
                   for d in m.documents)


@pytest.fixture(scope="module")
def all_handwritten(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("hw")
    write_dataset(_cfg(80, 1.0), out)
    return out


def test_every_handwritten_layout_is_labelled_verbatim(all_handwritten):
    assert audit(all_handwritten) == []
    text = {r["filename"]: r["doc_text"] for r in _read(all_handwritten / "default.jsonl")}
    ext = {r["filename"]: r for r in _read(all_handwritten / "extended.jsonl")}
    variants = Counter()
    for gt in _read(all_handwritten / "ground_truth.jsonl"):
        e = ext[gt["filename"]]
        if e.get("stream") != "correspondence":
            continue
        assert e["expectations"]["handwritten"] == (gt["expected_subclass"] in handwritten.TEMPLATES)
        if not e["expectations"]["handwritten"]:
            continue
        variants[e["expectations"]["variant"]] += 1
        truth = decode_fields(gt["gt_fields"], dict(CORRESPONDENCE.field_types))
        for field in ("sender", "recipient", "communication_date", "subject_matter"):
            assert truth[field] and truth[field] in text[gt["filename"]], (gt["filename"], field)
        assert all(a in text[gt["filename"]] for a in truth["action_items"])
        if gt["expected_subclass"] == "demand":
            assert f"${float(truth['demand_amount']):,.2f}" in text[gt["filename"]]
    assert set(variants) == set(handwritten.VARIANTS.values())


def test_a_handwritten_page_renders_in_its_hand_and_audits_clean(tmp_path):
    write_dataset(_cfg(6, 1.0, renditions=["text", "pdf"]), tmp_path)
    assert audit(tmp_path) == []
    records = [r for r in _read(tmp_path / "renditions.jsonl") if "-correspondence-" in r["filename"]]
    fills = [r["fill_noise"] for r in records if "fill_noise" in r]
    assert fills and all(f["hand"]["whole"] and f["paper"] in ("lined", "notecard", "memo_pad") for f in fills)


@pytest.mark.parametrize("rate", [-0.1, 1.5])
def test_bad_handwritten_rates_are_refused(rate):
    with pytest.raises(ValidationError):
        CorrespondenceMailConfig(handwritten_rate=rate)
