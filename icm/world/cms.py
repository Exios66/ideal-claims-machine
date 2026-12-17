"""CMS Medicare records: a claim on a Medicare line is one record of a CMS table, not a claim file.

The values follow the shapes of the dataset's CMS rows (``carrier``, ``inpatient``, ``outpatient``
and ``pde``). Everything in them is synthetic: names come from our lists, NPIs fail the NPI Luhn
check, NDCs carry the never-assigned labeler 00000, and amounts are whole tens of dollars. Dates
fall in 2008-2009, whatever the run's ``as_of_date``. The record is always approved and never has a
defect, an adjuster or denial reasons.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from itertools import pairwise

from ..schema.world import Claim, Coverage, LineItem, Loss, Policy
from . import medical
from . import reference as ref

#: The first three digits of a table's claim numbers.
CLAIM_PREFIX = {"carrier": "887", "inpatient": "196", "outpatient": "542", "pde": "233"}
#: Every service date falls in this window.
FIRST_DAY, LAST_DAY = date(2008, 1, 1), date(2009, 12, 31)
INSURER = "CMS Medicare"

_SERVICE_TEXT = dict(medical.HCPCS)


def description(table: str, d: dict[str, str]) -> str:
    """The ``damages_description`` of a record, from the codes in its details."""
    icd9 = d["icd9"].replace(",", ", ")
    if table == "carrier":
        return (f"Physician/supplier professional services {d['from_date']} to {d['thru_date']}; "
                f"diagnoses (ICD-9): {icd9}; {len(d['hcpcs'].split(','))} billed service lines.")
    if table == "outpatient":
        return (f"Outpatient facility services on {d['from_date']}; diagnoses (ICD-9): {icd9}; "
                f"services (HCPCS): {d['hcpcs'].replace(',', ', ')}.")
    if table == "inpatient":
        return (f"Inpatient hospital stay from {d['from_date']} to {d['thru_date']} ({d['days']} covered days), "
                f"MS-DRG {d['drg']}. Principal diagnoses (ICD-9): {icd9}.")
    return (f"Pharmacy fill of prescription drug product NDC {d['ndc']} ({float(d['quantity']):.1f} units, "
            f"{d['days_supply']}-day supply) on {d['from_date']}.")


def _tens(rng: random.Random, low: int, high: int) -> int:
    """Whole tens of dollars between ``low`` and ``high``, in cents."""
    return rng.randint(low // 10, high // 10) * 1000


def _split(rng: random.Random, total: int, lines: int) -> list[int]:
    """``total`` cents (whole tens) split into ``lines`` parts, each at least $10."""
    tens = total // 1000
    cuts = sorted(rng.sample(range(1, tens), lines - 1)) if lines > 1 else []
    edges = [0, *cuts, tens]
    return [(b - a) * 1000 for a, b in pairwise(edges)]


def _start(rng: random.Random, span_days: int) -> date:
    return FIRST_DAY + timedelta(days=rng.randint(0, (LAST_DAY - FIRST_DAY).days - span_days))


def _person(rng: random.Random) -> str:
    return f"{rng.choice(ref.LAST_NAMES)}, {rng.choice(ref.FIRST_NAMES)}".upper()


def sample_cms_claim(rng: random.Random, index: int, line: ref.Line) -> Claim:
    from .sampler import MAX_CLAIMS, _email, _party

    if not 0 <= index < MAX_CLAIMS:
        raise ValueError(f"claim index {index} is outside the serial range [0, {MAX_CLAIMS})")
    table = line.cms_table
    d: dict[str, str] = {}
    if table == "carrier":
        n = rng.randint(1, 4)
        codes = [rng.choice(medical.HCPCS)[0] for _ in range(n)]
        paid = [_tens(rng, 10, 150) for _ in range(n)]
        icd9 = rng.sample(medical.ICD9, k=rng.randint(1, 3))
        start = _start(rng, 3)
        thru = start + timedelta(days=rng.choice((0, 0, 1, 2, 3)))
        items = [LineItem(description=f"{c} {_SERVICE_TEXT[c]}", amount_cents=a) for c, a in zip(codes, paid)]
        d["npis"], d["hcpcs"] = medical.npi(rng), ",".join(codes)
    elif table == "outpatient":
        codes = [c for c, _ in rng.sample(medical.HCPCS, k=rng.randint(1, 15))]
        total = _tens(rng, 10, 3000)
        paid = _split(rng, total, rng.randint(1, min(3, total // 1000)))
        icd9 = rng.sample(medical.ICD9, k=rng.randint(2, 5))
        start = thru = _start(rng, 0)
        items = [LineItem(description=f"Outpatient facility services, line {i}", amount_cents=a)
                 for i, a in enumerate(paid, start=1)]
        d["facility_id"], d["npis"], d["hcpcs"] = medical.facility_id(rng), medical.npi(rng), ",".join(codes)
    elif table == "inpatient":
        days = rng.randint(1, 20)
        drg = rng.choice(medical.MS_DRG)
        icd9 = rng.sample(medical.ICD9, k=rng.randint(2, 6))
        start = _start(rng, days)
        thru = start + timedelta(days=days)
        items = [LineItem(description=f"Inpatient hospital stay, MS-DRG {drg}", amount_cents=rng.randint(1, 30) * 100_000)]
        d["facility_id"] = medical.facility_id(rng)
        d["npis"] = ",".join(medical.npi(rng) for _ in range(rng.randint(1, 2)))
        d["drg"], d["days"] = drg, str(days)
    else:
        start = thru = _start(rng, 0)
        icd9 = []
        items = [LineItem(description="Prescription drug fill", amount_cents=_tens(rng, 10, 200))]
        d["ndc"] = medical.ndc(rng)
        d["quantity"], d["days_supply"] = rng.choice(("30.0", "90.0")), rng.choice(("30", "90"))
    d["from_date"], d["thru_date"] = start.isoformat(), thru.isoformat()
    d["icd9"] = ",".join(icd9)

    person = _party(rng, "person")
    name = _person(rng)
    insured = person.model_copy(update={"name": name, "email": _email(name)})
    peril = line.covered[0]
    cov = Coverage(code=line.coverage_code, name=line.coverage_name, limit_cents=line.limits[0] * 100,
                   deductible_cents=0, covered_perils=[peril.key], excluded_perils=[])
    policy = Policy(
        number=medical.beneficiary_id(rng), lob=line.key, carrier=INSURER, agency="Medicare",
        effective=date(start.year, 1, 1), expiration=date(start.year + 1, 12, 31),
        notice_limit_days=line.notice_limit_days, coverage=cov)
    return Claim(
        claim_id=f"ICM-{index:06d}", index=index, lob=line.key, policy=policy,
        claim_number=f"{CLAIM_PREFIX[table]}{(index * 7919) % MAX_CLAIMS:012d}",
        insured=insured, claimant=insured, claimant_relationship="insured", adjuster="",
        loss=Loss(peril=peril.key, date_of_loss=start, location=insured.address, description=description(table, d)),
        line_items=items, date_filed=thru, decision_date=thru, attachments=[], prior_claims_12m=0, details=d)
