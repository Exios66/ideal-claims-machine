"""Stack 20: the correspondence class labels content_topic and sentiment_label, and dojo scores neither."""

from __future__ import annotations

from icm.classes.registry import CORRESPONDENCE, INSURANCE_CLAIM, OTHER, SENTIMENTS, TOPICS


def test_correspondence_labels_topic_and_sentiment_but_scores_eleven():
    assert len(CORRESPONDENCE.field_types) == 13
    assert set(CORRESPONDENCE.field_types) - CORRESPONDENCE.scored == {"content_topic", "sentiment_label"}
    assert CORRESPONDENCE.vocabularies["content_topic"] == TOPICS and len(TOPICS) == 11
    assert CORRESPONDENCE.vocabularies["sentiment_label"] == SENTIMENTS == ("neutral", "positive", "negative")


def test_other_classes_score_every_field():
    assert INSURANCE_CLAIM.scored == set(INSURANCE_CLAIM.field_types)
    assert OTHER.scored == set(OTHER.field_types)
