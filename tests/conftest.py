from datetime import date

import pytest

from icm.config import GenConfig
from icm.world.reference import LINES

AS_OF = date(2026, 12, 1)
#: Every line the generator builds.
LOBS = tuple(LINES)


@pytest.fixture
def cfg() -> GenConfig:
    return GenConfig(n_claims=90, seed=11, lob_weights={lob: 1.0 for lob in LOBS})
