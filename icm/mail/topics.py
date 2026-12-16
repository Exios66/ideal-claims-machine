"""Topic and tone of correspondence (stack 20): each document's ``content_topic`` and
``sentiment_label``, labelled by construction.

- **Tone.** A thread document's tone is drawn before its template runs, from the tones the
  document allows (``tones_for``), and printed as one sentence from ``TONE_LINES`` right after
  the body line. A neutral document prints no tone sentence. Courtesy notes (subclass
  ``other``) carry their tone in their body, so their template decides: a thank-you is
  positive, a condolence note negative, an out-of-office reply neutral.
- **Topic.** Fixed by what the document is about (``topic_of``), never drawn on its own. Every
  topic comes with a *cue*, a phrase the document prints that states it; the cue is the label's
  evidence.
- **Subject areas.** Single memos and notices draw what they are about (``SUBJECT_AREAS``) from a
  stream of their own, so the energy, IT and regulatory topics occur.
"""

from __future__ import annotations

import random

from ..classes.registry import SENTIMENTS, TOPICS

TONE_LINES: dict[str, tuple[str, ...]] = {
    "positive": ("We appreciate your help with this.", "Thank you for your continued partnership.",
                 "We are pleased with the progress so far."),
    "negative": ("We are disappointed by how this has been handled.", "This delay has caused us real difficulty.",
                 "We are concerned that this has not been resolved."),
}

SUBJECT_AREAS: dict[str, tuple[str, ...]] = {
    "single_memo": ("finance_earnings", "energy_market", "it_systems"),
    "single_notice": ("general_business", "it_systems", "energy_market", "regulatory"),
}
#: The phrase each subject area's document prints, by subclass and area.
AREA_CUES = {
    ("memo", "finance_earnings"): "purchasing",
    ("memo", "energy_market"): "natural gas supply contract",
    ("memo", "it_systems"): "new email system",
    ("notice", "general_business"): "building maintenance",
    ("notice", "it_systems"): "network outage",
    ("notice", "energy_market"): "electricity rate",
    ("notice", "regulatory"): "fire safety inspection",
}

POLICY_TOPICS = {"remote work policy": "hr_personnel", "travel and expense policy": "travel_logistics",
                 "building access policy": "general_business", "records retention policy": "regulatory"}

#: The courtesy kinds: tone, topic, and the body sentence a typed or handwritten note prints
#: (``None``: the body's own words vary), with the cue each prints.
COURTESY = {
    "thanks": {"tone": "positive", "topic": "general_business",
               "typed": "Thank you for your hospitality during our visit last week. The whole team appreciated it.",
               "hand": "It was so good of you to host us. We all had a wonderful time.",
               "cue_typed": "hospitality", "cue_hand": "host us"},
    "condolence": {"tone": "negative", "topic": "hr_personnel",
                   "typed": "All of us were saddened to hear of your loss. Our thoughts are with you.",
                   "hand": "We are so sorry for your loss. You are in our thoughts.",
                   "cue_typed": "loss", "cue_hand": "loss"},
    "out_of_office": {"tone": "neutral", "topic": "scheduling", "typed": None, "hand": None,
                      "cue_typed": "out of the office", "cue_hand": "out of the office"},
}

assert set(TONE_LINES) == {"positive", "negative"} and len(TOPICS) == 11 and "neutral" in SENTIMENTS


def tones_for(scenario: str, subclass: str) -> tuple[str, ...] | None:
    """The tones a document allows, or ``None`` for ``other``, whose template decides."""
    if subclass == "other":
        return None
    if scenario == "vendor_dispute" or subclass in ("demand", "attorney_demand"):
        return ("negative",)
    if subclass == "press_release" or (subclass == "email" and scenario in ("kickoff", "launch")):
        return ("positive", "neutral")
    return ("neutral", "positive", "negative")


def draw_tone(scenario: str, subclass: str, rng: random.Random) -> dict[str, str]:
    """The thread facts for a document's tone: ``tone`` and, unless neutral, ``tone_sentence``."""
    tones = tones_for(scenario, subclass)
    if tones is None:
        return {}
    tone = rng.choice(tones)
    return {"tone": tone} | ({"tone_sentence": rng.choice(TONE_LINES[tone])} if tone != "neutral" else {})


def courtesy_tone(kind: str, handwritten: bool) -> tuple[str, str | None]:
    """A courtesy note's tone and the body sentence that is its evidence (``None`` if neutral)."""
    c = COURTESY[kind]
    return c["tone"], (c["hand" if handwritten else "typed"] if c["tone"] != "neutral" else None)


def evidence(cue: str, sentence: str | None) -> dict:
    """A label's evidence as the extended row carries it: the topic's cue and the tone sentence."""
    return {"content_topic": {"cue": cue}, "sentiment_label": {"sentence": sentence}}


def topic_of(scenario: str, subclass: str, variant: str, facts: dict, doc_text: str) -> tuple[str, str]:
    """The document's topic and the cue it prints for it. ``variant`` is the layout it was written
    in (``forwarded_email``, ``handwritten_letter``, ``notecard``, ``memo_reply``, ...); ``facts``
    are the thread's (``policy``, ``project``, ``area``) and, for ``other``, the courtesy ``kind``."""
    from . import handwritten  # imported here: handwritten imports this module

    hand = variant in handwritten.VARIANTS.values()
    topic, cue = _topic(scenario, subclass, hand, facts)
    assert cue in doc_text, (scenario, subclass, variant, cue)
    return topic, cue


def _topic(scenario: str, subclass: str, hand: bool, facts: dict) -> tuple[str, str]:
    if subclass == "other":
        c = COURTESY[facts["kind"]]
        return c["topic"], c["cue_hand" if hand else "cue_typed"]
    if subclass == "attorney_demand":
        return "legal_contracts", "file suit"
    if subclass == "demand":
        if not hand:
            return "finance_earnings", "Demand for payment"
        return "finance_earnings", "I paid" if scenario == "vendor_dispute" else "owed on"
    if subclass == "press_release":
        return "announcements", "today announced"
    if subclass == "meeting_request":
        return "scheduling", "kickoff meeting" if scenario == "kickoff" else "MEETING REQUEST"
    if subclass == "email":
        if scenario == "vendor_dispute":
            return "general_business", "has not arrived"
        if scenario == "launch":
            return "marketing_clients", "press release"
        return "scheduling", "Book the follow-up review"
    if subclass == "letter":
        if scenario == "vendor_dispute":
            return ("general_business", "still have not") if hand else ("legal_contracts", "do not match the order")
        return ("scheduling", "visit") if hand else ("legal_contracts", "service agreement")
    if scenario == "policy_change":
        return POLICY_TOPICS[facts["policy"]], facts["policy"]
    if subclass == "memo":
        if scenario == "kickoff":
            return "general_business", f"Project {facts['project']}"
        if hand:
            # A handwritten reply in a single memo's slot is about the order it names.
            return "finance_earnings", "order"
        area = facts.get("area", "finance_earnings")
        return area, AREA_CUES[("memo", area)]
    area = facts.get("area", "general_business")
    return area, AREA_CUES[("notice", area)]
