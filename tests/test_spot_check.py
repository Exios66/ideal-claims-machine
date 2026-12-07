"""What a reading of the rendered balance set found, held as rules over a whole generated set:
a trip goes somewhere, an airline issues its itinerary, a place of death matches how the insured
died, no mail address holds two dots in a row, an organization prints one letterhead address, and
no name that ends in a full stop gets a second one."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

import pytest
from icm import splits
from icm.config import CorrespondenceMailConfig, GenConfig
from icm.export.mailroom import write_dataset
from icm.world import reference as ref
from icm.world.sampler import place_of_death

CFG = GenConfig(n_claims=160, seed=20261207, lob_weights={"travel": 1.0, "life": 1.0, "liability": 1.0},
                defect_rate=0.6, correspondence_mail=CorrespondenceMailConfig(n_matters=220),
                splits=splits.SplitConfig(split_id="icm-test"))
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
