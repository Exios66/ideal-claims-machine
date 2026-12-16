"""Stack 20: the correspondence class labels content_topic and sentiment_label, and dojo scores neither."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from icm import splits
from icm.classes.registry import CORRESPONDENCE, INSURANCE_CLAIM, OTHER, SENTIMENTS, TOPICS
from icm.config import CorrespondenceMailConfig, GenConfig, OtherMailConfig, load_config
from icm.export.mail import decode_fields
from icm.export.mailroom import write_dataset
from icm.mail import topics
from icm.mail.correspondence import generate_correspondence
from icm.mail.topics import SUBJECT_AREAS, TONE_LINES, tones_for

from .conftest import LOBS


def test_correspondence_labels_topic_and_sentiment_but_scores_eleven():
    assert len(CORRESPONDENCE.field_types) == 13
    assert set(CORRESPONDENCE.field_types) - CORRESPONDENCE.scored == {"content_topic", "sentiment_label"}
    assert CORRESPONDENCE.vocabularies["content_topic"] == TOPICS and len(TOPICS) == 11
    assert CORRESPONDENCE.vocabularies["sentiment_label"] == SENTIMENTS == ("neutral", "positive", "negative")


def test_other_classes_score_every_field():
    assert INSURANCE_CLAIM.scored == set(INSURANCE_CLAIM.field_types)
    assert OTHER.scored == set(OTHER.field_types)


# --- every correspondence document is labelled by construction, with printed evidence ------------

ROOT = Path(__file__).resolve().parents[1]
CFG = GenConfig(n_claims=6, seed=83, lob_weights={lob: 1.0 for lob in LOBS},
                splits=splits.SplitConfig(split_id="icm-test"),
                correspondence_mail=CorrespondenceMailConfig(n_matters=120, handwritten_rate=0.3),
                other_mail=OtherMailConfig(n_matters=40, hard_positive_rate=0.6, pair_rate=0.6))
UNCHANGED = json.loads((Path(__file__).parent / "data" / "stack20-unchanged.json").read_text())
ALL_TONE_LINES = {line for lines in TONE_LINES.values() for line in lines}
DISPUTE_WORDS = ("delay", "resolved", "disappointed")


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("topic-sentiment")
    write_dataset(CFG, out)
    return out


@pytest.fixture(scope="module")
def rows(dataset):
    out = dataset
    text = {r["filename"]: r["doc_text"] for r in _read(out / "default.jsonl")}
    ext = {r["filename"]: r for r in _read(out / "extended.jsonl")}
    return [(gt, ext[gt["filename"]], text[gt["filename"]]) for gt in _read(out / "ground_truth.jsonl")
            if gt["expected"] == "correspondence"]


def _values(gt):
    return decode_fields(gt["gt_fields"], dict(CORRESPONDENCE.field_types))


def test_every_correspondence_document_is_labelled_with_printed_evidence(rows):
    assert len(rows) > 150
    for gt, ext, text in rows:
        v = _values(gt)
        assert v["content_topic"] in TOPICS and v["sentiment_label"] in SENTIMENTS
        ev = ext["label_evidence"]
        assert ev["content_topic"]["cue"] in text
        sentence = ev["sentiment_label"]["sentence"]
        assert (sentence is None) == (v["sentiment_label"] == "neutral")
        if sentence:
            assert sentence in text
        presence = json.loads(gt["gt_fields"]["gt_presence"])
        assert presence["content_topic"] == presence["sentiment_label"] == "populated"


def test_tone_lines_follow_the_tone(rows):
    seen = Counter()
    for gt, ext, text in rows:
        if gt["expected_subclass"] == "other":
            continue
        tone = _values(gt)["sentiment_label"]
        printed = {line for line in ALL_TONE_LINES if line in text}
        if tone == "neutral":
            assert not printed
        else:
            assert len(printed) == 1 and printed <= topics.sentences_for(tone), (tone, printed)
            assert ext["label_evidence"]["sentiment_label"]["sentence"] in printed
        seen[tone] += 1
    assert set(seen) == set(SENTIMENTS)


def test_tone_sentences_belong_to_their_documents_context(rows):
    """A tone sentence comes from its context's lines, and dispute wording is only ever printed by
    dispute-context documents (a kickoff memo is never 'delayed', a renewal letter never 'disappointed')."""
    contexts, dispute = Counter(), 0
    for gt, ext, text in rows:
        sentence = ext["label_evidence"]["sentiment_label"]["sentence"]
        scenario = ext["expectations"].get("scenario")
        if gt["expected_subclass"] == "other" or scenario is None:
            continue
        context = topics.context_of(scenario, gt["expected_subclass"])
        if sentence is None:
            continue
        tone = _values(gt)["sentiment_label"]
        assert sentence in TONE_LINES[context, tone], (scenario, gt["expected_subclass"], sentence)
        printed = {line for line in ALL_TONE_LINES if line in text}
        assert printed == {sentence}
        if any(w in sentence.lower() for w in DISPUTE_WORDS):
            assert context == "dispute", (scenario, gt["expected_subclass"], sentence)
            dispute += 1
        contexts[context] += 1
    assert set(contexts) == {"dispute", "project", "announcement", "general"} and dispute > 10


def test_dispute_wording_lives_only_in_dispute_lines():
    for (context, tone), lines in TONE_LINES.items():
        for line in lines:
            assert (context == "dispute") == any(w in line.lower() for w in DISPUTE_WORDS), (context, line)
    assert {tone for context, tone in TONE_LINES if context == "dispute"} == {"negative"}


def test_courtesy_notes_carry_their_tone_in_their_body(rows):
    kinds = Counter()
    for gt, ext, text in rows:
        if gt["expected_subclass"] != "other":
            continue
        assert not any(line in text for line in ALL_TONE_LINES)
        v = _values(gt)
        cue = ext["label_evidence"]["content_topic"]["cue"]
        kinds[v["sentiment_label"], v["content_topic"], cue in ("hospitality", "host us")] += 1
        assert (v["sentiment_label"], v["content_topic"]) in {
            ("positive", "general_business"), ("negative", "hr_personnel"), ("neutral", "scheduling")}
    assert {k[0] for k in kinds} == set(SENTIMENTS)


def test_demands_and_disputes_are_negative(rows):
    checked = 0
    for gt, ext, text in rows:
        if gt["expected_subclass"] in ("demand", "attorney_demand") and "boundary_pair" not in json.dumps(ext["expectations"]):
            assert _values(gt)["sentiment_label"] == "negative"
            checked += 1
        if ext["expectations"].get("scenario") == "vendor_dispute":
            assert _values(gt)["sentiment_label"] == "negative"
    assert checked > 10


def test_boundary_mail_is_fixed(rows):
    seen = Counter()
    for gt, ext, text in rows:
        group = ext["expectations"].get("calibration_group")
        if group not in ("must_not_be_other", "boundary_pair"):
            continue
        v = _values(gt)
        assert (v["content_topic"], v["sentiment_label"]) == ("finance_earnings", "neutral")
        ev = ext["label_evidence"]
        assert ev["sentiment_label"]["sentence"] is None
        assert ev["content_topic"]["cue"] == ("invoice" if group == "must_not_be_other" else "balance of")
        assert not any(line in text for line in ALL_TONE_LINES)
        seen[group] += 1
    assert set(seen) == {"must_not_be_other", "boundary_pair"}


def test_boundary_mail_text_is_the_base_trees(tmp_path):
    """The invoice emails and dunning letters add no text: their doc_text hashes are the base commit's."""
    import hashlib

    import yaml

    raw = yaml.safe_load((ROOT / "configs" / "other-bin.yaml").read_text())
    for key, value in UNCHANGED["overrides"]["all"].items():
        raw[key] = value
    raw["other_mail"]["n_matters"] = UNCHANGED["overrides"]["other-bin"]["other_mail.n_matters"]
    write_dataset(GenConfig(**raw), tmp_path)
    text = {r["filename"]: r["doc_text"] for r in _read(tmp_path / "default.jsonl")}
    corr = {r["filename"] for r in _read(tmp_path / "ground_truth.jsonl") if r["expected"] == "correspondence"}
    got = {r["filename"]: hashlib.sha256(text[r["filename"]].encode()).hexdigest()
           for r in _read(tmp_path / "extended.jsonl")
           if r["filename"] in corr
           and r["expectations"].get("calibration_group") in ("must_not_be_other", "boundary_pair")}
    assert got == UNCHANGED["boundary_text"]


