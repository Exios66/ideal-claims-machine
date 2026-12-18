"""The full attachment library (spec section 6a, phase 5): every kind renders, labels only what
it prints, carries its own entities in the sidecar, and never changes the claim."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from icm.audit.contract import audit
from icm.config import GenConfig
from icm.export.mailroom import write_dataset
from icm.generate import generate
from icm.schema import contract
from icm.templates import library
from icm.world import reference as ref
from icm.world.sampler import optional_kinds

from .conftest import LOBS

CFG = GenConfig(n_claims=240, seed=33, defect_rate=0.4, lob_weights={lob: 1.0 for lob in LOBS})


@pytest.fixture(scope="module")
def claims():
    return list(generate(CFG))


def test_every_attachment_kind_renders(claims):
    kinds = {d.doc_kind for g in claims for d in g.documents}
    assert set(library.ALL) <= kinds, set(library.ALL) - kinds
    assert set(library.ALL) <= set(ref.ATTACHMENT_LABELS)


def test_every_planned_document_is_sent_and_listed(claims):
    """No attachment is listed without being in the file, or in the file without being listed."""
    for gen in claims:
        in_file = {d.doc_kind for d in gen.documents}
        for a in gen.claim.attachments:
            if a.kind == "claim_form":
                continue
            assert (a.kind in in_file) == a.received, (gen.claim.claim_id, a.kind)
        (form,) = [d for d in gen.documents if d.group_role == "claim_form"]
        listed = " ".join(form.fields["supporting_documents"].value or [])
        for a in gen.claim.attachments:
            if a.received and a.kind != "claim_form":
                assert ref.ATTACHMENT_LABELS[a.kind] in listed, (gen.claim.claim_id, a.kind)


def test_optional_documents_are_never_required_and_fit_the_peril(claims):
    optional = 0
    for gen in claims:
        allowed = {k for k, _ in optional_kinds(gen.claim.lob, gen.claim.loss.peril)}
        for a in gen.claim.attachments:
            if not a.required:
                optional += 1
                assert a.received and a.kind in allowed, (gen.claim.claim_id, a.kind)
    assert optional


def test_populated_fields_are_printed(claims):
    for gen in claims:
        for doc in gen.documents:
            if doc.doc_kind not in library.TEMPLATES:
                continue
            for name, label in doc.fields.items():
                if label.presence == "populated" and contract.FIELD_TYPES[name] in ("id", "name", "date", "money"):
                    assert label.as_printed, (doc.doc_kind, name)
                for (s, e), printed in zip(label.spans, label.as_printed):
                    assert doc.doc_text[s:e] == printed


def test_attachments_carry_their_entities(claims):
    for gen in claims:
        for doc, layout in zip(gen.documents, gen.layouts):
            if doc.doc_kind in library.ALL:
                assert layout.entities, doc.doc_kind


def test_the_dataset_conforms_and_exports_entities(tmp_path):
    cfg = CFG.model_copy(update={"n_claims": 60})
    write_dataset(cfg, tmp_path)
    assert audit(tmp_path) == []
    rows = [json.loads(line) for line in (tmp_path / "extended.jsonl").read_text().splitlines()]
    assert any(r["doc_kind"] == "recorded_statement" and r["attachment_entities"]["speakers"] for r in rows)
    assert all("attachment_entities" in r for r in rows if r["doc_kind"] in library.ALL)


def test_same_claim_same_attachment():
    a = {d.doc_text for g in generate(CFG.model_copy(update={"n_claims": 20})) for d in g.documents}
    b = {d.doc_text for g in generate(CFG.model_copy(update={"n_claims": 20})) for d in g.documents}
    assert a == b


def test_every_attachment_is_part_of_the_submission():
    """What the claimant sends, the whole library included, is in the claim_submission package."""
    from icm.export.bundles import SUBMISSION_ROLES

    assert set(library.ALL) <= SUBMISSION_ROLES


def test_a_statement_with_no_treatment_charges_owes_nothing(claims):
    """With no treatment claimed, the bill is addressed to the insurer and must not send it elsewhere."""
    bills = [d for g in claims for d in g.documents if d.doc_kind == "medical_bill"]
    empty = [d for d in bills if "Total Charges: $0.00" in d.doc_text]
    assert empty and len(empty) < len(bills)
    for doc in empty:
        assert "Bill To:" in doc.doc_text
        assert "Billed to" not in doc.doc_text
        assert "no charge" in doc.doc_text
