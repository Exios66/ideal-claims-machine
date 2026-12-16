"""Handwritten correspondence (scope doc, stack 14): letters, demands, notes and memo replies
written by hand, for the subclasses people write by hand.

The corpus has no handwritten correspondence. Here a share of the eligible documents in a
correspondence thread (``handwritten_rate``) is written by hand instead of typed:

- ``letter``: a letter on lined paper;
- ``demand``: a demand for payment written on lined paper, by a person rather than a billing
  office (a must-not-be-other hard positive: it is correspondence however informal);
- ``other``: a thank-you or condolence notecard;
- ``memo``: a reply scrawled on a memo pad.

Labels are by construction, as for typed correspondence: every value is printed where it is
labelled. Handwriting is the page's look, never its words (``icm.noise.fill``): the PDF states
exactly ``doc_text``, and on a scanned grade OCR reads the hand (or does not) and the labels
follow what it read. One hand is drawn only for held-out matters.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

from ..noise import fill
from ..render.layout import Doc, F
from ..render.text import money
from . import topics
from .correspondence import POLICIES, PROJECTS, Thread, _actions, _cue, _tone, _urgency, _values

#: The paper each subclass is written on.
PAPER = {"letter": "lined", "demand": "lined", "other": "notecard", "memo": "memo_pad"}


def _signed(d: Doc, closing: str, name: str) -> None:
    d.blank()
    d.line(closing, role="closing")
    d.line(F("sender", name), role="signature")


def letter(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "letter")
    by = sent + timedelta(days=t.rng.randint(5, 14))
    if scenario == "vendor_dispute":
        subject = f"Re: order {t.reference}"
        body = (f"I am writing again about our order {t.reference}. The {t.topic} still have not "
                "come, and nobody has answered my emails.")
        actions = [f"Call me about {t.reference}"]
    else:
        subject = "Re: our visit next month"
        body = "Thank you for the kind call last week. I would like to arrange a visit to talk things over."
        actions = ["Suggest a date for the visit"]
    d = Doc("handwritten_letter", "letter", title="Handwritten letter")
    d.issuer = t.a.org
    d.line(F("communication_date", sent.isoformat()), role="dateline")
    d.line(["Dear ", F("recipient", t.b.name), ","], role="salutation")
    d.line(F("subject_matter", subject))
    d.line(body)
    _tone(d, t)
    cue = _cue(urgency, by)
    if cue:
        d.line(cue)
    _actions(d, actions)
    _signed(d, "Yours truly,", t.a.name)
    return d, _values("letter", t.a.name, t.b.name, sent, subject, urgency=urgency, intent="request",
                      actions=actions, cc=[], amount=None, keywords=[t.a.org, t.b.org])


def demand(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "demand")
    by = sent + timedelta(days=t.rng.randint(7, 15))
    amount = money(t.amount_cents)
    subject = f"Re: the money owed on {t.reference}"
    ask = f"Pay {amount} by {by.isoformat()}"
    d = Doc("handwritten_demand", "letter", title="Handwritten demand")
    d.issuer = t.a.org
    d.line(F("communication_date", sent.isoformat()), role="dateline")
    d.line(["To ", F("recipient", t.b.name), ","], role="salutation")
    d.line(F("subject_matter", subject))
    if scenario == "vendor_dispute":
        d.line(["I paid ", F("demand_amount", amount),
                f" for {t.topic} on {t.reference} and never got them. I want my money back."])
    else:
        d.line(["You still owe me ", F("demand_amount", amount), f" for {t.topic} on {t.reference}."])
    _tone(d, t)
    cue = _cue(urgency, by)
    if cue:
        d.line(cue)
    _actions(d, [ask])
    _signed(d, "Signed,", t.a.name)
    return d, _values("demand", t.a.name, t.b.name, sent, subject, urgency=urgency, intent="payment_demand",
                      actions=[ask], cc=[], amount=t.amount_cents / 100, keywords=[t.a.org, "Demand"])


def notecard(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "other")
    thanks = t.rng.random() < 0.6
    subject = "Thank you!" if thanks else "With deepest sympathy"
    d = Doc("notecard", "letter", title="Notecard")
    d.issuer = t.a.org
    d.line(F("subject_matter", subject))
    d.line(["Dear ", F("recipient", t.b.name), ","], role="salutation")
    d.line(topics.COURTESY["thanks" if thanks else "condolence"]["hand"])
    cue = _cue(urgency, sent + timedelta(days=7))
    if cue:
        d.line(cue)
    d.line(F("communication_date", sent.isoformat()), role="dateline")
    _signed(d, "Warmly,", t.a.name)
    return d, _values("other", t.a.name, t.b.name, sent, subject, urgency=urgency, intent="other", actions=[],
                      cc=[], amount=None, keywords=[t.a.org, subject.rstrip("!")]) | {
        "_kind": "thanks" if thanks else "condolence"}


def memo_reply(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "memo")
    by = sent + timedelta(days=t.rng.randint(2, 7))
    # In the thread's memo position the reply sets the thread's facts as a typed memo would, so
    # the meeting request and notice that follow name the same project or policy.
    if scenario == "kickoff":
        t.facts.setdefault("project", t.rng.choice(PROJECTS))
    elif scenario == "policy_change":
        t.facts.setdefault("policy", t.rng.choice(POLICIES))
        t.facts.setdefault("effective", sent + timedelta(days=30))
    topic = (f"Project {t.facts['project']}" if "project" in t.facts
             else f"the {t.facts['policy']}" if "policy" in t.facts else f"the {t.topic} order")
    subject = f"Re: {topic}"
    to = t.to(internal=True)
    actions = [f"See me about {topic} before Friday"]
    d = Doc("memo_reply", "letter", title="Memo reply")
    d.issuer = t.ours
    d.line(["To: ", F("recipient", to.name)])
    d.line(["From: ", F("sender", t.a.name)])
    d.line(F("communication_date", sent.isoformat()), role="dateline")
    d.line(F("subject_matter", subject))
    d.line("Read your memo. Agree with most of it, a few concerns.")
    _tone(d, t)
    cue = _cue(urgency, by)
    if cue:
        d.line(cue)
    _actions(d, actions)
    return d, _values("memo", t.a.name, to.name, sent, subject, urgency=urgency, intent="update", actions=actions,
                      cc=[], amount=None, keywords=[t.ours, topic])


TEMPLATES: dict[str, Callable[[Thread, str], tuple[Doc, dict]]] = {
    "letter": letter, "demand": demand, "other": notecard, "memo": memo_reply,
}
assert set(TEMPLATES) == set(PAPER) and set(PAPER.values()) <= set(fill.PAPERS)
VARIANTS = {"letter": "handwritten_letter", "demand": "handwritten_demand", "other": "notecard",
            "memo": "memo_reply"}


def write(t: Thread, scenario: str, subclass: str, received, rng) -> tuple[Doc, dict, dict]:
    """The subclass's handwritten document, its values, and the paper it is written on (the
    rest of the page's plan is drawn by ``stamped`` once its date is known)."""
    layout, values = TEMPLATES[subclass](t, scenario)
    return layout, values | {"_variant": VARIANTS[subclass]}, {"paper": PAPER[subclass], "heldout": t.heldout}


def stamped(partial: dict, written, rng) -> dict:
    """The page's full plan: hand, ink, signature, and the mailroom's stamp after ``written``."""
    return fill.handwritten_plan(written, rng, heldout=partial["heldout"], paper=partial["paper"])