def test_every_topic_and_sentiment_is_reached():
    cfg = load_config(ROOT / "configs" / "correspondence.yaml")
    assert cfg.correspondence_mail.n_matters == 240
    topics, sentiments = set(), set()
    for m in generate_correspondence(cfg):
        for d in m.documents:
            if d.doc_class != "correspondence":
                continue
            topics.add(d.label.fields["content_topic"].value)
            sentiments.add(d.label.fields["sentiment_label"].value)
    assert topics == set(TOPICS) and sentiments == set(SENTIMENTS)


def test_single_memos_and_notices_draw_their_subject_areas():
    cfg = CFG.model_copy(update={"correspondence_mail": CorrespondenceMailConfig(
        n_matters=200, scenario_weights={"single_memo": 1, "single_notice": 1}, handwritten_rate=0.0)})
    areas = {"memo": set(), "notice": set()}
    for m in generate_correspondence(cfg):
        d = m.documents[0]
        areas[d.subclass].add(d.label.fields["content_topic"].value)
    assert areas["memo"] == set(SUBJECT_AREAS["single_memo"])
    assert areas["notice"] == set(SUBJECT_AREAS["single_notice"])


def test_contexts():
    assert topics.context_of("vendor_dispute", "email") == topics.context_of("single_demand", "demand") == "dispute"
    assert topics.context_of("kickoff", "attorney_demand") == "dispute"
    assert topics.context_of("kickoff", "memo") == topics.context_of("launch", "email") == "project"
    assert topics.context_of("single_press", "press_release") == topics.context_of("launch", "press_release") == "announcement"
    assert topics.context_of("single_letter", "letter") == topics.context_of("policy_change", "notice") == "general"


