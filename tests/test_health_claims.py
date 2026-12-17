"""Stack 21, task 2: commercial health claims and their claim forms."""

from __future__ import annotations

import random
from datetime import date

import pytest
from icm.config import GenConfig
from icm.export.mailroom import write_dataset
from icm.generate import generate_claim
from icm.rules.engine import decide
from icm.scenarios import defects
from icm.schema import contract
from icm.world import medical
from icm.world import reference as ref
from icm.world.sampler import sample_claim

HEALTH = ("health_professional", "health_institutional")
AS_OF = date(2026, 12, 1)


def _claim(lob: str, i: int):
    return sample_claim(random.Random(i), i, lob, AS_OF)


@pytest.mark.parametrize("lob", HEALTH)
def test_clean_health_claims_are_approved(lob):
    for i in range(60):
        assert decide(_claim(lob, i)).determination == "approved"


@pytest.mark.parametrize("lob", HEALTH)
def test_every_applicable_defect_derives_its_outcome(lob):
    kinds_seen = set()
    for i in range(40):
        for kind in defects.applicable(_claim(lob, i)):
            claim = _claim(lob, i)
            defect = defects.inject(claim, kind, random.Random(f"{i}|{kind}"))
            decision = decide(claim)
            assert decision.reasons == [defect.expected_reason], (lob, i, kind, decision.reasons)
            assert decision.determination == defect.expected_determination
            kinds_seen.add(kind)
    assert kinds_seen == set(defects.REGISTRY)


@pytest.mark.parametrize("lob", HEALTH)
def test_a_defect_keeps_the_service_codes_one_per_line_item(lob):
    for i in range(40):
        for kind in defects.applicable(_claim(lob, i)):
            claim = _claim(lob, i)
            defects.inject(claim, kind, random.Random(f"{i}|{kind}"))
            assert len(claim.details["service_codes"].split(",")) == len(claim.line_items), (kind, i)
            if lob == "health_institutional":
                d = claim.details
                assert d["admission"] == claim.loss.date_of_loss.isoformat() <= d["discharge"] <= claim.date_filed.isoformat()


@pytest.mark.parametrize("lob", HEALTH)
def test_excluded_peril_keeps_the_optional_documents_that_still_apply(lob):
    for i in range(40):
        claim = _claim(lob, i)
        optional = [a.kind for a in claim.attachments if not a.required]
        defects.inject(claim, "excluded_peril", random.Random(i))
        assert [a.kind for a in claim.attachments if not a.required] == optional
        assert claim.loss.peril in {p.key for p in ref.LINES[lob].excluded}


@pytest.mark.parametrize("lob", HEALTH)
def test_health_claim_form_states_the_core_verbatim(lob):
    cfg = GenConfig(n_claims=12, seed=3, lob_weights={lob: 1.0}, defect_rate=0.0)
    for i in range(12):
        gen = generate_claim(cfg, i)
        (form,) = [d for d in gen.documents if d.group_role == "claim_form"]
        assert form.doc_kind == f"{lob}_claim"
        for name in contract.CORE_FIELDS:
            assert form.fields[name].presence == "populated", name
        for name, label in form.fields.items():
            if label.presence == "populated" and contract.FIELD_TYPES[name] in ("id", "name", "date"):
                assert label.as_printed and all(p in form.doc_text for p in label.as_printed), name
        cents = round(gen.claim.claimed_cents)
        assert f"${cents // 100:,}.{cents % 100:02d}" in form.doc_text
        for code in gen.claim.details["service_codes"].split(","):
            assert code in form.doc_text
        assert form.fields["claim_type"].value == "health" and form.fields["intent"].value == "claim_filing"
        assert len(form.fields["keywords"].value) <= 8
        assert all(k in form.doc_text for k in form.fields["keywords"].value)


@pytest.mark.parametrize("lob", HEALTH)
def test_service_codes_come_from_the_code_set(lob):
    codes = {c for c, _ in medical.HCPCS}
    for i in range(30):
        claim = _claim(lob, i)
        assert set(claim.details["service_codes"].split(",")) <= codes
        assert 1 <= len(claim.details["diagnosis_codes"].split(",")) <= 4
        assert set(claim.details["diagnosis_codes"].split(",")) <= set(medical.ICD10)


def test_health_npis_are_never_real():
    for lob in HEALTH:
        for i in range(60):
            d = _claim(lob, i).details
            assert not medical.npi_is_valid(d["rendering_npi"])
            if lob == "health_institutional":
                assert not medical.npi_is_valid(d["attending_npi"])


