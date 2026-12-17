"""Sample one clean, valid claim. Defects are added afterwards by ``icm.scenarios``.

A clean claim passes every rule and is approved in full; the tests assert it.
"""

from __future__ import annotations

import random
import re
from datetime import date, timedelta

from ..schema.world import Attachment, Claim, Coverage, LineItem, Loss, Party, Policy
from . import medical
from . import reference as ref

#: Claim serials are six digits from a bijection of the index, so at most this many claims per run.
MAX_CLAIMS = 900_000


_AREA_CODES = [n for n in range(205, 990) if n % 100 != 11]


def _address(rng: random.Random) -> tuple[str, str]:
    city, state, zip2 = rng.choice(ref.CITIES)
    street = f"{rng.randint(100, 9899)} {rng.choice(ref.STREETS)}"
    return f"{street}, {city}, {state} {zip2}{rng.randint(0, 999):03d}", f"{city}, {state}"


def _person(rng: random.Random) -> str:
    return f"{rng.choice(ref.FIRST_NAMES)} {rng.choice(ref.LAST_NAMES)}"


def _party(rng: random.Random, kind: str) -> Party:
    name = _person(rng) if kind == "person" else rng.choice(ref.BUSINESSES)
    address, _ = _address(rng)
    return Party(
        name=name, kind=kind, address=address,
        phone=f"({rng.choice(_AREA_CODES)}) 555-01{rng.randint(0, 99):02d}",
        email=_email(name),
    )


def _email(name: str) -> str:
    local = "".join(ch for ch in name.lower().replace(" ", ".") if ch.isalnum() or ch == ".")
    # "Harrow & Pike" leaves two dots in a row, which no mail address may hold.
    local = re.sub(r"\.{2,}", ".", local).strip(".")
    return f"{local}@example.com"


def sample_claim(rng: random.Random, index: int, lob: str, as_of: date) -> Claim:
    line = ref.LINES[lob]
    if line.cms_table:  # a Medicare claim is one CMS record: its own sampler, dates in 2008-2009
        from .cms import sample_cms_claim

        return sample_cms_claim(rng, index, line)
    carrier, claim_pattern, policy_pattern = rng.choice(ref.CARRIERS)

    # Dates: loss inside the policy period, reported promptly, all in the past.
    effective = as_of - timedelta(days=rng.randint(45, 400))
    expiration = effective + timedelta(days=365)
    latest_loss = min(expiration, as_of - timedelta(days=25))
    date_of_loss = effective + timedelta(days=rng.randint(1, (latest_loss - effective).days))
    date_filed = date_of_loss + timedelta(days=rng.randint(0, 20))
    decision_date = min(as_of, date_filed + timedelta(days=rng.randint(3, 30)))

    # Claim serials are a bijection of the index on [0, MAX_CLAIMS), so claim numbers never collide.
    if not 0 <= index < MAX_CLAIMS:
        raise ValueError(f"claim index {index} is outside the serial range [0, {MAX_CLAIMS})")
    year = date_filed.year
    codes = {"y": year, "y2": year % 100, "L": line.code}
    claim_number = claim_pattern.format(**codes, n=(index * 7919) % MAX_CLAIMS + 100_000)
    policy_number = policy_pattern.format(**codes, n=rng.randint(1_000_000, 9_999_999))

    limit = rng.choice(line.limits) * 100
    deductible = rng.choice(line.deductibles) * 100
    coverage = Coverage(
        code=line.coverage_code, name=line.coverage_name, limit_cents=limit, deductible_cents=deductible,
        covered_perils=[p.key for p in line.covered], excluded_perils=[p.key for p in line.excluded],
    )
    policy = Policy(
        number=policy_number, lob=lob, carrier=carrier, agency=rng.choice(ref.AGENCIES),
        effective=effective, expiration=expiration, notice_limit_days=line.notice_limit_days, coverage=coverage,
    )

    insured = _party(rng, line.insured_kind)
    claimant = _party(rng, "person") if line.third_party else insured
    peril = rng.choice(line.covered)
    _, loss_city = _address(rng)
    home_city = _city_state(insured.address)
    while lob == "travel" and loss_city == home_city:  # a trip goes somewhere: never "Greywater to Greywater"
        _, loss_city = _address(rng)
    if lob == "auto":
        street, cross = rng.sample(ref.STREETS, 2)  # two different streets: never "X near X"
        location = f"{street} near {cross}, {loss_city}"
    else:
        location = insured.address
    if lob == "travel":
        location = loss_city

    items = build_items(rng, peril, limit, deductible)
    attachments = build_attachments(rng, line, peril)
    report_number = assign_report_number(rng, attachments, date_of_loss)

    # Drawn in the order the claim's fields were always drawn in, so a seed keeps giving the same claim.
    adjuster = _person(rng)
    description = rng.choice(peril.descriptions)
    if lob == "life":
        location = place_of_death(description, insured.address, index)

    claim = Claim(
        claim_id=f"ICM-{index:06d}", index=index, claim_number=claim_number, lob=lob, policy=policy,
        insured=insured, claimant=claimant, claimant_relationship="third_party" if line.third_party else "insured",
        adjuster=adjuster,
        loss=Loss(peril=peril.key, date_of_loss=date_of_loss, location=location,
                  description=description, authority_report_number=report_number),
        line_items=items, date_filed=date_filed, decision_date=decision_date, attachments=attachments,
        prior_claims_12m=rng.randint(0, 2),
        # Drawn last, so adding a detail never changes the claims an existing config produces.
        details=sample_details(rng, lob, date_of_loss, tuple(i.description for i in items), date_filed),
    )
    # After the details, for the same reason: optional documents add to a claim, never alter it.
    claim.attachments += sample_optional(rng, lob, peril.key)
    return settle(claim)


