"""The contract, checked against mailroom-dojo, the source of truth for schemas and scoring.

Needs a checkout of ``Exios66/mailroom-dojo`` at the commit ``contract.MAILROOM_DOJO_COMMIT`` names,
with its ``packages/common`` and ``packages/dojo`` installed (and ``packages/record`` and
``packages/labels`` plus ``pyarrow`` for the Hub import test). Point ``ICM_MAILROOM_DOJO_SRC`` at
the checkout's root. Each test is skipped when what it needs is not available.

What is checked:

- the pinned contract equals dojo's scoring profile: field types, label vocabularies, subclass
  tokens, the CMS source tables, and the ``insurance_claim/core@v4`` field list;
- the ground truth fed back as the prediction scores 1.0 on every field under dojo's own
  scorer and profile, with every value found in the text by its audit;
- the same, scored through the core v4 extraction schema dojo selects for each subclass;
- ``icm export-hub`` output is imported by dojo's Hub importer with no row refused, every label
  kept as written and every text verified.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from icm.config import GenConfig
from icm.export.mailroom import write_dataset
from icm.generate import generate
from icm.schema import contract
from icm.world import reference as ref

DEFAULT = "/home/user/exios66/mailroom-dojo"
ROOT = Path(os.environ.get("ICM_MAILROOM_DOJO_SRC", DEFAULT))
CLIENT = ROOT / "config" / "clients" / "mailroom-dataset"
SCHEMAS = CLIENT / "extraction-schema"

pytestmark = pytest.mark.skipif(not (CLIENT / "scoring.yaml").is_file(),
                                reason="mailroom-dojo checkout not available (set ICM_MAILROOM_DOJO_SRC)")


@pytest.fixture(scope="module")
def profile():
    dojo_profile = pytest.importorskip("mailroom_dojo.profile", reason="mailroom-dojo packages not installed")
    return dojo_profile.load_scoring_profile(CLIENT / "scoring.yaml")


@pytest.fixture(scope="module")
def claim_class(profile):
    return profile.require_class(contract.DOC_TYPE)


def _yaml(path: Path):
    import yaml

    return yaml.safe_load(path.read_text(encoding="utf-8"))


# --- the contract equals dojo's profile ------------------------------------------------------


def test_field_types_match_the_profile(profile):
    assert profile.field_types(contract.DOC_TYPE) == contract.FIELD_TYPES


@pytest.mark.parametrize("field, ours", [
    ("claim_type", contract.CLAIM_TYPES),
    ("coverage_determination", contract.DETERMINATIONS),
    ("intent", contract.INTENTS),
])
def test_label_vocabularies_match_the_profile(profile, field, ours):
    assert profile.label_vocabulary(contract.DOC_TYPE, field).tokens == ours


def test_subclass_tokens_match_the_profile(claim_class):
    assert claim_class.subclasses.tokens == contract.KNOWN_SUBCLASSES
    assert not set(contract.NEW_SUBCLASSES) & set(contract.KNOWN_SUBCLASSES), "registered upstream: move it"


def test_cms_source_tables_are_the_variant_markers(claim_class):
    (variant,) = [v for v in claim_class.variants if v.name == "cms_desynpuf"]
    assert tuple(variant.marker.values) == contract.CMS_SOURCE_TABLES
    assert {contract.subclass_for(k) for k in ref.LINES if ref.LINES[k].cms_table} == set(contract.CMS_SOURCE_TABLES)


def test_core_fields_are_core_v4():
    core = _yaml(SCHEMAS / contract.DOC_TYPE / "core.v4.yaml")
    assert core["id"] == "insurance_claim/core@v4" and core["selection_status"] == "selected"
    assert tuple(f["name"] for f in core["fields"]) == contract.CORE_FIELDS
    assert all(f["status"] == "confirmed" for f in core["fields"])
    assert {f["name"]: f["type"] for f in core["fields"]} == {f: contract.FIELD_TYPES[f] for f in contract.CORE_FIELDS}


# --- perfect answers under dojo's scorer -----------------------------------------------------


#: Every line the generator builds, so the checks cover every claim form, attachment and subclass.
ALL_LINES = {line: 1.0 for line in contract.SUBCLASS_BY_LINE}


def _documents(n_claims: int = 150, seed: int = 5):
    for gen in generate(GenConfig(n_claims=n_claims, seed=seed, lob_weights=ALL_LINES)):
        subclass = contract.subclass_for(gen.claim.lob)
        for doc in gen.documents:
            yield gen, subclass, doc, {name: label.value for name, label in doc.fields.items()}


def test_ground_truth_scores_perfectly_under_dojo(profile):
    from mailroom_dojo.field_scoring import score_extraction

    scored, subclasses = set(), set()
    for gen, subclass, doc, truth in _documents():
        result = score_extraction(profile, contract.DOC_TYPE, truth, truth, doc_text=doc.doc_text, subclass=subclass)
        where = (doc.doc_kind, gen.claim.claim_id, subclass)
        assert result.overall_score == 1.0, (where, result.field_scores)
        assert result.audit_support["verified_precision"] == 1.0, (where, result.audit_support)
        assert not result.needs_judge_review, where
        scored |= set(result.field_scores)
        subclasses.add(subclass)
    assert set(contract.CORE_FIELDS) | {"coverage_determination", "denial_reasons", "adjuster"} <= scored
    assert {contract.subclass_for(k) for k in ALL_LINES} <= subclasses


@pytest.mark.parametrize("table", contract.CMS_SOURCE_TABLES)
def test_cms_rows_score_perfectly_under_the_variant(profile, table):
    """dojo's Hub importer marks a CMS row with ``cms_source_table`` in its expected values, which is
    what switches the ``cms_desynpuf`` variant on; the test does the same, and proves it is in effect:
    one wrong digit in a provider NPI lowers ``supporting_documents`` below 1.0."""
    import re

    from mailroom_dojo.field_scoring import score_extraction

    lob = next(k for k, v in contract.SUBCLASS_BY_LINE.items() if v == table)
    npi_seen = 0
    for gen in generate(GenConfig(n_claims=20, seed=9, lob_weights={lob: 1})):
        [doc] = gen.documents
        truth = {n: f.value for n, f in doc.fields.items()}
        expected = {**truth, "cms_source_table": table}
        result = score_extraction(profile, contract.DOC_TYPE, truth, expected, doc_text=doc.doc_text, subclass=table)
        assert result.overall_score == 1.0 and result.audit_support["verified_precision"] == 1.0, (
            table, result.field_scores)
        assert "supporting_documents" in result.field_scores
        items = list(truth["supporting_documents"])
        at = next((i for i, item in enumerate(items) if re.fullmatch(r"provider NPI \d{10}", item)), None)
        if at is None:
            continue
        npi_seen += 1
        digit = items[at][-1]
        wrong = dict(truth, supporting_documents=items[:at] + [items[at][:-1] + str((int(digit) + 1) % 10)]
                     + items[at + 1:])
        near = score_extraction(profile, contract.DOC_TYPE, wrong, expected, doc_text=doc.doc_text, subclass=table)
        assert near.field_scores["supporting_documents"] < 1.0, (table, items[at], near.field_scores)
    assert npi_seen or table == "pde"


def test_ground_truth_scores_perfectly_on_the_core_v4_schema(profile):
    from mailroom_dojo.field_scoring import score_extraction

    schemas = pytest.importorskip("mailroom_labels.extraction_schema", reason="mailroom-labels not installed")
    lineages = schemas.load_lineages(SCHEMAS)
    for gen, subclass, doc, truth in _documents(n_claims=60):
        # dojo selects a subclass's own lineage when it has one, else the class core
        schema = lineages.effective_schema(contract.DOC_TYPE, subclass)
        result = score_extraction(profile, contract.DOC_TYPE, truth, truth, doc_text=doc.doc_text,
                                  schema=schema, subclass=subclass)
        # dojo scores the core fields the document values; a claim-level document values all seven
        stated = {f for f in contract.CORE_FIELDS if truth[f] not in (None, [])}
        assert set(result.field_scores) == stated, (subclass, doc.doc_kind, result.field_scores)
        if doc.group_role in contract.CLAIM_LEVEL_ROLES:
            assert stated == set(contract.CORE_FIELDS), (doc.doc_kind, gen.claim.claim_id)
        # an attachment that states no core field (a receipt paid by a third party) has nothing to score
        assert result.overall_score == (1.0 if stated else None), (doc.doc_kind, gen.claim.claim_id, result.field_scores)


def test_claim_packages_score_perfectly_under_dojo(profile, tmp_path):
    """A whole claim package, read at once, is scored like a document: its ground truth fed back
    scores 1.0, and on the core v4 schema every core field is valued and scored."""
    from icm.export.mailroom import decode_gt_fields
    from mailroom_dojo.field_scoring import score_extraction

    schemas = pytest.importorskip("mailroom_labels.extraction_schema", reason="mailroom-labels not installed")
    lineages = schemas.load_lineages(SCHEMAS)
    write_dataset(GenConfig(n_claims=60, seed=17, lob_weights=ALL_LINES), tmp_path)
    text = {r["filename"]: r["doc_text"] for r in map(json.loads, (tmp_path / "bundles_default.jsonl").read_text().splitlines())}
    rows = list(map(json.loads, (tmp_path / "bundles_ground_truth.jsonl").read_text().splitlines()))
    assert {r["group_role"] for r in rows} == {"claim_submission", "claim_file"}
    for row in rows:
        truth, subclass = decode_gt_fields(row["gt_fields"]), row["expected_subclass"]
        where = (row["filename"], subclass)
        result = score_extraction(profile, contract.DOC_TYPE, truth, truth, doc_text=text[row["filename"]], subclass=subclass)
        assert result.overall_score == 1.0, (where, result.field_scores)
        assert result.audit_support["verified_precision"] == 1.0, where
        core = score_extraction(profile, contract.DOC_TYPE, truth, truth, doc_text=text[row["filename"]],
                                schema=lineages.effective_schema(contract.DOC_TYPE, subclass), subclass=subclass)
        assert set(core.field_scores) == set(contract.CORE_FIELDS) and core.overall_score == 1.0, where


# --- dojo's Hub importer reads our export ----------------------------------------------------


@pytest.mark.parametrize("file_defect_rate", [0.0, 0.6], ids=["clean_files", "file_defects"])
@pytest.mark.parametrize("bundles", [False, True], ids=["documents", "claim_packages"])
def test_hub_export_imports_cleanly_into_dojo(tmp_path, bundles, file_defect_rate):
    pytest.importorskip("pyarrow", reason="pyarrow not installed (the [hub] extra)")
    hub = pytest.importorskip("mailroom_labels.importers.hub", reason="mailroom-labels not installed")
    from icm.export.hub import export_hub
    from mailroom_labels.profile import load_profile
    from mailroom_labels.snapshot import load_snapshot

    data, layout = tmp_path / "data", tmp_path / "hub-layout"
    write_dataset(GenConfig(n_claims=60, seed=11, lob_weights=ALL_LINES, file_defect_rate=file_defect_rate), data)
    export_hub(data, layout, bundles=bundles)

    listed = hub.parse_dataset_manifest((layout / "manifest.txt").read_text(encoding="utf-8"))
    assert set(listed) == set(hub.DEFAULT_SHARDS)
    pins = {"0" * 40: {p.relative_to(layout).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in layout.rglob("*") if p.is_file()}}
    profile_path = CLIENT / "profile.yaml"
    manifest = hub.build_hub(
        tmp_path / "snapshot", dataset_dir=layout, default_dir=layout, profile=load_profile(profile_path),
        profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        repository=contract.SOURCE_CORPUS, revision="0" * 40, pins=pins,
    )
    source = manifest.source
    assert source["unparseable_gt_fields"] == []
    assert source["text_check"]["verified"] == source["rows"] and not source["text_unverified_documents"]
    if file_defect_rate and bundles:
        # Two documents of a package that contradict each other leave its value ambiguous: unscored.
        # The defective set holds such packages, so the mapping must have happened.
        assert set(source["presence_mapped"]) == {"pending_annotation->unlabeled"}
    else:
        assert source["presence_mapped"] == {}, "a pending_annotation label reached dojo"

    truth_file = "bundles_ground_truth.jsonl" if bundles else "ground_truth.jsonl"
    truth = {r["document_id"]: r for r in map(json.loads, (data / truth_file).read_text().splitlines())}
    imported = {r.data["document_id"]: r.data for r in load_snapshot(tmp_path / "snapshot").rows()}
    assert imported.keys() == truth.keys()
    for doc_id, row in imported.items():
        want = truth[doc_id]
        assert (row["doc_class"], row["subclass"], row["split"]) == (
            contract.DOC_TYPE, want["expected_subclass"], want["split"])
        presence = json.loads(want["gt_fields"]["gt_presence"])
        for field in contract.FIELD_TYPES:
            if presence[field] == "pending_annotation":
                assert file_defect_rate and row["fields"][field]["presence"] == "unlabeled", (doc_id, field)
                assert want["review_expected"] == "true", (doc_id, field)
                continue
            assert row["fields"][field]["presence"] == presence[field], (doc_id, field)
            assert row["fields"][field]["presence"] != "unlabeled", (doc_id, field)
        if want["expected_subclass"] in contract.CMS_SOURCE_TABLES:
            assert row["subclass"] == want["expected_subclass"], doc_id
            assert row["fields"]["adjuster"]["presence"] == "schema_documented_absence", doc_id


# --- text noise (spec section 9): graded sets score and import the same way -----------------


@pytest.fixture(scope="module")
def heavy(tmp_path_factory):
    out = tmp_path_factory.mktemp("t4")
    write_dataset(GenConfig(n_claims=60, seed=19, lob_weights=ALL_LINES, text_grade="T4"), out)
    return out


@pytest.mark.parametrize("prefix", ["", "bundles_"], ids=["documents", "claim_packages"])
def test_degraded_text_still_scores_the_true_value_perfectly(profile, heavy, prefix):
    """At T4 the truth fed back scores 1.0 and dojo's audit still finds every scored value in
    the damaged text: degraded values are scored as their true value, unreadable ones not at all."""
    from icm.export.mailroom import decode_gt_fields
    from mailroom_dojo.field_scoring import score_extraction

    text = {r["filename"]: r["doc_text"] for r in map(json.loads, (heavy / f"{prefix}default.jsonl").read_text().splitlines())}
    unscored = 0
    for row in map(json.loads, (heavy / f"{prefix}ground_truth.jsonl").read_text().splitlines()):
        truth, presence = decode_gt_fields(row["gt_fields"]), json.loads(row["gt_fields"]["gt_presence"])
        result = score_extraction(profile, contract.DOC_TYPE, truth, truth, doc_text=text[row["filename"]],
                                  subclass=row["expected_subclass"])
        assert result.overall_score == 1.0, (row["filename"], result.field_scores)
        assert result.audit_support["verified_precision"] == 1.0, row["filename"]
        lost = {f for f, code in presence.items() if code == "pending_annotation"}
        assert not lost & set(result.field_scores), (row["filename"], lost)
        unscored += len(lost)
    assert unscored, "T4 should leave some field unscored"


def test_unreadable_fields_import_as_unlabelled(tmp_path, heavy):
    pytest.importorskip("pyarrow", reason="pyarrow not installed (the [hub] extra)")
    hub = pytest.importorskip("mailroom_labels.importers.hub", reason="mailroom-labels not installed")
    from icm.export.hub import export_hub
    from mailroom_labels.profile import load_profile
    from mailroom_labels.snapshot import load_snapshot

    layout = tmp_path / "hub-layout"
    export_hub(heavy, layout)
    pins = {"0" * 40: {p.relative_to(layout).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in layout.rglob("*") if p.is_file()}}
    profile_path = CLIENT / "profile.yaml"
    manifest = hub.build_hub(
        tmp_path / "snapshot", dataset_dir=layout, default_dir=layout, profile=load_profile(profile_path),
        profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        repository=contract.SOURCE_CORPUS, revision="0" * 40, pins=pins,
    )
    source = manifest.source
    assert source["unparseable_gt_fields"] == [] and source["text_check"]["verified"] == source["rows"]
    assert set(source["presence_mapped"]) == {"pending_annotation->unlabeled"}
    truth = {r["document_id"]: r for r in map(json.loads, (heavy / "ground_truth.jsonl").read_text().splitlines())}
    for row in (r.data for r in load_snapshot(tmp_path / "snapshot").rows()):
        presence = json.loads(truth[row["document_id"]]["gt_fields"]["gt_presence"])
        for field in contract.FIELD_TYPES:
            want = "unlabeled" if presence[field] == "pending_annotation" else presence[field]
            assert row["fields"][field]["presence"] == want, (row["document_id"], field)


def test_file_defects_score_perfectly_under_dojo(profile, tmp_path):
    """Conflicting, stray and duplicate attachments: each labelled as its page states it, so the
    ground truth fed back still scores 1.0, packages included."""
    from icm.export.mailroom import decode_gt_fields
    from mailroom_dojo.field_scoring import score_extraction

    write_dataset(GenConfig(n_claims=60, seed=23, lob_weights=ALL_LINES, file_defect_rate=0.8), tmp_path)
    for prefix in ("", "bundles_"):
        text = {r["filename"]: r["doc_text"]
                for r in map(json.loads, (tmp_path / f"{prefix}default.jsonl").read_text().splitlines())}
        for row in map(json.loads, (tmp_path / f"{prefix}ground_truth.jsonl").read_text().splitlines()):
            truth, subclass = decode_gt_fields(row["gt_fields"]), row["expected_subclass"]
            result = score_extraction(profile, contract.DOC_TYPE, truth, truth, doc_text=text[row["filename"]],
                                      subclass=subclass)
            assert result.overall_score == 1.0, (row["filename"], result.field_scores)
            assert result.audit_support["verified_precision"] == 1.0, row["filename"]


# --- experiment sets: dojo's split importer accepts ours against our own Hub index ------------


@pytest.mark.parametrize("bundles", [False, True], ids=["documents", "claim_packages"])
def test_experiment_sets_import_into_dojo(tmp_path, bundles):
    pytest.importorskip("pyarrow", reason="pyarrow not installed (the [hub] extra)")
    hub = pytest.importorskip("mailroom_labels.importers.hub", reason="mailroom-labels not installed")
    dojo_splits = pytest.importorskip("mailroom_labels.splits", reason="mailroom-labels not installed")
    from icm import splits
    from icm.export.hub import export_hub
    from mailroom_labels.models import CorpusEntry
    from mailroom_labels.profile import load_profile
    from mailroom_labels.snapshot import load_snapshot

    data, layout = tmp_path / "data", tmp_path / "hub-layout"
    cfg = GenConfig(n_claims=40, seed=13, lob_weights=ALL_LINES, splits=splits.SplitConfig(split_id="icm-v1"))
    write_dataset(cfg, data)
    summary = export_hub(data, layout, bundles=bundles)
    pins = {"0" * 40: {p.relative_to(layout).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in layout.rglob("*") if p.is_file()}}
    profile_path = CLIENT / "profile.yaml"
    built = hub.build_hub(
        tmp_path / "snapshot", dataset_dir=layout, default_dir=layout, profile=load_profile(profile_path),
        profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        repository=contract.SOURCE_CORPUS, revision="0" * 40, pins=pins,
    )
    index = {r.data["document_id"]: CorpusEntry(document_id=r.data["document_id"], doc_class=r.data["doc_class"],
                                                subclass=r.data["subclass"], split=r.data["split"])
             for r in load_snapshot(tmp_path / "snapshot").rows()}

    source = layout / summary["split"]["path"]
    rows, problems = dojo_splits.parse_assignments((source / "assignments.jsonl").read_bytes(),
                                                   frozenset(cfg.splits.sets))
    assert problems == [] and set(rows) == set(index)
    manifest = dojo_splits.build_splits(
        tmp_path / "imported" / "icm-v1", source_file=source / "assignments.jsonl",
        source_manifest=source / "manifest.json", source_path="splits/icm-v1", repository=contract.SOURCE_CORPUS,
        commit="0" * 40, index=index,
        index_ref={"snapshot_id": "icm-test", "manifest_hash": "0" * 64, "revision": "0" * 40},
    )
    check = manifest["index_check"]
    assert check["result"] == "pass" and check["subclass_disagreements"] == 0
    assert check["assigned_in_index"] == len(index) == built.source["rows"]
    assert manifest["row_schema"] == splits.ROW_SCHEMA
    loaded = dojo_splits.load_splits(tmp_path / "imported" / "icm-v1", index)
    for doc_id, entry in index.items():
        assert entry.split == splits.hf_split(loaded.set_of(doc_id)), doc_id


# --- the correspondence spec equals dojo's profile --------------------------------------------


def test_correspondence_spec_matches_the_profile(profile):
    from icm.classes.registry import CORRESPONDENCE

    scored = {n: t for n, t in CORRESPONDENCE.field_types.items() if n in CORRESPONDENCE.scored}
    assert profile.field_types("correspondence") == scored
    assert profile.require_class("correspondence").subclasses.tokens == CORRESPONDENCE.known_subclasses
    for field, ours in CORRESPONDENCE.vocabularies.items():
        if field not in CORRESPONDENCE.scored:
            continue
        assert profile.label_vocabulary("correspondence", field).tokens == ours, field
    core = _yaml(SCHEMAS / "correspondence" / "core.v3.yaml")
    assert tuple(f["name"] for f in core["fields"]) == CORRESPONDENCE.core_fields


def test_correspondence_fields_match_the_client_profile():
    from icm.classes.registry import CORRESPONDENCE

    fields = _yaml(CLIENT / "profile.yaml")["classes"]["correspondence"]["fields"]
    assert {n: f["type"] for n, f in fields.items()} == dict(CORRESPONDENCE.field_types)
    assert len(fields) == 13


def test_topics_and_sentiments_are_the_datasets():
    from icm.classes.registry import CORRESPONDENCE, SENTIMENTS, TOPICS

    snapshot = ROOT / "labels" / "hub-ccd040f6" / "documents.jsonl"
    if not snapshot.is_file():
        pytest.skip("label snapshot not available")
    rows = [json.loads(line) for line in snapshot.read_text(encoding="utf-8").splitlines() if line.strip()]
    fields = [r["fields"] for r in rows if r["doc_class"] == CORRESPONDENCE.key]
    assert {f["content_topic"]["value"] for f in fields} == set(TOPICS)
    assert {f["sentiment_label"]["value"] for f in fields} == set(SENTIMENTS)


def test_the_specialists_are_dojos():
    from icm.classes import REGISTRY

    profile = _yaml(CLIENT / "profile.yaml")
    text = json.dumps(profile)
    for spec in REGISTRY.values():
        if spec.registered_in_dojo:
            assert spec.specialist in text, spec.key
        else:
            assert spec.specialist not in text, f"{spec.key} is registered upstream now: copy dojo's spec"


# --- the Digital Forensics Expert: perfect answers on the proposed attachment/core.v1 ---------


def test_dfe_expectations_score_perfectly_under_dojo(tmp_path):
    """dojo has not registered the DFE: its scorer reads the profile with the proposed
    ``attachment`` class added (the handoff's request), and every expected answer scores 1.0
    with every key fact found verbatim by dojo's audit."""
    dojo_profile = pytest.importorskip("mailroom_dojo.profile", reason="mailroom-dojo packages not installed")
    from icm.classes import attachment as spec
    from icm.export.dfe import scored_fields
    from mailroom_dojo.field_scoring import score_extraction

    scoring = _yaml(CLIENT / "scoring.yaml")
    assert "attachment" not in {c["key"] for c in scoring["classes"]}, "registered upstream: copy dojo's class"
    kinds = list(spec.ATTACHMENT_KINDS)
    scoring["classes"].append({
        "key": "attachment", "status": "live", "subclasses": {"tokens": kinds, "fold": "allowed_set"},
        "fields": {"attachment_kind": {"type": "label", "vocabulary": {"tokens": kinds, "fold": "allowed_set"}},
                   "key_facts": spec.FIELD_TYPES["key_facts"], "flags": spec.FIELD_TYPES["flags"],
                   "disposition": {"type": "label", "vocabulary": {"tokens": list(spec.DISPOSITIONS), "fold": "exact"}}},
    })
    import yaml

    (tmp_path / "scoring.yaml").write_text(yaml.safe_dump(scoring), encoding="utf-8")
    profile = dojo_profile.load_scoring_profile(tmp_path / "scoring.yaml")
    assert profile.field_types("attachment") == dict(spec.FIELD_TYPES)

    data = tmp_path / "data"
    write_dataset(GenConfig(n_claims=150, seed=23, lob_weights=ALL_LINES, file_defect_rate=0.6), data)
    text = {r["filename"]: r["doc_text"] for r in map(json.loads, (data / "default.jsonl").read_text().splitlines())}
    kinds_seen, dispositions = set(), set()
    for row in map(json.loads, (data / "dfe.jsonl").read_text().splitlines()):
        truth = scored_fields(row)
        result = score_extraction(profile, "attachment", truth, truth, doc_text=text[row["filename"]],
                                  subclass=row["attachment_kind"])
        assert result.overall_score == 1.0, (row["filename"], result.field_scores)
        assert result.audit_support["verified_precision"] == 1.0, row["filename"]
        kinds_seen.add(row["attachment_kind"])
        dispositions.add(row["disposition"])
    assert kinds_seen == set(kinds) and set(spec.DISPOSITIONS) <= dispositions


# --- the other bin: dojo imports it, and scores its perfect answers 1.0 ------------------------


def _with_proposed_classes(tmp_path):
    """dojo's scoring profile with the proposed ``other/core.v1`` added (the handoff's request)."""
    import yaml
    from icm.classes.registry import OTHER

    scoring = _yaml(CLIENT / "scoring.yaml")
    assert "other" not in {c["key"] for c in scoring["classes"]}, "registered upstream: copy dojo's class"
    fields: dict = {}
    for name, kind in OTHER.field_types.items():
        vocab = OTHER.vocabularies.get(name)
        fields[name] = {"type": kind, "vocabulary": {"tokens": list(vocab), "fold": "exact"}} if vocab else kind
    scoring["classes"].append({"key": "other", "status": "live",
                               "subclasses": {"tokens": list(OTHER.subclasses), "fold": "allowed_set"},
                               "fields": fields})
    (tmp_path / "scoring.yaml").write_text(yaml.safe_dump(scoring), encoding="utf-8")
    dojo_profile = pytest.importorskip("mailroom_dojo.profile", reason="mailroom-dojo packages not installed")
    return dojo_profile.load_scoring_profile(tmp_path / "scoring.yaml")


def test_other_bin_scores_perfectly_under_dojo(tmp_path):
    pytest.importorskip("mailroom_dojo.profile", reason="mailroom-dojo packages not installed")
    from icm.classes import spec_for
    from icm.config import OtherMailConfig
    from icm.export.mail import decode_fields
    from mailroom_dojo.field_scoring import score_extraction

    profile = _with_proposed_classes(tmp_path)
    data = tmp_path / "data"
    write_dataset(GenConfig(n_claims=4, seed=29, lob_weights=ALL_LINES,
                            other_mail=OtherMailConfig(n_matters=150)), data)
    text = {r["filename"]: r["doc_text"] for r in map(json.loads, (data / "default.jsonl").read_text().splitlines())}
    seen = set()
    for row in map(json.loads, (data / "ground_truth.jsonl").read_text().splitlines()):
        if not row["matter_id"].startswith("ICM-OTHER-"):
            continue
        spec = spec_for(row["expected"])
        truth = decode_fields(row["gt_fields"], dict(spec.field_types))
        result = score_extraction(profile, row["expected"], truth, truth, doc_text=text[row["filename"]],
                                  subclass=row["expected_subclass"])
        where = (row["filename"], row["expected"])
        assert result.overall_score == 1.0, (where, result.field_scores)
        assert result.audit_support["verified_precision"] == 1.0, (where, result.audit_support)
        seen.add((row["expected"], row["expected_subclass"]))
    assert {c for c, _ in seen} == {"other", "correspondence", "insurance_claim"}


def test_foreign_documents_and_panning_seeds_score_perfectly_under_dojo(tmp_path):
    """Unrelated mail in a claim's envelope and other documents inside threads: class ``other``
    wherever they arrive, scored 1.0 on the profile with the proposed class, and imported with
    nothing refused."""
    pytest.importorskip("mailroom_dojo.profile", reason="mailroom-dojo packages not installed")
    from icm.classes.registry import OTHER
    from icm.config import CorrespondenceMailConfig
    from icm.export.hub import export_hub
    from icm.export.mail import decode_fields
    from mailroom_dojo.field_scoring import score_extraction

    profile = _with_proposed_classes(tmp_path)
    data = tmp_path / "data"
    write_dataset(GenConfig(n_claims=30, seed=73, lob_weights=ALL_LINES, foreign_document_rate=0.5,
                            correspondence_mail=CorrespondenceMailConfig(n_matters=40, panning_seed_rate=0.5)), data)
    text = {r["filename"]: r["doc_text"] for r in map(json.loads, (data / "default.jsonl").read_text().splitlines())}
    groups = set()
    ext = {r["filename"]: r for r in map(json.loads, (data / "extended.jsonl").read_text().splitlines())}
    for row in map(json.loads, (data / "ground_truth.jsonl").read_text().splitlines()):
        if row["expected"] != "other":
            continue
        truth = decode_fields(row["gt_fields"], dict(OTHER.field_types))
        result = score_extraction(profile, "other", truth, truth, doc_text=text[row["filename"]],
                                  subclass=row["expected_subclass"])
        assert result.overall_score == 1.0, (row["filename"], result.field_scores)
        assert result.audit_support["verified_precision"] == 1.0, (row["filename"], result.audit_support)
        groups.add(ext[row["filename"]]["expectations"]["calibration_group"])
    assert groups == {"foreign_document", "panning_seed"}
    pytest.importorskip("pyarrow", reason="pyarrow not installed (the [hub] extra)")
    hub = pytest.importorskip("mailroom_labels.importers.hub", reason="mailroom-labels not installed")
    from mailroom_labels.profile import load_profile

    layout = tmp_path / "hub-layout"
    export_hub(data, layout)
    pins = {"0" * 40: {p.relative_to(layout).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in layout.rglob("*") if p.is_file()}}
    profile_path = CLIENT / "profile.yaml"
    built = hub.build_hub(
        tmp_path / "snapshot", dataset_dir=layout, default_dir=layout, profile=load_profile(profile_path),
        profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        repository=contract.SOURCE_CORPUS, revision="0" * 40, pins=pins,
    )
    assert built.source["unparseable_gt_fields"] == [] and not built.source["text_unverified_documents"]


def test_other_bin_imports_into_dojo_with_its_split(tmp_path):
    pytest.importorskip("pyarrow", reason="pyarrow not installed (the [hub] extra)")
    hub = pytest.importorskip("mailroom_labels.importers.hub", reason="mailroom-labels not installed")
    dojo_splits = pytest.importorskip("mailroom_labels.splits", reason="mailroom-labels not installed")
    from icm import splits
    from icm.config import OtherMailConfig
    from icm.export.hub import export_hub
    from mailroom_labels.models import CorpusEntry
    from mailroom_labels.profile import load_profile
    from mailroom_labels.snapshot import load_snapshot

    data, layout = tmp_path / "data", tmp_path / "hub-layout"
    write_dataset(GenConfig(n_claims=20, seed=31, lob_weights=ALL_LINES, other_mail=OtherMailConfig(n_matters=60),
                            splits=splits.SplitConfig(split_id="icm-v1")), data)
    summary = export_hub(data, layout)
    pins = {"0" * 40: {p.relative_to(layout).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in layout.rglob("*") if p.is_file()}}
    profile_path = CLIENT / "profile.yaml"
    built = hub.build_hub(
        tmp_path / "snapshot", dataset_dir=layout, default_dir=layout, profile=load_profile(profile_path),
        profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        repository=contract.SOURCE_CORPUS, revision="0" * 40, pins=pins,
    )
    source = built.source
    assert source["unparseable_gt_fields"] == [] and not source["text_unverified_documents"]
    rows = [r.data for r in load_snapshot(tmp_path / "snapshot").rows()]
    assert {r["doc_class"] for r in rows} == {"insurance_claim", "other", "correspondence"}
    index = {r["document_id"]: CorpusEntry(document_id=r["document_id"], doc_class=r["doc_class"],
                                           subclass=r["subclass"], split=r["split"]) for r in rows}
    split_dir = layout / summary["split"]["path"]
    manifest = dojo_splits.build_splits(
        tmp_path / "imported", source_file=split_dir / "assignments.jsonl", source_manifest=split_dir / "manifest.json",
        source_path="splits/icm-v1", repository=contract.SOURCE_CORPUS, commit="0" * 40, index=index,
        index_ref={"snapshot_id": "icm-test", "manifest_hash": "0" * 64, "revision": "0" * 40},
    )
    assert manifest["index_check"]["result"] == "pass" and manifest["index_check"]["assigned_in_index"] == len(rows)


# --- typed correspondence (stack 13): dojo's own class, profile and schemas ------------------


def test_correspondence_scores_perfectly_on_dojos_profile_and_schemas(profile, tmp_path):
    """Every correspondence subclass, scored on dojo's real ``correspondence`` class (no proposed
    profile): the ground truth fed back scores 1.0 with every value verified in the text, both
    on the full class and on the subclass's effective schema (core v3)."""
    from icm.classes.registry import CORRESPONDENCE
    from icm.config import CorrespondenceMailConfig
    from icm.export.mail import decode_fields
    from mailroom_dojo.field_scoring import score_extraction

    schemas = pytest.importorskip("mailroom_labels.extraction_schema", reason="mailroom-labels not installed")
    lineages = schemas.load_lineages(SCHEMAS)
    data = tmp_path / "data"
    write_dataset(GenConfig(n_claims=2, seed=37,
                            correspondence_mail=CorrespondenceMailConfig(n_matters=90, handwritten_rate=0.5)), data)
    text = {r["filename"]: r["doc_text"] for r in map(json.loads, (data / "default.jsonl").read_text().splitlines())}
    written = {r["filename"]: r.get("expectations", {}).get("handwritten", False)
               for r in map(json.loads, (data / "extended.jsonl").read_text().splitlines())}
    seen = set()
    for row in map(json.loads, (data / "ground_truth.jsonl").read_text().splitlines()):
        if row["expected"] != CORRESPONDENCE.key:
            continue
        subclass = row["expected_subclass"]
        truth = decode_fields(row["gt_fields"], dict(CORRESPONDENCE.field_types))
        # all 13 fields go in as the truth, the two profile-only ones included
        assert len(truth) == 13 and truth["content_topic"] and truth["sentiment_label"], row["filename"]
        where = (row["filename"], subclass)
        full = score_extraction(profile, CORRESPONDENCE.key, truth, truth, doc_text=text[row["filename"]],
                                subclass=subclass)
        assert full.overall_score == 1.0, (where, full.field_scores)
        assert full.audit_support["verified_precision"] == 1.0, (where, full.audit_support)
        core = score_extraction(profile, CORRESPONDENCE.key, truth, truth, doc_text=text[row["filename"]],
                                schema=lineages.effective_schema(CORRESPONDENCE.key, subclass), subclass=subclass)
        assert core.overall_score == 1.0, (where, core.field_scores)
        seen.add((subclass, written[row["filename"]]))
    assert {s for s, _ in seen} == set(CORRESPONDENCE.subclasses)
    # handwritten letters, demands, memo replies and notecards score the same way
    assert {s for s, hand in seen if hand} == {"letter", "demand", "memo", "other"}


def test_correspondence_imports_into_dojo_with_its_split(tmp_path):
    pytest.importorskip("pyarrow", reason="pyarrow not installed (the [hub] extra)")
    hub = pytest.importorskip("mailroom_labels.importers.hub", reason="mailroom-labels not installed")
    dojo_splits = pytest.importorskip("mailroom_labels.splits", reason="mailroom-labels not installed")
    from icm import splits
    from icm.config import CorrespondenceMailConfig
    from icm.export.hub import export_hub
    from mailroom_labels.models import CorpusEntry
    from mailroom_labels.profile import load_profile
    from mailroom_labels.snapshot import load_snapshot

    data, layout = tmp_path / "data", tmp_path / "hub-layout"
    write_dataset(GenConfig(n_claims=20, seed=43, lob_weights=ALL_LINES,
                            correspondence_mail=CorrespondenceMailConfig(n_matters=60),
                            splits=splits.SplitConfig(split_id="icm-v1")), data)
    summary = export_hub(data, layout)
    pins = {"0" * 40: {p.relative_to(layout).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in layout.rglob("*") if p.is_file()}}
    profile_path = CLIENT / "profile.yaml"
    built = hub.build_hub(
        tmp_path / "snapshot", dataset_dir=layout, default_dir=layout, profile=load_profile(profile_path),
        profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        repository=contract.SOURCE_CORPUS, revision="0" * 40, pins=pins,
    )
    source = built.source
    assert source["unparseable_gt_fields"] == [] and not source["text_unverified_documents"]
    rows = [r.data for r in load_snapshot(tmp_path / "snapshot").rows()]
    assert {r["doc_class"] for r in rows} == {"insurance_claim", "correspondence"}
    corr = [r for r in rows if r["doc_class"] == "correspondence"]
    assert {r["subclass"] for r in corr} == set(contract_subclasses("correspondence"))
    truth = {r["document_id"]: r for r in map(json.loads, (data / "ground_truth.jsonl").read_text().splitlines())}
    for r in corr:
        want = truth[r["document_id"]]["gt_fields"]
        for field in ("content_topic", "sentiment_label"):
            assert r["fields"][field]["presence"] == "populated", (r["document_id"], field)
            assert r["fields"][field]["value"] == want[field], (r["document_id"], field)
    index = {r["document_id"]: CorpusEntry(document_id=r["document_id"], doc_class=r["doc_class"],
                                           subclass=r["subclass"], split=r["split"]) for r in rows}
    split_dir = layout / summary["split"]["path"]
    manifest = dojo_splits.build_splits(
        tmp_path / "imported", source_file=split_dir / "assignments.jsonl", source_manifest=split_dir / "manifest.json",
        source_path="splits/icm-v1", repository=contract.SOURCE_CORPUS, commit="0" * 40, index=index,
        index_ref={"snapshot_id": "icm-test", "manifest_hash": "0" * 64, "revision": "0" * 40},
    )
    assert manifest["index_check"]["result"] == "pass" and manifest["index_check"]["assigned_in_index"] == len(rows)


def contract_subclasses(key: str) -> tuple[str, ...]:
    from icm.classes import spec_for

    return spec_for(key).subclasses