def test_institutional_stay_is_inside_the_claim_dates():
    for i in range(80):
        claim = _claim("health_institutional", i)
        d = claim.details
        assert d["admission"] == claim.loss.date_of_loss.isoformat()
        assert d["admission"] <= d["discharge"] <= claim.date_filed.isoformat()
        assert d["facility"]


def test_professional_claims_carry_no_stay():
    assert "admission" not in _claim("health_professional", 1).details


@pytest.mark.parametrize("lob", HEALTH)
def test_health_files_render_to_pdf(lob, tmp_path):
    pytest.importorskip("playwright")
    pypdf = pytest.importorskip("pypdf")
    write_dataset(GenConfig(n_claims=4, seed=2, lob_weights={lob: 1.0}, renditions=["text", "pdf"]), tmp_path)
    pdfs = sorted(tmp_path.rglob("*.pdf"))
    assert pdfs
    for p in pdfs:
        assert len(pypdf.PdfReader(str(p)).pages) >= 1


# --- one story across the claim form, the bill and the physician's report ---------------------------------

def _health_gen(lob: str, n: int = 60, seed: int = 5):
    cfg = GenConfig(n_claims=n, seed=seed, lob_weights={lob: 1.0}, defect_rate=0.0)
    return [generate_claim(cfg, i) for i in range(n)]


def test_institutional_facility_is_the_bills_provider():
    for gen in _health_gen("health_institutional"):
        d = gen.claim.details
        assert d["facility"] == d["medical_provider"] and d["facility"] in ref.HOSPITALS
        form = next(x for x in gen.documents if x.group_role == "claim_form")
        assert d["facility"] in form.doc_text
        for doc in gen.documents:
            if doc.doc_kind == "medical_bill":
                assert d["facility"] in doc.doc_text


def test_same_day_surgery_stays_are_zero_days():
    seen = set()
    for i in range(200):
        claim = _claim("health_institutional", i)
        if claim.loss.peril == "outpatient_surgery":
            assert claim.details["admission"] == claim.details["discharge"]
            seen.add("outpatient_surgery")
        if "excluded_peril" in defects.applicable(claim):
            defects.inject(claim, "excluded_peril", random.Random(i))
            if claim.loss.peril == "cosmetic_surgery":
                assert claim.details["admission"] == claim.details["discharge"]
                seen.add("cosmetic_surgery")
    assert seen == {"outpatient_surgery", "cosmetic_surgery"}


def test_inpatient_stays_match_the_nights_the_description_states():
    words = {"four": 4, "five": 5}
    checked = 0
    for i in range(200):
        claim = _claim("health_institutional", i)
        if claim.loss.peril != "inpatient_admission":
            continue
        d, loss = claim.details, claim.loss
        nights = next(n for w, n in words.items() if f"{w} nights" in loss.description)
        stay = (date.fromisoformat(d["discharge"]) - date.fromisoformat(d["admission"])).days
        assert stay == min(nights, (claim.date_filed - loss.date_of_loss).days), loss.description
        checked += 1
    assert checked > 10


def _item_pool_ok(claim) -> bool:
    codes = claim.details["service_codes"].split(",")
    return len(codes) == len(claim.line_items) and all(
        c in medical.CODES_FOR_ITEM[i.description] for c, i in zip(codes, claim.line_items))


@pytest.mark.parametrize("lob", HEALTH)
def test_every_service_code_belongs_to_its_items_pool_before_and_after_every_defect(lob):
    assert {c for pool in medical.CODES_FOR_ITEM.values() for c in pool} <= {c for c, _ in medical.HCPCS}
    for i in range(60):
        assert _item_pool_ok(_claim(lob, i)), i
        for kind in defects.applicable(_claim(lob, i)):
            claim = _claim(lob, i)
            defects.inject(claim, kind, random.Random(f"{i}|{kind}"))
            assert _item_pool_ok(claim), (i, kind)


@pytest.mark.parametrize("lob", HEALTH)
def test_a_health_physicians_report_states_the_claims_diagnosis_and_no_injury(lob):
    found = 0
    for gen in _health_gen(lob, n=120, seed=9):
        for doc in gen.documents:
            if doc.doc_kind != "physician_report":
                continue
            first = gen.claim.details["diagnosis_codes"].split(",")[0]
            assert f"Diagnosis: {medical.ICD10_TEXT[first]}" in doc.doc_text
            assert "Date of Service" in doc.doc_text
            for banned in ("Injury", "Occupational", "Work Status", "Off work", "duty", "Soft-tissue"):
                assert banned not in doc.doc_text, banned
            found += 1
    assert found > 5
