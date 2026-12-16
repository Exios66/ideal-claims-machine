"""Claim files: the packet planner's rules, labels on the new documents, and coverage."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from icm.audit.contract import audit
from icm.config import GenConfig, load_config
from icm.export.mailroom import write_dataset
from icm.generate import generate, generate_claim
from icm.packet.plan import reached_amount_review
from icm.schema import contract
from icm.templates import library
from icm.world import reference as ref
from pydantic import ValidationError

from .conftest import LOBS

ROOT = Path(__file__).resolve().parents[1]
ALL = GenConfig(n_claims=400, seed=21, defect_rate=0.7, lob_weights={lob: 1.0 for lob in LOBS})
ATTACHMENT_ROLES = set(library.ALL)


@pytest.fixture(scope="module")
def claims():
    return list(generate(ALL))


def test_every_file_opens_with_the_claim_and_ends_with_the_determination(claims):
    for gen in claims:
        roles = [d.group_role for d in gen.documents]
        assert roles.count("claim_form") == 1 and roles.count("determination_letter") == 1
        assert roles[-1] == "determination_letter"
        assert roles[0] in ("cover_letter", "claim_form")
        assert roles.index("claim_form") <= 1
        assert len({d.doc_kind for d in gen.documents}) == len(gen.documents), "a kind appears twice"


def test_an_attachment_not_received_is_never_in_the_file(claims):
    missing_seen = 0
    for gen in claims:
        kinds = {d.doc_kind for d in gen.documents}
        for a in gen.claim.attachments:
            if not a.received:
                missing_seen += 1
                assert a.kind not in kinds, (gen.claim.claim_id, a.kind)
    assert missing_seen


def test_letters_and_reports_follow_the_decision(claims):
    for gen in claims:
        roles = {d.group_role for d in gen.documents}
        assert ("reservation_of_rights" in roles) == ("R_SIU_REFERRAL" in gen.decision.reasons)
        if "adjuster_report" in roles:
            assert reached_amount_review(gen.decision)
    assert any("adjuster_report" in {d.group_role for d in g.documents} for g in claims)
    assert any("reservation_of_rights" in {d.group_role for d in g.documents} for g in claims)


def test_each_line_files_on_its_own_form(claims):
    forms = {}
    for gen in claims:
        (form,) = [d for d in gen.documents if d.group_role == "claim_form"]
        forms.setdefault(gen.claim.lob, set()).add(form.doc_kind)
    assert forms["workers_comp"] == {"first_report_of_injury"}
    assert forms["life"] == {"claimant_statement"}
    for lob in ("auto", "property", "liability", "travel"):
        assert forms[lob] == {"loss_notice"}


def test_only_letters_determine_and_attachments_claim_no_amount(claims):
    for gen in claims:
        for doc in gen.documents:
            fields = doc.fields
            if doc.group_role in ATTACHMENT_ROLES:
                # Only a demand or a sworn proof of loss claims an amount; only a document about the
                # policy itself (declarations, beneficiary designation, inventory, proof) cites it.
                states_amount = doc.group_role in library.STATES_AMOUNT
                states_policy = doc.group_role in library.STATES_POLICY
                assert (fields["claimed_amount"].presence == "populated") == states_amount, doc.doc_kind
                assert (fields["policy_number"].presence == "populated") == states_policy, doc.doc_kind
                assert fields["intent"].value == "other"
            if doc.group_role not in ("determination_letter", "reservation_of_rights"):
                assert fields["coverage_determination"].value is None, doc.doc_kind
            if doc.group_role == "reservation_of_rights":
                assert fields["coverage_determination"].value == "pending"
                assert any(c.startswith("Reservation Of Rights:") for c in fields["claim_checklist"].value)
            if doc.group_role == "adjuster_report":
                assert fields["intent"].value == "loss_report"
            if doc.group_role == "cover_letter":
                assert fields["claim_number"].value is None, "no claim number exists when the claim is sent"


def test_insured_party_is_labelled_only_where_the_insured_is_named(claims):
    """A third-party claimant on a receipt or police report is not the insured."""
    for gen in claims:
        for doc in gen.documents:
            label = doc.fields["insured_party"]
            if label.value is not None:
                assert label.value == gen.claim.insured.name
                assert label.as_printed and all(p == gen.claim.insured.name for p in label.as_printed)


def test_every_label_is_printed_where_its_span_says(claims):
    for gen in claims:
        for doc in gen.documents:
            for name, label in doc.fields.items():
                for (start, end), printed in zip(label.spans, label.as_printed):
                    assert doc.doc_text[start:end] == printed, (doc.doc_kind, name)
                if label.presence == "populated" and contract.FIELD_TYPES[name] in ("id", "name", "date"):
                    assert label.as_printed, (doc.doc_kind, name, "a populated identifier must be printed")


def test_the_claim_files_dataset_conforms(tmp_path):
    write_dataset(GenConfig(n_claims=120, seed=4, lob_weights={lob: 1.0 for lob in LOBS}), tmp_path)
    assert audit(tmp_path) == []


# --- coverage ----------------------------------------------------------------------------------


def test_phase3_config_reaches_every_required_value(tmp_path):
    cfg = load_config(ROOT / "configs/phase3.yaml")
    manifest = write_dataset(cfg, tmp_path)
    coverage = manifest["coverage"]
    assert coverage["missing"] == {}
    assert set(coverage["by_axis"]["coverage_determination"]) == set(contract.DETERMINATIONS)
    assert set(coverage["by_axis"]["intent"]) == set(contract.INTENTS) - {"claim_data_record"}
    assert set(coverage["by_axis"]["claim_type"]) == set(contract.CLAIM_TYPES) - {"health"}
    assert audit(tmp_path) == []


def test_a_required_value_no_document_reaches_fails_the_run(tmp_path):
    cfg = GenConfig(n_claims=5, seed=1, lob_weights={"auto": 1.0},
                    require_coverage={"line": ["life"], "intent": ["claim_filing"]})
    with pytest.raises(SystemExit, match=r"\{'line': \['life'\]\}"):
        write_dataset(cfg, tmp_path)
    assert json.loads((tmp_path / "manifest.json").read_text())["coverage"]["missing"] == {"line": ["life"]}


@pytest.mark.parametrize("required", [{"colour": ["red"]}, {"intent": ["fnol"]}, {"line": ["marine"]}])
def test_require_coverage_names_known_axes_and_values(required):
    with pytest.raises(ValidationError):
        GenConfig(require_coverage=required)


def test_new_lines_use_dojo_vocabularies():
    for key in ref.CLAIM_FILE_LINES:
        line = ref.LINES[key]
        assert line.claim_type in contract.CLAIM_TYPES
        assert contract.subclass_for(line.key) not in contract.CMS_SOURCE_TABLES
        assert set(line.base_documents) <= set(ref.ATTACHMENT_LABELS)


def test_a_life_letter_is_addressed_to_the_beneficiary_not_the_decedent():
    cfg = GenConfig(n_claims=15, seed=4, defect_rate=0.0, lob_weights={"life": 1.0})
    for index in range(cfg.n_claims):
        gen = generate_claim(cfg, index)
        if gen.claim.claimant.name == gen.claim.insured.name:
            continue
        letter = next(d for d in gen.documents if d.doc_kind == "determination_letter")
        assert f"Dear {gen.claim.claimant.name}," in letter.doc_text
        assert f"Dear {gen.claim.insured.name}," not in letter.doc_text
        return
    raise AssertionError("every life claim used the insured as the claimant")


def test_post_loss_travel_receipts_are_not_dated_when_the_policy_was_bought():
    cfg = GenConfig(n_claims=30, seed=6, defect_rate=0.0, lob_weights={"travel": 1.0})
    seen = set()
    for index in range(cfg.n_claims):
        gen = generate_claim(cfg, index)
        receipt = next((d for d in gen.documents if d.doc_kind == "receipts"), None)
        if receipt is None:
            continue
        paid = date.fromisoformat(next(line.split(": ", 1)[1] for line in receipt.doc_text.splitlines()
                                       if line.startswith("Date Paid:")))
        peril = gen.claim.loss.peril
        seen.add(peril)
        if peril in {"lost_baggage", "trip_interruption"}:
            assert paid >= gen.claim.loss.date_of_loss
        else:
            assert paid == gen.claim.policy.effective
    assert {"lost_baggage", "trip_interruption", "trip_cancellation_illness"} <= seen


def test_adjuster_report_says_when_no_proof_was_received(claims):
    from icm.templates.reports import adjuster_report

    gen = next(g for g in claims if any(d.group_role == "adjuster_report" for d in g.documents))
    claim = gen.claim.model_copy(update={"attachments": [a.model_copy(update={"received": False})
                                                          for a in gen.claim.attachments]})
    _, label = adjuster_report(claim, gen.decision)
    checklist = label.fields["claim_checklist"].value
    assert "Proof Of Loss: none received" in checklist
    assert not any(c.startswith("Proof Of Loss: received") for c in checklist)
