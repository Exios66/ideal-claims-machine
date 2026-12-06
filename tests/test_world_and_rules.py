"""World invariants, the rules, and the two independent derivations."""

from datetime import date

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from icm.rng import substream
from icm.rules.engine import FRAUD_REFER_THRESHOLD, decide, fraud_score
from icm.rules.rederive import rederive
from icm.scenarios import defects
from icm.world import reference as ref
from icm.world.sampler import MAX_CLAIMS, optional_kinds, sample_claim

from .conftest import AS_OF, LOBS


def clean(seed: int, index: int, lob: str, as_of: date = AS_OF):
    return sample_claim(substream(seed, "claim", index), index, lob, as_of)


def agree(claim):
    decision, again = decide(claim), rederive(claim.model_dump(mode="json"))
    assert (again["determination"], again["reasons"], again["payable_cents"]) == (
        decision.determination, sorted(decision.reasons), decision.payable_cents)
    return decision


@settings(max_examples=300, deadline=None)
@given(seed=st.integers(0, 2**32), index=st.integers(0, MAX_CLAIMS - 1), lob=st.sampled_from(LOBS),
       as_of=st.dates(date(2015, 1, 1), date(2035, 12, 31)))
def test_clean_claim_invariants(seed, index, lob, as_of):
    claim = clean(seed, index, lob, as_of)
    p, cov = claim.policy, claim.policy.coverage
    assert p.effective < claim.loss.date_of_loss <= p.expiration
    assert claim.loss.date_of_loss <= claim.date_filed <= claim.decision_date <= as_of
    assert claim.loss.peril in cov.covered_perils
    assert all(i.amount_cents > 0 and i.covered for i in claim.line_items)
    assert cov.deductible_cents < claim.claimed_cents <= 0.85 * cov.limit_cents
    assert all(a.received for a in claim.attachments)
    assert fraud_score(claim) < FRAUD_REFER_THRESHOLD
    assert "555-01" in claim.insured.phone and claim.insured.email.endswith("@example.com")
    decision = agree(claim)
    assert (decision.determination, decision.reasons) == ("approved", ["R_OK"])
    assert decision.payable_cents == claim.claimed_cents - cov.deductible_cents


@settings(max_examples=300, deadline=None)
@given(seed=st.integers(0, 2**32), index=st.integers(0, MAX_CLAIMS - 1), lob=st.sampled_from(LOBS),
       kind=st.sampled_from(sorted(defects.REGISTRY)))
def test_each_defect_breaks_exactly_its_rule(seed, index, lob, kind):
    claim = clean(seed, index, lob)
    if kind not in defects.applicable(claim):
        return
    defect = defects.inject(claim, kind, substream(seed, "defect", index))
    decision = agree(claim)
    assert decision.reasons == [defect.expected_reason]
    assert decision.determination == defect.expected_determination == ref.REASONS[defect.expected_reason][0]
    assert claim.loss.date_of_loss <= claim.date_filed <= AS_OF
    if decision.determination == "partial":
        assert 0 < decision.payable_cents < claim.claimed_cents


def test_ten_thousand_claims_agree():
    """Plan gate for phase 2: both derivations agree on 10k clean and defective claims."""
    seen = set()
    for index in range(10_000):
        claim = clean(3, index, LOBS[index % 3])
        seen.add(claim.claim_number)
        kinds = defects.applicable(claim)
        if index % 2:
            defects.inject(claim, kinds[index % len(kinds)], substream(3, "defect", index))
        agree(claim)
    assert len(seen) == 10_000  # claim numbers never collide


@pytest.mark.parametrize("lob", LOBS)
def test_reference_data_is_consistent(lob):
    line = ref.LINES[lob]
    assert not {p.key for p in line.covered} & {p.key for p in line.excluded}
    for peril in (*line.covered, *line.excluded):
        assert peril.descriptions and peril.items
        assert set(peril.extra_documents) <= set(ref.ATTACHMENT_LABELS)
    assert set(line.base_documents) <= set(ref.ATTACHMENT_LABELS)
    assert {reason for _, reason in defects.REGISTRY.values()} <= set(ref.REASONS)


def test_defects_record_every_policy_field_they_change():
    import copy

    for kind in defects.REGISTRY:
        for index in range(40):
            claim = sample_claim(substream(9, "claim", index), index, ("auto", "property", "liability")[index % 3],
                                 date(2026, 12, 1))
            if kind not in defects.applicable(claim):
                continue
            before = copy.deepcopy(claim)
            defect = defects.inject(claim, kind, substream(9, "defect", index))
            for path in ("policy.effective", "policy.expiration"):
                section, field = path.split(".")
                if getattr(getattr(before, section), field) != getattr(getattr(claim, section), field):
                    assert path in defect.touched, (kind, index, path, defect.touched)


def test_an_excluded_peril_brings_its_own_documents():
    for index in range(60):
        claim = sample_claim(substream(4, "claim", index), index, ("auto", "property", "liability")[index % 3],
                             date(2026, 12, 1))
        defects.inject(claim, "excluded_peril", substream(4, "defect", index))
        line = ref.LINES[claim.lob]
        peril = line.peril(claim.loss.peril)
        required = [a.kind for a in claim.attachments if a.required]
        assert required == list(dict.fromkeys((*line.base_documents, *peril.extra_documents)))
        # optional documents the claimant sent stay only if they belong to the new peril
        allowed = {k for k, _ in optional_kinds(claim.lob, peril.key)}
        assert all(a.kind in allowed for a in claim.attachments if not a.required)
        has_report = any(a.kind in ("police_report", "fire_report") for a in claim.attachments)
        assert (claim.loss.authority_report_number is not None) == has_report


def test_claim_serials_never_wrap():
    from icm.world.sampler import MAX_CLAIMS

    with pytest.raises(ValueError, match="serial range"):
        sample_claim(substream(1, "claim", MAX_CLAIMS), MAX_CLAIMS, "auto", date(2026, 12, 1))


def test_a_duplicate_claim_number_changes_only_the_serial():
    import random

    claim = clean(5, 3, "auto")
    for number in ("HL-2026-0102026", "OQ2026102026", "2026-AU-102026"):
        claim.claim_number = number
        defects.duplicate_claim(claim, random.Random(0))
        assert claim.duplicate_of[:-4] == number[:-4], number
        assert claim.duplicate_of != number