#: Travel perils that happen during the trip: the traveller has left, and is due back after the loss.
IN_TRIP_PERILS = frozenset({"lost_baggage", "trip_interruption"})
#: Days from the loss to departure that a cancellation's description states.
_STATED_LEAD = (("two days before departure", 2), ("the day before departure", 1))
#: The body part a workers' compensation description names, in the vocabulary of ``ref.BODY_PARTS``.
_BODY_PARTS_NAMED = (("lower back", "lower back"), ("shoulder", "right shoulder"), ("knee", "left knee"),
                     ("wrist", "right wrist"), ("hand", "left hand"), ("neck", "neck"))


def _city_of(location: str) -> str | None:
    """The city of ``"Juniper Place near Alder Street, Ashford Falls, OH"`` or of a street address."""
    parts = [p.strip() for p in location.split(",")]
    return parts[-2] if len(parts) >= 2 else None


def body_part_of(description: str) -> str | None:
    lowered = description.lower()
    return next((part for word, part in _BODY_PARTS_NAMED if word in lowered), None)


def booked_on(claim: Claim) -> date:
    """When a trip was booked and paid: when the policy was bought, unless a defect moved the policy
    to after the loss; a trip is never booked after it went wrong or set off."""
    latest = claim.loss.date_of_loss
    if "departure" in claim.details:
        latest = min(latest, date.fromisoformat(claim.details["departure"]))
    effective = claim.policy.effective
    return effective if effective < latest else latest - timedelta(days=21)


def settle(claim: Claim) -> Claim:
    """Make the facts that follow from others agree with them, after sampling and again after a
    defect changes the loss: the police department of the loss's city, the body part the injury
    names, travel dates in the right order around the loss, a hire date before the injury, the
    loss's year in its report number, and a contents inventory only for lost contents. Draws come
    from the claim's own number, never its stream, so nothing else in the claim moves."""
    if ref.LINES[claim.lob].cms_table:  # a CMS record's facts were sampled consistent: nothing to settle
        return claim
    d, loss = claim.details, claim.loss
    rng = random.Random(f"settle|{claim.claim_number}|{claim.index}")
    city = _city_of(loss.location or "") or _city_of(claim.insured.address)
    if city and "police_department" in d:
        d["police_department"] = f"{city} Police Department"
    if claim.lob == "workers_comp":
        d["body_part"] = body_part_of(loss.description) or d.get("body_part", ref.BODY_PARTS[0])
        hire = date.fromisoformat(d["hire_date"])
        if hire > loss.date_of_loss - timedelta(days=90):
            d["hire_date"] = (loss.date_of_loss - timedelta(days=rng.randint(90, 3650))).isoformat()
    if claim.lob == "travel":
        length = rng.randint(5, 14)
        if loss.peril in IN_TRIP_PERILS:
            departure = loss.date_of_loss - timedelta(days=rng.randint(1, length - 1))
        else:
            lead = next((n for phrase, n in _STATED_LEAD if phrase in loss.description), rng.randint(1, 10))
            departure = loss.date_of_loss + timedelta(days=lead)
        d["departure"], d["return"] = departure.isoformat(), (departure + timedelta(days=length)).isoformat()
    if claim.lob in ("health_professional", "health_institutional"):
        _settle_health(claim, rng)
    number = loss.authority_report_number
    if number and number.split("-")[1] != str(loss.date_of_loss.year):
        prefix, _, serial = number.split("-")
        loss.authority_report_number = f"{prefix}-{loss.date_of_loss.year}-{serial}"
        for a in claim.attachments:
            if a.reference == number:
                a.reference = loss.authority_report_number
    if not any(is_contents(i.description) for i in claim.line_items):
        claim.attachments = [a for a in claim.attachments if a.required or a.kind != "contents_inventory"]
    return claim


