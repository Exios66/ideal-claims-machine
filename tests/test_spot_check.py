"""What a reading of the rendered balance set found, held as rules over a whole generated set:
a trip goes somewhere, an airline issues its itinerary, a place of death matches how the insured
died, no mail address holds two dots in a row, an organization prints one letterhead address, and
no name that ends in a full stop gets a second one."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

import pytest
from icm import splits
from icm.config import CorrespondenceMailConfig, GenConfig, OtherMailConfig
from icm.export.mailroom import write_dataset
from icm.world import reference as ref
from icm.world.sampler import IN_TRIP_PERILS, place_of_death

CFG = GenConfig(n_claims=160, seed=20261207, lob_weights={"travel": 1.0, "life": 1.0, "liability": 1.0},
                defect_rate=0.6, correspondence_mail=CorrespondenceMailConfig(n_matters=220),
                splits=splits.SplitConfig(split_id="icm-test"))
#: Every line, many defects (late notice moves the loss; an excluded peril changes it) and the other bin.
WIDE = GenConfig(n_claims=360, seed=20261208, lob_weights={k: 1.0 for k in ("auto", "property", "liability",
                                                                          "workers_comp", "life", "travel")},
                 defect_rate=0.7, other_mail=OtherMailConfig(n_matters=80),
                 correspondence_mail=CorrespondenceMailConfig(n_matters=40))
AIRLINES = ("Gatewood Air", "Northstar Regional", "Pellucid Airways")


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture(scope="module")
def docs(tmp_path_factory) -> list[tuple[dict, dict]]:
    out = tmp_path_factory.mktemp("spot")
    write_dataset(CFG, out)
    ext = {r["filename"]: r for r in _read(out / "extended.jsonl")}
    return [(row, ext[row["filename"]]) for row in _read(out / "default.jsonl")]


def _of_kind(docs, kind: str) -> list[str]:
    return [row["doc_text"] for row, e in docs if e.get("doc_kind") == kind]


def test_every_trip_leaves_home_and_an_airline_issues_the_itinerary(docs):
    itineraries = _of_kind(docs, "travel_itinerary")
    assert itineraries
    for text in itineraries:
        assert text.splitlines()[0] in AIRLINES
        for origin, destination in re.findall(r"^\s*- \S+\s+.*?\d+\s+(.+?) to (.+)$", text, re.MULTILINE):
            assert origin.split(",")[0].strip() != destination.split(",")[0].strip(), text


def test_the_place_of_death_matches_how_the_insured_died(docs):
    certificates = _of_kind(docs, "death_certificate")
    assert certificates
    seen = set()
    for text in certificates:
        place = re.search(r"^Place of Death: (.+)$", text, re.MULTILINE).group(1)
        circumstances = text.split("Circumstances:", 1)[1].lower()
        if "in hospital" in circumstances:
            assert "Hospital" in place, text
            seen.add("hospital")
        elif "crossing a street" in circumstances:
            assert " near " in place, text
            seen.add("street")
        elif "on a lake" in circumstances:
            assert place.startswith("Lake "), text
            seen.add("lake")
        elif "aircraft" in circumstances:
            assert "Airfield" in place, text
            seen.add("airfield")
        else:
            assert re.match(r"\d+ ", place), text  # at home: the insured's street address
            seen.add("home")
    assert {"hospital", "home"} <= seen


def test_each_life_circumstance_has_its_place():
    home = "412 Elm Court, Greywater, WA 98123"
    for peril in (*ref.LIFE.covered, *ref.LIFE.excluded):
        for description in peril.descriptions:
            place = place_of_death(description, home, 3)
            assert place.endswith("Greywater, WA") or place == home, (description, place)


def test_no_mail_address_holds_two_dots_in_a_row(docs):
    for row, _ in docs:
        for address in re.findall(r"[\w.+-]+@[\w.-]+", row["doc_text"]):
            assert ".." not in address and not address.split("@")[0].startswith("."), address


def test_an_organization_prints_one_letterhead_address(docs):
    addresses: dict[str, set[str]] = defaultdict(set)
    for row, e in docs:
        if e.get("doc_class") != "correspondence":
            continue
        lines = row["doc_text"].splitlines()
        if len(lines) > 1 and re.match(r"\d+ .+, .+, [A-Z]{2} \d{5}$", lines[1].strip()):
            addresses[lines[0].strip()].add(lines[1].strip())
    assert len(addresses) > 5
    assert {org: sorted(a) for org, a in addresses.items() if len(a) > 1} == {}


def test_a_name_ending_in_a_full_stop_gets_no_second_one(docs):
    for row, e in docs:
        if e.get("doc_kind") == "blank_or_illegible":  # a scribble of random punctuation, dots and all
            continue
        assert not re.search(r"[^.]\.\.(?!\.)", row["doc_text"]), row["filename"]


# --- what the repository-wide review found: facts that contradict each other in a claim file ------


@pytest.fixture(scope="module")
def wide(tmp_path_factory) -> tuple[list[dict], dict[str, dict], list[tuple[dict, dict]]]:
    out = tmp_path_factory.mktemp("wide")
    write_dataset(WIDE, out)
    claims = [r["claim"] for r in _read(out / "claims.jsonl")]
    ext = {r["filename"]: r for r in _read(out / "extended.jsonl")}
    docs = [(row, ext[row["filename"]]) for row in _read(out / "default.jsonl")]
    by_claim: dict[str, dict] = defaultdict(dict)
    for row, e in docs:
        if e.get("claim_id", "").startswith("ICM-"):
            by_claim[e["claim_id"]][e["doc_kind"]] = row["doc_text"]
    return claims, by_claim, docs


def test_every_printed_phone_number_is_reserved_for_fiction(wide):
    _, _, docs = wide
    phones = [p for row, _ in docs for p in re.findall(r"\(\d{3}\) \d{3}-\d{4}", row["doc_text"])]
    assert len(phones) > 100
    assert [p for p in phones if not re.search(r" 555-01\d\d$", p)] == []


def test_the_police_department_is_the_loss_citys(wide):
    claims, by_claim, _ = wide
    reports = 0
    for claim in claims:
        text = by_claim[claim["claim_id"]].get("police_report")
        if text is None:
            continue
        reports += 1
        department = text.splitlines()[0].removesuffix(" Police Department")
        assert f", {department}, " in f", {claim['loss']['location']}, ", (department, claim["loss"]["location"])
    assert reports > 20


def test_the_injured_body_part_is_the_one_the_injury_names(wide):
    claims, by_claim, _ = wide
    named = 0
    for claim in (c for c in claims if c["lob"] == "workers_comp"):
        part = claim["details"]["body_part"]
        word = part.split()[-1]
        if any(w in claim["loss"]["description"].lower() for w in ("back", "shoulder", "knee", "wrist", "hand")):
            named += 1
            assert word in claim["loss"]["description"].lower(), (part, claim["loss"]["description"])
        report = by_claim[claim["claim_id"]].get("physician_report")
        if report:
            assert part in report.lower(), (part, report)
    assert named > 10


def test_a_trip_surrounds_its_loss_and_was_booked_before_it(wide):
    claims, by_claim, _ = wide
    seen = set()
    for claim in (c for c in claims if c["lob"] == "travel"):
        loss = date.fromisoformat(claim["loss"]["date_of_loss"])
        out, back = (date.fromisoformat(claim["details"][k]) for k in ("departure", "return"))
        if claim["loss"]["peril"] in IN_TRIP_PERILS:
            assert out < loss < back, claim["claim_id"]
            seen.add("in trip")
        else:
            assert loss < out < back, claim["claim_id"]
            seen.add("before")
        itinerary = by_claim[claim["claim_id"]].get("travel_itinerary")
        if itinerary:
            booked = date.fromisoformat(re.search(r"Booked On: (\S+)", itinerary).group(1))
            assert booked < min(loss, out), claim["claim_id"]
    assert seen == {"in trip", "before"}


def test_a_report_number_carries_the_year_of_the_loss(wide):
    claims, _, _ = wide
    numbered = [c for c in claims if c["loss"]["authority_report_number"]]
    assert len(numbered) > 20
    for claim in numbered:
        assert claim["loss"]["authority_report_number"].split("-")[1] == claim["loss"]["date_of_loss"][:4]
        for a in claim["attachments"]:
            if a.get("reference") and a["kind"] in ("police_report", "fire_report"):
                assert a["reference"] == claim["loss"]["authority_report_number"]


def test_a_death_is_registered_before_its_claim_is_filed(wide):
    claims, by_claim, _ = wide
    certificates = 0
    for claim in (c for c in claims if c["lob"] == "life"):
        text = by_claim[claim["claim_id"]].get("death_certificate")
        if text:
            certificates += 1
            registered = re.search(r"Date Registered: (\S+)", text).group(1)
            assert claim["loss"]["date_of_loss"] <= registered <= claim["date_filed"], claim["claim_id"]
    assert certificates > 10


def test_an_inventory_lists_only_lost_contents(wide):
    claims, by_claim, _ = wide
    inventories = 0
    for claim in claims:
        text = by_claim[claim["claim_id"]].get("contents_inventory")
        if text is None:
            continue
        inventories += 1
        articles = text.split("Articles:", 1)[1]
        assert re.search(r"\$[\d,]+\.\d\d", articles), claim["claim_id"]  # at least one article, valued
        assert any(w in i["description"].lower() for i in claim["line_items"] for w in ("content", "stolen"))
    assert inventories > 5


def test_a_suicide_description_states_no_period_the_dates_contradict():
    from icm.world import reference as ref

    for peril in ref.LIFE.excluded:
        for description in peril.descriptions:
            assert "months after" not in description
