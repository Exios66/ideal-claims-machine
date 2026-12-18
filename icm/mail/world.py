"""The people and businesses non-claim mail comes from and goes to. Every vendor, brand and
publisher is invented, every web or mail domain is a reserved ``.example`` name (RFC 2606), and
no layout imitates a real organization's (spec section 12)."""

from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass

from ..world import reference as ref
from ..world.sampler import _AREA_CODES, _address, _person

VENDOR_STEMS = ("Copperline", "Bramblewood", "Northgate", "Saltgrass", "Ironleaf", "Larkmoor", "Quillfield",
                "Tidewell", "Ashgrove", "Kestrel Bay", "Mosshollow", "Pinecrest Ridge")
VENDOR_TRADES = ("Plumbing Supply", "Office Products", "Janitorial Services", "Electric Cooperative",
                 "Water Authority", "Courier Services", "IT Solutions", "Printing Co.", "Landscape Services",
                 "Security Systems")
BRANDS = ("Lumenwave Outlet", "Peakline Rewards", "Brightpath Travel Club", "Silverleaf Home Goods",
          "Orchard Lane Wines", "Velvetroad Fashion")
PUBLISHERS = ("Regional Business Review", "Harborside Chamber of Commerce", "Riverbend Neighborhood Council",
              "Mill District Merchants Association")
#: Utilities bill monthly; the rest invoice for work or goods.
UTILITY_TRADES = ("Electric Cooperative", "Water Authority")


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


@dataclass(frozen=True)
class Org:
    name: str
    address: str
    phone: str
    domain: str


def _phone(rng: random.Random) -> str:
    """A number in the range reserved for fiction (555-0100 to 555-0199): never one a reader can dial."""
    return f"({rng.choice(_AREA_CODES)}) 555-01{rng.randint(0, 99):02d}"


def org(rng: random.Random, name: str) -> Org:
    address, _ = _address(rng)
    return Org(name, address, _phone(rng), f"{slug(name)}.example")


def vendor(rng: random.Random, utility: bool = False) -> Org:
    trades = UTILITY_TRADES if utility else tuple(t for t in VENDOR_TRADES if t not in UTILITY_TRADES)
    return org(rng, f"{rng.choice(VENDOR_STEMS)} {rng.choice(trades)}")


def addressee(rng: random.Random) -> tuple[str, str]:
    """Who the mail is addressed to, and where: a business or a person."""
    name = rng.choice(ref.BUSINESSES) if rng.random() < 0.6 else _person(rng)
    address, _ = _address(rng)
    return name, address


def address(rng: random.Random) -> str:
    return _address(rng)[0]


def org_address(name: str) -> str:
    """The one address ``name`` prints on its letterhead, wherever and however often it writes.

    Drawn from the name alone, so every letter, demand and notice from one organization, in one thread
    or in different ones, carries the same address."""
    return _address(random.Random(int.from_bytes(hashlib.sha256(name.encode("utf-8")).digest()[:8], "big")))[0]


def person(rng: random.Random) -> str:
    return _person(rng)