def _settle_health(claim: Claim, rng: random.Random) -> None:
    """One service code per line item, from the pool for that item (a defect adds, replaces or drops
    items), and a stay that follows the peril, starts on the loss and ends on or before the day the
    claim was filed."""
    d, held = claim.details, claim.details["service_codes"].split(",")
    codes = [held[n] if n < len(held) and held[n] in medical.CODES_FOR_ITEM[item.description]
             else rng.choice(medical.CODES_FOR_ITEM[item.description])
             for n, item in enumerate(claim.line_items)]
    d["service_codes"] = ",".join(codes)
    if "admission" in d:
        start = claim.loss.date_of_loss
        end = start + timedelta(days=min(health_stay(claim, rng), max(0, (claim.date_filed - start).days)))
        d["admission"], d["discharge"] = start.isoformat(), end.isoformat()


_NIGHT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
#: Perils whose patient goes home the day of the procedure.
_SAME_DAY_PERILS = frozenset({"outpatient_surgery", "cosmetic_surgery"})


def health_stay(claim: Claim, rng: random.Random) -> int:
    """Nights in hospital: none for outpatient and cosmetic surgery, the nights the description states
    for an inpatient admission, and a short drawn stay when it states none."""
    if claim.loss.peril in _SAME_DAY_PERILS:
        return 0
    stated = re.search(r"\b(" + "|".join(_NIGHT_WORDS) + r") nights\b", claim.loss.description)
    return _NIGHT_WORDS[stated.group(1)] if stated else rng.randint(1, 6)


def is_contents(description: str) -> bool:
    lowered = description.lower()
    return "content" in lowered or "stolen" in lowered


def optional_kinds(lob: str, peril: str) -> list[tuple[str, float]]:
    return [(kind, chance) for kind, chance, perils in ref.OPTIONAL_DOCUMENTS.get(lob, ())
            if perils is None or peril in perils]


def sample_optional(rng: random.Random, lob: str, peril: str) -> list[Attachment]:
    """Supporting documents the claimant chose to send. One draw per line option, in a fixed order,
    so the peril never shifts a later draw."""
    allowed = dict(optional_kinds(lob, peril))
    drawn = [(kind, rng.random() < chance) for kind, chance, _ in ref.OPTIONAL_DOCUMENTS.get(lob, ())]
    return [Attachment(kind=kind, required=False) for kind, sent in drawn if sent and kind in allowed]


def sample_details(rng: random.Random, lob: str, date_of_loss: date, items: tuple[str, ...] = (),
                   date_filed: date | None = None) -> dict[str, str]:
    """Line-specific facts and the third parties behind each attachment (Layer B)."""
    make, models = rng.choice(ref.VEHICLE_MAKES)
    city, _, _ = rng.choice(ref.CITIES)
    details = {
        "officer": f"Officer {_person(rng)}",
        "police_department": f"{city} Police Department",
        "repair_shop": rng.choice(ref.REPAIR_SHOPS),
        "contractor": rng.choice(ref.CONTRACTORS),
        "medical_provider": rng.choice(ref.MEDICAL_PROVIDERS),
        "vendor": rng.choice(ref.VENDORS),
        "estimate_number": f"EST-{rng.randint(100000, 999999)}",
        "invoice_number": f"INV-{rng.randint(10000, 99999)}",
        "provider_account": f"PA-{rng.randint(1000000, 9999999)}",
    }
    if lob == "auto":
        details["vehicle"] = f"{rng.randint(date_of_loss.year - 12, date_of_loss.year)} {make} {rng.choice(models)}"
    elif lob == "workers_comp":
        details["job_title"] = rng.choice(ref.JOB_TITLES)
        details["body_part"] = rng.choice(ref.BODY_PARTS)
        details["weekly_wage"] = f"${rng.randint(520, 1650)}.00"
        details["hire_date"] = (date_of_loss - timedelta(days=rng.randint(90, 3650))).isoformat()
    elif lob == "life":
        details["relationship"] = rng.choice(ref.RELATIONSHIPS)
        details["date_of_birth"] = (date_of_loss - timedelta(days=rng.randint(30 * 365, 80 * 365))).isoformat()
    elif lob == "travel":
        details["departure"] = (date_of_loss + timedelta(days=rng.randint(0, 3))).isoformat()
        details["return"] = (date_of_loss + timedelta(days=rng.randint(5, 14))).isoformat()
    elif lob in ("health_professional", "health_institutional"):
        # Health-only draws, after every draw an older line makes, so no existing claim moves.
        details["rendering_npi"] = medical.npi(rng)
        details["diagnosis_codes"] = ",".join(rng.sample(medical.ICD10, k=rng.randint(1, 4)))
        details["service_codes"] = ",".join(rng.choice(medical.CODES_FOR_ITEM[i]) for i in items)
        if lob == "health_institutional":
            details["attending_npi"] = medical.npi(rng)
            # The facility is the hospital that bills the stay, the provider on the itemised bill.
            details["medical_provider"] = details["facility"] = rng.choice(ref.HOSPITALS)
            # The stay follows the peril and its description; ``settle`` sets the discharge.
            details["admission"] = details["discharge"] = date_of_loss.isoformat()
    return details


