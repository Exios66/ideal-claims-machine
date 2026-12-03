from datetime import date

import pytest

from icm.config import GenConfig

AS_OF = date(2026, 12, 1)
LOBS = ("auto", "property", "liability")


@pytest.fixture
def cfg() -> GenConfig:
    return GenConfig(n_claims=90, seed=11)
