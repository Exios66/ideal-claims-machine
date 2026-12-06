"""Perfect-answer test against the mailroom's own scorer.

Feeding the ground truth back as the prediction must score 1.0 on every
scored field; otherwise we are emitting labels the scorer cannot credit.

Needs a checkout of ``llm-dojo-scoring`` (the copy vendored in
local-mailroom-sandbox works). Point ``ICM_DOJO_SCORING_SRC`` at its ``src``
directory; the test is skipped when it is not available.
"""

import os
import sys
from pathlib import Path

import pytest

from icm.config import GenConfig
from icm.generate import generate
from icm.schema import contract

DEFAULT = "/home/user/exios66/local-mailroom-sandbox/vendor/llm-dojo-scoring/src"
SRC = Path(os.environ.get("ICM_DOJO_SCORING_SRC", DEFAULT))

pytestmark = pytest.mark.skipif(not (SRC / "llm_dojo_scoring").is_dir(), reason="llm-dojo-scoring checkout not available")


@pytest.fixture(scope="module")
def dojo():
    sys.path.insert(0, str(SRC))
    try:
        from llm_dojo_scoring.schemas import doc_classes, intents, scored_enums  # noqa: F401
        from llm_dojo_scoring.scoring import field_scoring
    except ImportError as err:  # a scorer dependency is missing in this environment
        pytest.skip(f"llm-dojo-scoring not importable: {err}")
    yield {"doc_classes": doc_classes, "intents": intents, "field_scoring": field_scoring}
    sys.path.remove(str(SRC))


def test_contract_matches_the_scorer(dojo):
    assert dojo["doc_classes"].field_types(contract.DOC_TYPE) == contract.FIELD_TYPES


def test_ground_truth_scores_perfectly_against_itself(dojo):
    score = dojo["field_scoring"].score_extraction
    scored_fields = set()
    for gen in generate(GenConfig(n_claims=120, seed=5)):
        for doc in gen.documents:
            truth = {name: label.value for name, label in doc.fields.items()}
            result = score(contract.DOC_TYPE, dict(contract.FIELD_TYPES), dict(truth), dict(truth), doc.doc_text)
            assert result.overall_score == 1.0, (doc.doc_kind, gen.claim.claim_id, result.field_scores)
            scored_fields |= set(result.field_scores)
    assert {"claim_number", "date_of_loss", "claimed_amount", "coverage_determination", "denial_reasons"} <= scored_fields
