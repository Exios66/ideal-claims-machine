"""Topic and tone of correspondence (stack 20): each document's ``content_topic`` and
``sentiment_label``, labelled by construction.

- **Tone.** A thread document's tone is drawn before its template runs, from the tones the
  document allows (``tones_for``), and printed as one sentence from ``TONE_LINES`` (keyed by the document's context, ``context_of``) right after
  the body line. A neutral document prints no tone sentence. Courtesy notes (subclass
  ``other``) carry their tone in their body, so their template decides: a thank-you is
  positive, a condolence note negative, an out-of-office reply neutral.
- **Topic.** Fixed by what the document is about (``topic_of``), never drawn on its own. Every
  topic comes with a *cue*, a phrase the document prints that states it; the cue is the label's
  evidence.
- **Subject areas.** Single memos, notices and press releases draw what they are about (``SUBJECT_AREAS``) from a
  stream of their own, so the energy, IT and regulatory topics occur.
"""

from __future__ import annotations

import random

from ..classes.registry import SENTIMENTS, TOPICS

#: The kickoff projects' names (``correspondence.PROJECTS``), the audit's pattern for the ``Project X`` cue.
PROJECT_NAMES = ("Larkspur", "Meridian", "Bluefin", "Harbor Light", "Cedar Ridge", "Northstar")

#: The tone sentences, by the context of the document that prints them and the tone. A context is
#: what the document's body is about (``context_of``), so a sentence reads naturally after any body
#: of its context: the delay and disappointment wording lives only in ``dispute``.
TONE_LINES: dict[tuple[str, str], tuple[str, ...]] = {
    ("dispute", "negative"): ("We are disappointed by how this has been handled.",
                              "This delay has caused us real difficulty.",
                              "We are concerned that this has not been resolved."),
    ("project", "positive"): ("We are pleased with the progress so far.",
                              "Thank you all for the effort that has gone into this.",
                              "We are confident in the plan."),
    ("announcement", "positive"): ("We are proud of what our team has achieved.",
                                   "We are excited about what this means for our customers."),
    ("general", "positive"): ("We appreciate your cooperation.", "Thank you for your continued support.",
                              "We are grateful for your attention to this."),
    ("general", "negative"): ("We regret any inconvenience this may cause.",
                              "We recognize this may not be welcome news.",
                              "We are sorry for any difficulty this creates."),
}

SUBJECT_AREAS: dict[str, tuple[str, ...]] = {
    "single_memo": ("finance_earnings", "energy_market", "it_systems"),
    "single_notice": ("general_business", "it_systems", "energy_market", "regulatory"),
    "single_press": ("marketing_clients", "announcements"),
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
    ("press_release", "marketing_clients"): "available to customers",
    ("press_release", "announcements"): "opening a new office",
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

assert {t for _, t in TONE_LINES} == {"positive", "negative"} and len(TOPICS) == 11 and "neutral" in SENTIMENTS


def context_of(scenario: str, subclass: str) -> str:
    """The context whose tone lines a document may print: ``dispute`` (a vendor dispute's documents
    and every demand), ``announcement`` (a press release), ``project`` (the kickoff and launch
    memos, meeting requests and emails) or ``general`` (everything else)."""
    if scenario == "vendor_dispute" or subclass in ("demand", "attorney_demand"):
        return "dispute"
    if subclass == "press_release":
        return "announcement"
    return "project" if scenario in ("kickoff", "launch") else "general"


def tones_for(scenario: str, subclass: str, hand: bool = False) -> tuple[str, ...] | None:
    """The tones a document allows, or ``None`` for ``other``, whose template decides. ``hand`` is
    whether it is written by hand: the handwritten visit letter opens by thanking, so it is positive."""
    if subclass == "other":
        return None
    context = context_of(scenario, subclass)
    if context == "dispute":
        return ("negative",)
    if scenario == "kickoff" and subclass == "email":
        return ("positive",)  # it opens "Thanks for joining the kickoff"
    if context in ("project", "announcement") or subclass == "meeting_request":
        return ("positive", "neutral")  # a regret or an apology reads oddly after an invitation
    if hand and subclass == "letter":
        return ("positive",)
    return ("neutral", "positive", "negative")


def draw_tone(scenario: str, subclass: str, rng: random.Random, hand: bool = False) -> dict[str, str]:
    """The thread facts for a document's tone: ``tone`` and, unless neutral, ``tone_sentence``."""
    tones = tones_for(scenario, subclass, hand)
    if tones is None:
        return {}
    tone = rng.choice(tones)
    lines = TONE_LINES.get((context_of(scenario, subclass), tone))
    return {"tone": tone} | ({"tone_sentence": rng.choice(lines)} if tone != "neutral" else {})


def sentences_for(tone: str) -> frozenset[str]:
    """Every sentence a document of ``tone`` may print as its evidence: a tone line of any context,
    or the body sentence of a courtesy note of that tone. Neutral documents print none."""
    lines = {line for (_, t), ls in TONE_LINES.items() if t == tone for line in ls}
    lines |= {c[k] for c in COURTESY.values() if c["tone"] == tone for k in ("typed", "hand") if c[k]}
    return frozenset(lines)


#: The (topic, cue) pairs fixed by the document's kind, as ``_topic`` returns them, and the boundary
#: mail's (invoice emails and dunning letters).
FIXED_CUES = frozenset({
    ("legal_contracts", "file suit"), ("finance_earnings", "Demand for payment"), ("finance_earnings", "I paid"),
    ("finance_earnings", "owed on"), ("scheduling", "kickoff meeting"), ("scheduling", "MEETING REQUEST"),
    ("general_business", "has not arrived"), ("marketing_clients", "press release"),
    ("scheduling", "Book the follow-up review"), ("general_business", "still have not"),
    ("legal_contracts", "do not match the order"), ("scheduling", "visit"), ("legal_contracts", "service agreement"),
    ("finance_earnings", "order"), ("finance_earnings", "invoice"), ("finance_earnings", "balance of"),
})


def cue_supports(topic: str, cue: str) -> bool:
    """Whether ``cue`` is a phrase the generator prints to state ``topic``: the one source of truth
    the audit and ``topic_of`` share. A kickoff memo's cue is ``Project`` and its name."""
    if (topic, cue) in FIXED_CUES or (topic, cue) in {(a, c) for (_, a), c in AREA_CUES.items()}:
        return True
    if POLICY_TOPICS.get(cue) == topic:
        return True
    if any(c["topic"] == topic and cue in (c["cue_typed"], c["cue_hand"]) for c in COURTESY.values()):
        return True
    return topic == "general_business" and cue.startswith("Project ") and cue[len("Project "):] in PROJECT_NAMES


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
        # A launch announces a product to customers; a stand-alone release draws what it is about.
        area = facts.get("area", "marketing_clients")
        return area, AREA_CUES[("press_release", area)]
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