def test_the_pairs_the_audit_accepts():
    assert topics.cue_supports("general_business", "Project Northstar")
    assert topics.cue_supports("energy_market", "electricity rate") and topics.cue_supports("hr_personnel", "loss")
    assert topics.cue_supports("marketing_clients", "available to customers")
    assert topics.cue_supports("finance_earnings", "invoice") and topics.cue_supports("hr_personnel", "remote work policy")
    assert not topics.cue_supports("scheduling", "file suit") and not topics.cue_supports("legal_contracts", "Project Northstar")
    assert not topics.cue_supports("scheduling", "Project ")
    assert topics.sentences_for("neutral") == frozenset()
    assert topics.COURTESY["thanks"]["typed"] in topics.sentences_for("positive")
    assert topics.COURTESY["condolence"]["hand"] in topics.sentences_for("negative")
    assert not topics.sentences_for("positive") & topics.sentences_for("negative")


def test_single_press_releases_draw_what_they_announce():
    cfg = CFG.model_copy(update={"correspondence_mail": CorrespondenceMailConfig(
        n_matters=60, scenario_weights={"single_press": 1, "launch": 1}, handwritten_rate=0.0)})
    seen = Counter()
    for m in generate_correspondence(cfg):
        d = m.documents[-1]
        assert d.subclass == "press_release"
        topic = d.label.fields["content_topic"].value
        cue = d.evidence["content_topic"]["cue"]
        assert cue in d.label.doc_text and topics.cue_supports(topic, cue)
        seen[m.documents[0].subclass == "email", topic] += 1  # launch threads open with an email
    assert seen.keys() == {(True, "marketing_clients"), (False, "marketing_clients"), (False, "announcements")}


def test_allowed_tones():
    assert tones_for("vendor_dispute", "letter") == ("negative",)
    assert tones_for("single_demand", "demand") == tones_for("kickoff", "attorney_demand") == ("negative",)
    assert tones_for("launch", "press_release") == tones_for("launch", "email") == ("positive", "neutral")
    assert tones_for("kickoff", "memo") == tones_for("kickoff", "meeting_request") == ("positive", "neutral")
    assert tones_for("kickoff", "email") == ("positive",)
    assert tones_for("single_meeting", "meeting_request") == ("positive", "neutral")
    assert tones_for("single_press", "press_release") == ("positive", "neutral")
    # A handwritten visit letter opens by thanking: positive only. A handwritten dispute letter is negative.
    assert tones_for("single_letter", "letter", hand=True) == ("positive",)
    assert tones_for("single_letter", "letter") == ("neutral", "positive", "negative")
    assert tones_for("vendor_dispute", "letter", hand=True) == ("negative",)
    assert tones_for("policy_change", "memo") == ("neutral", "positive", "negative")
    assert tones_for("courtesy", "other") is None