def _city_state(address: str) -> str:
    """``"412 Elm Court, Greywater, WA 98123"`` -> ``"Greywater, WA"`` (the form ``_address`` gives a city in)."""
    _, city, state_zip = (p.strip() for p in address.rsplit(",", 2))
    return f"{city}, {state_zip.split()[0]}"


def place_of_death(description: str, home: str, index: int) -> str:
    """Where a life claim's insured died, as its circumstances tell it: at home, in a hospital, in the
    street, on a lake or at an airfield, in the insured's home town. No draw from the claim's stream, so
    the rest of the claim is the one the seed always gave."""
    city_state = _city_state(home)
    city = city_state.split(",")[0]
    text = description.lower()
    if "in hospital" in text:
        return f"{city} Memorial Hospital, {city_state}"
    if "crossing a street" in text:
        street, cross = ref.STREETS[index % len(ref.STREETS)], ref.STREETS[(index + 1) % len(ref.STREETS)]
        return f"{street} near {cross}, {city_state}"
    if "on a lake" in text:
        return f"Lake {city} public boat launch, {city_state}"
    if "aircraft" in text:
        return f"{city} Municipal Airfield, {city_state}"
    return home


def build_items(rng: random.Random, peril: ref.Peril, limit: int, deductible: int) -> list[LineItem]:
    """Line items for a peril, kept above the deductible and below 85% of the limit."""
    chosen = rng.sample(peril.items, k=rng.randint(max(1, len(peril.items) - 1), len(peril.items)))
    if "contents_inventory" in peril.extra_documents:  # an inventory is asked for: it lists the contents
        chosen += [item for item in peril.items if is_contents(item[0]) and item not in chosen]
    items = [LineItem(description=d, amount_cents=rng.randint(lo * 100, hi * 100)) for d, lo, hi in chosen]
    total = sum(i.amount_cents for i in items)
    ceiling = int(limit * 0.85)
    floor = deductible + 20000
    if total > ceiling:
        items = _rescale(items, ceiling)
    elif total < floor:
        items = _rescale(items, floor + rng.randint(0, 50000))
    return items


def _rescale(items: list[LineItem], target: int) -> list[LineItem]:
    total = sum(i.amount_cents for i in items)
    scaled = [max(100, i.amount_cents * target // total) for i in items]
    scaled[0] += target - sum(scaled)  # exact total; rounding goes to the first item
    return [LineItem(description=i.description, amount_cents=a, covered=i.covered) for i, a in zip(items, scaled)]


def build_attachments(rng: random.Random, line: ref.Line, peril: ref.Peril) -> list[Attachment]:
    kinds = list(dict.fromkeys((*line.base_documents, *peril.extra_documents)))
    return [Attachment(kind=k, required=True) for k in kinds]


AUTHORITY_REPORTS = ("police_report", "fire_report")


def assign_report_number(rng: random.Random, attachments: list[Attachment], date_of_loss: date) -> str | None:
    """Number the authority report among ``attachments``, if there is one, and return it."""
    if not any(a.kind in AUTHORITY_REPORTS for a in attachments):
        return None
    number = f"{rng.choice(('PR', 'IR', 'CAD'))}-{date_of_loss.year}-{rng.randint(10000, 99999)}"
    for a in attachments:
        if a.kind in AUTHORITY_REPORTS:
            a.reference = number
    return number
