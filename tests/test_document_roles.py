"""Every role the generator writes has a group in mailroom-dojo's document roles.

dojo reads ``group_role`` through its client's ``document-roles.yaml`` (its ADR-0027, pull request
#105): a token not listed for its class is an ``unknown_group_role`` error. ``icm.classes.roles``
copies that file (``DOJO_ROLES``) and names what the generator adds (``ADDITIONS``). These tests
check the generator's output against both, and, when a dojo checkout carrying the file is given
(``ICM_MAILROOM_DOJO_SRC``), that the copy is still the file and that dojo's own parser accepts the
additions and places every role the generator wrote.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from icm import splits
from icm.classes import attachment, roles
from icm.classes.registry import CORRESPONDENCE
from icm.config import CorrespondenceMailConfig, GenConfig, OtherMailConfig
from icm.export.mailroom import write_dataset

from .conftest import LOBS

DOJO = Path(os.environ.get("ICM_MAILROOM_DOJO_SRC", "/home/user/exios66/mailroom-dojo"))
DOJO_ROLES_FILE = DOJO / "config" / "clients" / "mailroom-dataset" / "document-roles.yaml"

# Every stream at once: claim files with defects and foreign mail, correspondence threads with
# panning seeds, and the other bin with its hard positives and boundary pairs.
CFG = GenConfig(n_claims=30, seed=83, file_defect_rate=0.3, foreign_document_rate=0.3,
                lob_weights={lob: 1.0 for lob in LOBS}, splits=splits.SplitConfig(split_id="icm-test"),
                correspondence_mail=CorrespondenceMailConfig(n_matters=40, panning_seed_rate=0.3),
                other_mail=OtherMailConfig(n_matters=40, hard_positive_rate=0.3, pair_rate=0.4))


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture(scope="module")
def truth(tmp_path_factory) -> list[dict]:
    out = tmp_path_factory.mktemp("roles")
    write_dataset(CFG, out)
    return _read(out / "ground_truth.jsonl") + _read(out / "bundles_ground_truth.jsonl")


def test_every_written_role_has_a_group(truth):
    unplaced = sorted({(r["expected"], r["group_role"]) for r in truth
                       if roles.group_of(r["expected"], r["group_role"]) is None})
    assert unplaced == []
    # The sample reaches every class and group the generator writes.
    reached = {(r["expected"], roles.group_of(r["expected"], r["group_role"])) for r in truth}
    assert reached >= {("insurance_claim", "claim_level"), ("insurance_claim", "attachment"),
                       ("insurance_claim", "package"), ("correspondence", "claim_level"),
                       ("other", "claim_level")}


def test_correspondence_carries_the_hub_role_and_keeps_its_kind_elsewhere(truth):
    rows = [r for r in truth if r["expected"] == CORRESPONDENCE.key]
    assert rows
    assert {r["group_role"] for r in rows} == {roles.CORRESPONDENCE_ROLE}
    assert {r["expected_subclass"] for r in rows} <= set(CORRESPONDENCE.subclasses)


def test_the_additions_are_exactly_what_dojo_does_not_list():
    for doc_class, groups in roles.ADDITIONS.items():
        listed = {t for g in roles.DOJO_ROLES.get(doc_class, {}).values() for t in g}
        assert not listed & {t for g in groups.values() for t in g}, doc_class
    # Every attachment kind of the library is an attachment, from dojo's list or the additions.
    assert set(roles.ROLES["insurance_claim"]["attachment"]) == set(attachment.ATTACHMENT_KINDS) | {"cover_letter"}
    # No token sits in two groups of its class (dojo refuses that file).
    for doc_class, groups in roles.ROLES.items():
        tokens = [t for g in groups.values() for t in g]
        assert len(tokens) == len(set(tokens)), doc_class


def test_no_role_is_standalone_and_an_unknown_one_has_no_group():
    assert roles.group_of("insurance_claim", None) == "claim_level"
    assert roles.group_of("insurance_claim", "") == "claim_level"
    assert roles.group_of("insurance_claim", "pamphlet") is None
    assert roles.group_of("correspondence", "email") is None


# --- against dojo's own file and parser, when the checkout carries them ------------------------


@pytest.mark.skipif(not DOJO_ROLES_FILE.is_file(),
                    reason="no document-roles.yaml in the mailroom-dojo checkout (dojo #105 not merged there)")
def test_the_copy_is_dojos_file():
    import yaml

    raw = yaml.safe_load(DOJO_ROLES_FILE.read_text(encoding="utf-8"))
    assert {c: {g: tuple(t) for g, t in groups.items()} for c, groups in raw["classes"].items()} == {
        c: dict(groups) for c, groups in roles.DOJO_ROLES.items()}


def test_dojos_parser_accepts_the_additions_and_places_every_written_role(truth):
    document_roles = pytest.importorskip("mailroom_labels.document_roles",
                                         reason="mailroom-labels with document roles (dojo #105) not installed")
    raw = {"schema": document_roles.DOCUMENT_ROLES_SCHEMA,
           "classes": {c: {g: list(t) for g, t in groups.items()} for c, groups in roles.ROLES.items()}}
    parsed = document_roles.parse_document_roles(raw)
    assert sorted({(r["expected"], r["group_role"]) for r in truth
                   if parsed.group_of(r["expected"], r["group_role"]) is None}) == []
    # And dojo's file as it stands refuses exactly the additions.
    as_is = document_roles.parse_document_roles(
        {"schema": document_roles.DOCUMENT_ROLES_SCHEMA,
         "classes": {c: {g: list(t) for g, t in groups.items()} for c, groups in roles.DOJO_ROLES.items()}})
    refused = {(r["expected"], r["group_role"]) for r in truth if as_is.group_of(r["expected"], r["group_role"]) is None}
    added = {(c, t) for c, groups in roles.ADDITIONS.items() for g in groups.values() for t in g}
    assert refused <= added