def test_a_whole_dataset_swap_is_caught(dataset, tmp_path):
    """Swapping every positive and negative label, and relabelling legal_contracts as scheduling."""
    import shutil

    from icm.audit.contract import audit

    copy = tmp_path / "swapped"
    shutil.copytree(dataset, copy)
    truth = _read(copy / "ground_truth.jsonl")
    flip = {"positive": "negative", "negative": "positive"}
    for r in truth:
        if r["expected"] == "correspondence":
            g = r["gt_fields"]
            g["sentiment_label"] = flip.get(g["sentiment_label"], g["sentiment_label"])
            if g["content_topic"] == "legal_contracts":
                g["content_topic"] = "scheduling"
    (copy / "ground_truth.jsonl").write_text("".join(json.dumps(r) + "\n" for r in truth))
    findings = audit(copy)
    assert any("is not one of the" in f for f in findings) and any("cannot state" in f for f in findings)


def test_forwarded_email_cue_is_in_its_own_part(rows):
    forwarded = [(ext, text) for gt, ext, text in rows if ext["expectations"].get("variant") == "forwarded_email"]
    assert forwarded
    for ext, text in forwarded:
        at = text.index("Forwarded message")
        assert text.index(ext["label_evidence"]["content_topic"]["cue"]) < at
        sentence = ext["label_evidence"]["sentiment_label"]["sentence"]
        assert sentence is None or text.index(sentence) < at
    assert any(ext["label_evidence"]["sentiment_label"]["sentence"] for ext, _ in forwarded)


def _digest(out: Path) -> dict:
    """Per-file sha256 of every row that is not a correspondence document's, in file order (the
    recorder on the base commit used this function; manifests carry the corpus revision, a hash of
    every text, so they are left out)."""
    import hashlib

    corr = {row["filename"] for row in _read(out / "ground_truth.jsonl") if row["expected"] == "correspondence"}
    result = {}
    for path in sorted(out.rglob("*")):
        if not path.is_file() or path.suffix not in {".jsonl", ".json"}:
            continue
        rel = path.relative_to(out).as_posix()
        h, n = hashlib.sha256(), 0
        if path.name == "manifest.json":
            continue
        if path.suffix == ".json":
            h.update(path.read_bytes())
            n = 1
        else:
            for line in path.read_text().splitlines():
                if json.loads(line).get("filename") in corr:
                    continue
                h.update(line.encode() + b"\n")
                n += 1
        result[rel] = {"rows": n, "sha256": h.hexdigest()}
    return result


@pytest.mark.parametrize("name", ["samples", "other-bin", "foreign-panning"])
def test_other_streams_are_untouched(tmp_path, name):
    import yaml

    raw = yaml.safe_load((ROOT / "configs" / f"{name}.yaml").read_text())
    for key, value in UNCHANGED["overrides"]["all"].items():
        raw[key] = value
    for dotted, value in UNCHANGED["overrides"].get(name, {}).items():
        section, key = dotted.split(".")
        raw[section][key] = value
    write_dataset(GenConfig(**raw), tmp_path)
    assert _digest(tmp_path) == UNCHANGED["configs"][name]


# --- damage never relabels either field ------------------------------------------------------------


def test_relabel_exempts_document_level_labels():
    """Spans over text the grade lost would make any other field unreadable; these two stay as they were."""
    from icm.noise.text import Degraded, relabel
    from icm.schema.labels import DocumentLabel, FieldLabel

    clean = "RE: natural gas supply contract. We appreciate your help with this."
    spans = {"content_topic": "natural gas supply contract", "sentiment_label": "We appreciate your help with this."}

    def label(value: str, printed: str) -> FieldLabel:
        at = clean.index(printed)
        return FieldLabel(value=value, spans=[(at, at + len(printed))], as_printed=[printed])

    doc = DocumentLabel(claim_id="m", doc_kind="correspondence", group_role="letter", doc_text=clean, fields={
        "content_topic": label("energy_market", spans["content_topic"]),
        "sentiment_label": label("positive", spans["sentiment_label"]),
        "subject": label("natural gas supply contract", spans["content_topic"]),
    })
    garbled = Degraded(text="##", new_pos=[-1] * len(clean), params={})
    out, _ = relabel(doc, garbled, core_fields=())
    assert out.fields["subject"].presence != "populated"  # the damage is real: a plain field is lost
    assert out.fields["content_topic"].presence == "populated" and out.fields["content_topic"].value == "energy_market"
    assert out.fields["sentiment_label"].presence == "populated" and out.fields["sentiment_label"].value == "positive"


