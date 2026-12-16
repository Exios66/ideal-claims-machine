from datetime import date

import pytest
from icm.config import GenConfig

AS_OF = date(2026, 12, 1)
#: The six claim-file lines built before stack 21. The newer lines opt in by name.
LOBS = ("auto", "property", "liability", "workers_comp", "life", "travel")


@pytest.fixture
def cfg() -> GenConfig:
    return GenConfig(n_claims=90, seed=11, lob_weights={lob: 1.0 for lob in LOBS})
