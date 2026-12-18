"""Seeded random streams.

Every claim draws from its own stream, derived from the dataset seed and the
claim index. Claim 17 is therefore the same claim whether the run makes 20
claims or 20,000, and adding a later stage never shifts an earlier one.
"""

from __future__ import annotations

import hashlib
import random


def substream(seed: int, *keys: object) -> random.Random:
    """A random stream that depends only on ``seed`` and ``keys``."""
    material = "|".join([str(seed), *map(str, keys)]).encode("utf-8")
    return random.Random(int.from_bytes(hashlib.sha256(material).digest()[:8], "big"))