@pytest.mark.parametrize("grade", [{"text_grade": "T4"}, {"image_grade": "Q5", "renditions": ["text", "pdf", "png"]}])
def test_damage_never_relabels_topic_or_sentiment(tmp_path, grade):
    cfg = CFG.model_copy(update={"n_claims": 2, "other_mail": None,
                                 "correspondence_mail": CorrespondenceMailConfig(n_matters=40, handwritten_rate=0.3)})
    clean, damaged = tmp_path / "t0", tmp_path / "damaged"
    write_dataset(cfg, clean)
    write_dataset(cfg.model_copy(update=grade), damaged)

    def truth(out: Path) -> dict:
        return {r["filename"]: r for r in _read(out / "ground_truth.jsonl") if r["expected"] == "correspondence"}

    base, graded = truth(clean), truth(damaged)
    assert base.keys() == graded.keys() and len(base) > 40
    text = {r["filename"]: r["doc_text"] for r in _read(damaged / "default.jsonl")}
    clean_text = {r["filename"]: r["doc_text"] for r in _read(clean / "default.jsonl")}
    assert any(text[n] != clean_text[n] for n in base)  # the grade did damage text
    for name, row in graded.items():
        presence = json.loads(row["gt_fields"]["gt_presence"])
        assert presence["content_topic"] == presence["sentiment_label"] == "populated", name
        for field in ("content_topic", "sentiment_label"):
            assert row["gt_fields"][field] == base[name]["gt_fields"][field], (name, field)


# --- the audit checks the evidence ---------------------------------------------------------------


def _break(dataset: Path, tmp_path: Path, change) -> list[str]:
    """Audit a copy of the dataset after ``change(gt, ext)`` was applied to a non-neutral thread
    document's rows (a neutral one has no sentence to lose)."""
    import shutil

    from icm.audit.contract import audit

    copy = tmp_path / "copy"
    shutil.copytree(dataset, copy)
    truth, extended = _read(copy / "ground_truth.jsonl"), _read(copy / "extended.jsonl")
    ext_of = {r["filename"]: r for r in extended}
    target = next(r for r in truth if r["expected"] == "correspondence" and r["gt_fields"]["sentiment_label"] != "neutral")
    change(target["gt_fields"], ext_of[target["filename"]])
    (copy / "ground_truth.jsonl").write_text("".join(json.dumps(r) + "\n" for r in truth))
    (copy / "extended.jsonl").write_text("".join(json.dumps(r) + "\n" for r in extended))
    return audit(copy)


def test_the_dataset_audits_clean(dataset):
    from icm.audit.contract import audit

    assert audit(dataset) == []


@pytest.mark.parametrize("change, finding", [
    (lambda gt, ext: gt.update(content_topic="weather"), "content_topic"),
    (lambda gt, ext: ext["label_evidence"]["content_topic"].update(cue="no such phrase"), "cue is not in the text"),
    (lambda gt, ext: gt.update(sentiment_label="neutral"), "sentiment_label 'neutral' disagrees with its evidence"),
    (lambda gt, ext: ext["label_evidence"]["sentiment_label"].update(sentence="No such sentence."),
     "sentence is not in the text"),
    (lambda gt, ext: ext.pop("label_evidence"), "has no label_evidence"),
    # A label swapped to another valid value, its evidence left as it was printed.
    (lambda gt, ext: gt.update(sentiment_label="positive" if gt["sentiment_label"] == "negative" else "negative"),
     "is not one of the"),
    (lambda gt, ext: gt.update(content_topic="scheduling" if gt["content_topic"] != "scheduling" else "regulatory"),
     "cannot state"),
])
def test_audit_catches_broken_topic_or_sentiment(dataset, tmp_path, change, finding):
    findings = _break(dataset, tmp_path, change)
    assert any(finding in f for f in findings), findings
