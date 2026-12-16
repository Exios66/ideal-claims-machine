"""Typed correspondence (scope doc, stack 13): all nine subclasses of mailroom-dojo's
``correspondence`` class, generated as threads across subclasses and labelled by construction.

The corpus's correspondence is 425 emails and a few dozen of everything else, 3 attorney demands
and no ``other``, with silver labels only, ``demand_amount`` valued on no document and one
``urgency`` value on 88% of them. This stream fills those gaps:

- **Threads.** A matter is a scenario's thread: a vendor dispute (email, letter, demand,
  attorney demand), a project kickoff (memo, meeting request, email), a policy change (memo,
  notice), a launch (email, press release), or a single document. The scenario weights give
  every subclass about the same share.
- **Labels by construction.** ``sender``, ``recipient``, ``communication_date`` and the subject
  (``subject_matter``) are printed where they are labelled; ``additional_recipients`` is the
  printed Cc or optional list; ``action_items`` the printed requests; ``demand_amount`` is valued
  on demands, where it is printed. ``urgency`` follows a printed cue (a deadline, URGENT,
  CRITICAL, an embargo), drawn so no value holds 90% of any subclass. ``intent`` is mapped to
  dojo's vocabulary.
- **Held-out layouts.** A forwarded email is drawn only for held-out matters.

Every organization, firm and person is invented; mail domains are reserved ``.example`` names.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta

from ..classes.registry import CORRESPONDENCE, CORRESPONDENCE_SUBCLASSES
from ..render.layout import Doc, F, bullet
from ..render.text import label_with_spec, money
from ..rng import substream
from . import topics, world
from .matter import MailDocument, MailMatter

ORG_STEMS = ("Hollowbrook", "Marrowgate", "Stillwater", "Cobblestone", "Ravensmere", "Thornbury", "Westmarch",
             "Glenhaven", "Brightwater", "Oakmere")
ORG_KINDS = ("Logistics Inc.", "Health Partners", "Manufacturing Co.", "Property Group", "Software LLC",
             "Foods Corporation", "Architects", "Credit Union")
FIRMS = ("Ashcombe & Rowe LLP", "Pellingham Strand LLP", "Daventry Holt & Marsh", "Quarles Fenwick LLP")
PRODUCTS = ("ergonomic office chairs", "laptop docking stations", "commercial dishwashers", "LED fixtures",
            "warehouse shelving units", "network printers")
PROJECTS = topics.PROJECT_NAMES
POLICIES = ("remote work policy", "travel and expense policy", "building access policy", "records retention policy")
LAUNCHES = ("a same-day delivery service", "a patient appointment app", "a downtown flagship location",
            "a rewards checking account")

#: Urgency draws per subclass: every value printed with its cue, none above 85% of a subclass.
URGENCY = {
    "email": {"routine": 6, "time-sensitive": 3, "urgent": 1},
    "memo": {"routine": 6, "time-sensitive": 3, "urgent": 1},
    "letter": {"routine": 5, "time-sensitive": 4, "urgent": 1},
    "notice": {"routine": 5, "time-sensitive": 4, "critical": 1},
    "demand": {"time-sensitive": 5, "urgent": 4, "critical": 1},
    "attorney_demand": {"urgent": 5, "critical": 3, "time-sensitive": 2},
    "press_release": {"routine": 7, "time-sensitive": 3},
    "meeting_request": {"routine": 6, "time-sensitive": 4},
    "other": {"routine": 8, "time-sensitive": 2},
}

#: Threads: each scenario's subclasses in order. Its weight is in the config
#: (``icm.config.DEFAULT_CORRESPONDENCE_SCENARIOS``); the defaults give each subclass the same share.
SCENARIOS: dict[str, tuple[str, ...]] = {
    "vendor_dispute": ("email", "letter", "demand", "attorney_demand"),
    "kickoff": ("memo", "meeting_request", "email"),
    "policy_change": ("memo", "notice"),
    "launch": ("email", "press_release"),
    "courtesy": ("other",),
    "single_letter": ("letter",), "single_demand": ("demand",), "single_attorney_demand": ("attorney_demand",),
    "single_memo": ("memo",), "single_meeting": ("meeting_request",), "single_notice": ("notice",),
    "single_press": ("press_release",),
}
#: Layouts drawn only for held-out matters.
HELDOUT_ONLY = ("forwarded_email",)


@dataclass(frozen=True)
class Person:
    name: str
    title: str
    org: str
    email: str


@dataclass
class Thread:
    """What a matter's documents share: who, about what, and when."""

    rng: random.Random
    start: date
    ours: str
    theirs: str
    a: Person
    b: Person
    cc: list[Person]
    topic: str
    reference: str
    amount_cents: int
    heldout: bool
    day: int = 0
    facts: dict = field(default_factory=dict)
    #: ``a``'s colleague, for internal mail (memos, a kickoff's invite and follow-up).
    colleague: Person | None = None

    def to(self, internal: bool) -> Person:
        return self.colleague if internal and self.colleague is not None else self.b

    def next_date(self) -> date:
        self.day += self.rng.randint(2, 12)
        return self.start + timedelta(days=self.day)


TITLES = ("Operations Manager", "Purchasing Director", "Chief Financial Officer", "Office Manager", "Project Lead",
          "Human Resources Director", "General Counsel", "Communications Director", "Facilities Manager")


def _org(rng: random.Random) -> str:
    return f"{rng.choice(ORG_STEMS)} {rng.choice(ORG_KINDS)}"


def _person(rng: random.Random, org: str) -> Person:
    name = world.person(rng)
    first, last = name.split()[0].lower(), name.split()[-1].lower()
    return Person(name, rng.choice(TITLES), org, f"{first}.{last}@{world.slug(org)}.example")


def _thread(rng: random.Random, start: date, heldout: bool) -> Thread:
    ours = _org(rng)
    theirs = _org(rng)
    while theirs == ours:
        theirs = _org(rng)
    a, b = _person(rng, ours), _person(rng, theirs)
    cc = [_person(rng, rng.choice((ours, theirs))) for _ in range(rng.randint(0, 2))]
    cc = [p for p in cc if p.name not in (a.name, b.name)]
    product = rng.choice(PRODUCTS)
    qty = rng.randint(6, 80)
    t = Thread(rng, start, ours, theirs, a, b, cc, f"{qty} {product}", f"PO-{rng.randint(1000, 9999)}",
               rng.randint(1200, 48000) * 100 + rng.choice((0, 50)), heldout)
    colleague = _person(rng, ours)
    while colleague.name in {a.name, b.name} | {p.name for p in cc}:
        colleague = _person(rng, ours)
    t.colleague = colleague
    return t


# --- printed cues ------------------------------------------------------------------------------

def _urgency(t: Thread, subclass: str) -> str:
    weights = URGENCY[subclass]
    return t.rng.choices(list(weights), weights=list(weights.values()))[0]


def _cue(urgency: str, by: date) -> str:
    return {"routine": "", "time-sensitive": f"Time-sensitive: please respond by {by.isoformat()}.",
            "urgent": f"URGENT: action is required by {by.isoformat()}.",
            "critical": f"CRITICAL: failure to act by {by.isoformat()} will have immediate consequences."}[urgency]


def _values(subclass: str, sender: str, recipient: str | None, sent: date, subject: str, *, urgency: str,
            intent: str, actions: list[str], cc: list[str], amount: float | None, keywords: list[str]) -> dict:
    return {"sender": sender, "recipient": recipient, "additional_recipients": cc, "communication_type": subclass,
            "communication_date": sent.isoformat(), "demand_amount": amount, "action_items": actions,
            "urgency": urgency, "intent": intent, "subject_matter": subject, "keywords": keywords}


def _tone(d: Doc, t: Thread) -> None:
    """The document's tone sentence, when its tone is not neutral (``icm.mail.topics``)."""
    sentence = t.facts.get("tone_sentence")
    if sentence:
        d.line(sentence)


def _actions(d: Doc, actions: list[str]) -> None:
    if actions:
        sec = d.section("Next steps:", kind="list")
        for a in actions:
            sec.blocks.append(bullet(F("action_items", a)))


# --- templates ---------------------------------------------------------------------------------

def email(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "email")
    by = sent + timedelta(days=t.rng.randint(2, 7))
    subject, intent, body, actions = {
        "vendor_dispute": (f"Late delivery of {t.topic} on {t.reference}", "request",
                           f"Our order {t.reference} for {t.topic} has not arrived, three weeks past the agreed date.",
                           [f"Confirm a delivery date for {t.reference}"]),
        "kickoff": (f"Project {t.facts.get('project', 'Larkspur')} next steps", "update",
                    "Thanks for joining the kickoff. A summary of what we agreed is below.",
                    ["Share the draft timeline with the team", "Book the follow-up review"]),
        "launch": (f"Launch of {t.facts.setdefault('launch', t.rng.choice(LAUNCHES))}", "update",
                   "We are on track to announce the launch next week. The press release is attached for review.",
                   ["Send comments on the release draft"]),
    }.get(scenario, (f"Follow-up on {t.topic}", "request", f"Following up on our conversation about {t.topic}.",
                     [f"Reply with the status of {t.reference}"]))
    cue = _cue(urgency, by)
    forwarded = t.heldout and t.rng.random() < 0.5
    to = t.to(internal=scenario == "kickoff")
    d = Doc("email", "letter", title="Email")
    d.issuer = t.a.org
    if urgency == "urgent":
        subject = f"URGENT: {subject}"
    d.kv("From", [F("sender", t.a.name), f" <{t.a.email}>"])
    d.kv("To", [F("recipient", to.name), f" <{to.email}>"])
    cc = [p.name for p in t.cc]
    if cc:
        runs: list = []
        for i, p in enumerate(t.cc):
            runs += ([", "] if i else []) + [F("additional_recipients", p.name), f" <{p.email}>"]
        d.kv("Cc", runs)
    d.kv("Date", F("communication_date", sent.isoformat()))
    d.kv("Subject", F("subject_matter", subject))
    d.blank()
    d.line(f"Hi {to.name.split()[0]},")
    d.line(body)
    _tone(d, t)
    if cue:
        d.line(cue)
    _actions(d, actions)
    d.blank()
    d.line(f"{t.a.name} | {t.a.title} | {t.a.org}", role="signature")
    if forwarded:
        earlier = sent - timedelta(days=t.rng.randint(1, 4))
        d.blank()
        d.line("---------- Forwarded message ----------")
        d.line(f"From: {t.b.org} Customer Service <service@{world.slug(t.b.org)}.example>")
        d.line(f"Sent: {earlier.isoformat()}")
        d.line(f"We have received your inquiry about {t.reference} and will reply within five business days.")
    values = _values("email", t.a.name, to.name, sent, subject, urgency=urgency, intent=intent, actions=actions, cc=cc,
                     amount=None, keywords=[t.a.org, t.b.org])
    return d, values | {"_variant": "forwarded_email" if forwarded else "email"}


def memo(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "memo")
    by = sent + timedelta(days=t.rng.randint(3, 10))
    if scenario == "policy_change":
        policy = t.facts.setdefault("policy", t.rng.choice(POLICIES))
        effective = t.facts.setdefault("effective", sent + timedelta(days=30))
        subject, intent = f"Changes to the {policy}", "notice"
        body = f"The {policy} will change on {effective.isoformat()}. The main changes are summarized below."
        actions = ["Review the revised policy with your team", "Send questions to Human Resources"]
    elif scenario == "kickoff":
        project = t.facts.setdefault("project", t.rng.choice(PROJECTS))
        subject, intent = f"Project {project} kickoff", "update"
        body = f"Project {project} starts this month. This memo sets out roles and the first milestones."
        actions = ["Confirm your team's representative", "Block time for the kickoff meeting"]
    else:
        area = t.facts.get("area", "finance_earnings")
        if area == "energy_market":
            subject, intent = "Winter natural gas supply contract", "update"
            body = ("Our natural gas supply contract renews in November. Wholesale prices have risen, and the "
                    "renewal options are compared below.")
            actions = ["Review the renewal options before the supply decision"]
        elif area == "it_systems":
            subject, intent = "Move to the new email system", "update"
            body = "All staff move to the new email system next month. Accounts are migrated over the weekend."
            actions = ["Confirm your account details before the migration"]
        else:
            subject, intent = f"Quarterly review of {t.topic} purchasing", "analysis"
            body = f"Spending on {t.topic} rose this quarter. An analysis of the causes follows."
            actions = ["Review the purchasing figures before the next budget meeting"]
    d = Doc("memo", "letter", title="Memorandum")
    d.issuer = t.ours
    d.line("MEMORANDUM", role="title")
    d.blank()
    to = t.to(internal=True)
    d.kv("TO", F("recipient", to.name))
    d.kv("FROM", F("sender", t.a.name))
    cc = [p.name for p in t.cc]
    if cc:
        runs: list = []
        for i, p in enumerate(t.cc):
            runs += ([", "] if i else []) + [F("additional_recipients", p.name)]
        d.kv("CC", runs)
    d.kv("DATE", F("communication_date", sent.isoformat()))
    d.kv("RE", F("subject_matter", subject))
    d.blank()
    d.line(body)
    _tone(d, t)
    cue = _cue(urgency, by)
    if cue:
        d.line(cue)
    _actions(d, actions)
    return d, _values("memo", t.a.name, to.name, sent, subject, urgency=urgency, intent=intent, actions=actions,
                      cc=cc, amount=None, keywords=[t.ours, subject])


def _sentence(name: str) -> str:
    """``name`` ending a sentence: one full stop, never two ("Westmarch Manufacturing Co.")."""
    return name if name.endswith(".") else f"{name}."


def _letterhead(d: Doc, org: str, address: str) -> None:
    d.issuer = org
    d.line(org, role="letterhead")
    d.line(address, role="letterhead_sub")
    d.blank()


def letter(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "letter")
    by = sent + timedelta(days=t.rng.randint(5, 14))
    address = world.org_address(t.a.org)
    if scenario == "vendor_dispute":
        subject = f"Re: {t.reference}, {t.topic}"
        body = (f"We write about order {t.reference}. The {t.topic} delivered on our account do not match the "
                f"order, and our earlier emails have gone unanswered.")
        actions, intent = [f"Arrange collection of the nonconforming {t.topic.split(' ', 1)[1]}"], "request"
    else:
        subject = "Re: renewal of our service agreement"
        body = "Our service agreement with your company ends next quarter. We would like to discuss renewal terms."
        actions, intent = ["Propose renewal terms"], "request"
    d = Doc("letter", "letter", title="Letter")
    _letterhead(d, t.a.org, address)
    d.line(F("communication_date", sent.isoformat()), role="dateline")
    d.blank()
    d.line(F("recipient", t.b.name), role="address")
    d.line(t.b.title, role="address")
    d.line(t.b.org, role="address")
    d.blank()
    d.line(F("subject_matter", subject), role="title")
    d.line(f"Dear {t.b.name},", role="salutation")
    d.line(body)
    _tone(d, t)
    cue = _cue(urgency, by)
    if cue:
        d.line(cue)
    _actions(d, actions)
    d.blank()
    d.line("Sincerely,", role="closing")
    d.line(F("sender", t.a.name), role="signature")
    d.line(t.a.title, role="signature_title")
    return d, _values("letter", t.a.name, t.b.name, sent, subject, urgency=urgency, intent=intent, actions=actions,
                      cc=[], amount=None, keywords=[t.a.org, t.b.org])


def notice(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "notice")
    if scenario == "policy_change":
        policy = t.facts.setdefault("policy", t.rng.choice(POLICIES))
        effective = t.facts.setdefault("effective", sent + timedelta(days=30))
        subject = f"Notice of change to the {policy}"
        body = f"Effective {effective.isoformat()}, the {policy} is revised as approved by management."
        to = f"All employees of {t.ours}"
    else:
        effective = sent + timedelta(days=t.rng.randint(10, 40))
        on = effective.isoformat()
        area = t.facts.get("area", "general_business")
        if area == "it_systems":
            subject = f"Notice of scheduled network outage on {on}"
            body = f"The office network and phone system will be offline for an upgrade on {on}."
        elif area == "energy_market":
            subject = "Notice of electricity rate change"
            body = f"Our electricity supplier will change its rates on {on}. Building energy charges will be updated."
        elif area == "regulatory":
            subject = f"Notice of fire safety inspection on {on}"
            body = f"The city fire marshal will inspect {t.ours} on {on}, as the fire code requires."
        else:
            subject = f"Notice of scheduled building maintenance on {on}"
            body = f"Water service at {t.ours} will be shut off for maintenance on {on}."
        to = f"All tenants of {t.ours}"
    by = effective
    d = Doc("notice", "letter", title="Notice")
    d.issuer = t.ours
    d.line(F("sender", t.ours), role="letterhead")
    d.line("NOTICE", role="title")
    d.blank()
    d.kv("To", F("recipient", to))
    d.kv("Date", F("communication_date", sent.isoformat()))
    d.kv("Subject", F("subject_matter", subject))
    d.blank()
    d.line(body)
    _tone(d, t)
    cue = _cue(urgency, by)
    if cue:
        d.line(cue)
    return d, _values("notice", t.ours, to, sent, subject, urgency=urgency, intent="notice", actions=[], cc=[],
                      amount=None, keywords=[t.ours, "Notice"])


def demand(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "demand")
    by = sent + timedelta(days=t.rng.randint(7, 15))
    address = world.org_address(t.a.org)
    amount = money(t.amount_cents)
    subject = f"Demand for payment: {t.reference}"
    ask = f"Pay {amount} by {by.isoformat()}"
    d = Doc("demand", "letter", title="Demand for payment")
    _letterhead(d, t.a.org, address)
    d.line(F("communication_date", sent.isoformat()))
    d.line(F("recipient", t.b.name), role="address")
    d.line(t.b.org, role="address")
    d.blank()
    d.line("DEMAND FOR PAYMENT", role="title")
    d.line(F("subject_matter", subject))
    if scenario == "vendor_dispute":
        d.line(["We demand repayment of ", F("demand_amount", amount),
                f", the amount we prepaid on {t.reference} for {t.topic} that were never delivered as ordered."])
    else:
        d.line(["We demand payment of ", F("demand_amount", amount), f" owed on {t.reference} for {t.topic}."])
    _tone(d, t)
    cue = _cue(urgency, by)
    if cue:
        d.line(cue)
    _actions(d, [ask])
    d.blank()
    d.line(F("sender", t.a.name), role="signature")
    d.line(f"{t.a.title}, {t.a.org}", role="signature_title")
    return d, _values("demand", t.a.name, t.b.name, sent, subject, urgency=urgency, intent="payment_demand",
                      actions=[ask], cc=[], amount=t.amount_cents / 100, keywords=[t.a.org, "Demand"])


def attorney_demand(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "attorney_demand")
    by = sent + timedelta(days=t.rng.randint(10, 21))
    firm = t.facts.setdefault("firm", t.rng.choice(FIRMS))
    attorney = world.person(t.rng)
    address = world.org_address(firm)
    amount = money(t.amount_cents)
    subject = f"{t.a.org} v. {t.b.org}: demand on {t.reference}"
    ask = f"Remit {amount} to this office by {by.isoformat()}"
    d = Doc("attorney_demand", "letter", title="Attorney demand")
    _letterhead(d, firm, address)
    d.line(F("communication_date", sent.isoformat()))
    d.line("VIA CERTIFIED MAIL", role="note")
    d.line(F("recipient", t.b.name), role="address")
    d.line(t.b.org, role="address")
    d.blank()
    d.line(["Re: ", F("subject_matter", subject)], role="title")
    d.line(f"Dear {t.b.name}:", role="salutation")
    d.line([f"This firm represents {_sentence(t.a.org)} Our client demands payment of ", F("demand_amount", amount),
            f" for breach of order {t.reference}."])
    d.line("If payment is not received, our client has authorized us to file suit without further notice.")
    _tone(d, t)
    cue = _cue(urgency, by)
    if cue:
        d.line(cue)
    _actions(d, [ask])
    d.blank()
    d.line("Very truly yours,", role="closing")
    d.line(F("sender", attorney), role="signature")
    d.line(firm, role="signature_title")
    return d, _values("attorney_demand", attorney, t.b.name, sent, subject, urgency=urgency, intent="payment_demand",
                      actions=[ask], cc=[], amount=t.amount_cents / 100, keywords=[firm, t.a.org, "Demand"])


def press_release(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "press_release")
    launch = t.facts.setdefault("launch", t.rng.choice(LAUNCHES))
    city = t.rng.choice(("Ashford Falls", "Greywater", "Ironbridge", "Jasper Point"))
    company = t.facts.get("area") == "announcements"
    headline = f"{t.ours} announces a new office in {city}" if company else f"{t.ours} announces {launch}"
    contact = world.person(t.rng)
    d = Doc("press_release", "report", title="Press release")
    d.issuer = t.ours
    d.line(F("sender", t.ours), role="letterhead")
    embargo = sent + timedelta(days=t.rng.randint(1, 5))
    d.line("FOR IMMEDIATE RELEASE" if urgency == "routine" else f"EMBARGOED UNTIL {embargo.isoformat()}: time-sensitive",
           role="note")
    d.line(F("subject_matter", headline), role="title")
    d.line([f"{city.upper()}, ", F("communication_date", sent.isoformat()),
            f" -- {t.ours} today announced it is opening a new office in {city}, its first outside the region."
            if company else f" -- {t.ours} today announced {launch}, available to customers this quarter."])
    _tone(d, t)
    d.line(f"\"This is a milestone for our {'company' if company else 'customers'},\" said {t.a.name}, {t.a.title}.")
    d.blank()
    d.line(f"Media contact: {contact}, press@{world.slug(t.ours)}.example", role="note")
    return d, _values("press_release", t.ours, None, sent, headline, urgency=urgency, intent="press_communication",
                      actions=[], cc=[], amount=None, keywords=[t.ours, "Press release"])


def meeting_request(t: Thread, scenario: str) -> tuple[Doc, dict]:
    sent = t.next_date()
    urgency = _urgency(t, "meeting_request")
    when = sent + timedelta(days=t.rng.randint(2, 10))
    project = t.facts.get("project")
    subject = f"Project {project} kickoff meeting" if project else f"Review of {t.topic} order {t.reference}"
    confirm = f"Confirm attendance by {(when - timedelta(days=1)).isoformat()}"
    d = Doc("meeting_request", "letter", title="Meeting request")
    d.issuer = t.a.org
    d.line("MEETING REQUEST", role="title")
    d.blank()
    d.kv("Subject", F("subject_matter", subject))
    d.kv("Organizer", F("sender", t.a.name))
    to = t.to(internal=project is not None)
    d.kv("Required", F("recipient", to.name))
    cc = [p.name for p in t.cc]
    if cc:
        runs: list = []
        for i, p in enumerate(t.cc):
            runs += ([", "] if i else []) + [F("additional_recipients", p.name)]
        d.kv("Optional", runs)
    d.kv("Sent", F("communication_date", sent.isoformat()))
    d.kv("When", f"{when.isoformat()} {t.rng.choice(('09:00', '10:30', '14:00', '15:30'))}")
    d.kv("Where", t.rng.choice(("Conference Room B", "Video call", "Main office, 3rd floor")))
    _tone(d, t)
    cue = _cue(urgency, when)
    if cue:
        d.line(cue)
    _actions(d, [confirm])
    return d, _values("meeting_request", t.a.name, to.name, sent, subject, urgency=urgency, intent="meeting_invite",
                      actions=[confirm], cc=cc, amount=None, keywords=[t.a.org, "Meeting"])


def courtesy(t: Thread, scenario: str) -> tuple[Doc, dict]:
    """``other``: business courtesy mail (a thank-you, condolences, an out-of-office reply)."""
    sent = t.next_date()
    urgency = _urgency(t, "other")
    kind = t.rng.choice(("thanks", "condolence", "out_of_office"))
    d = Doc("courtesy", "letter", title="Note")
    d.issuer = t.a.org
    if kind == "out_of_office":
        back = sent + timedelta(days=t.rng.randint(3, 14))
        subject = "Automatic reply: out of office"
        d.kv("From", [F("sender", t.a.name), f" <{t.a.email}>"])
        d.kv("To", [F("recipient", t.b.name), f" <{t.b.email}>"])
        d.kv("Date", F("communication_date", sent.isoformat()))
        d.kv("Subject", F("subject_matter", subject))
        d.blank()
        d.line(f"I am out of the office until {back.isoformat()} with limited access to email.")
        cue = _cue(urgency, back)
        if cue:
            d.line(cue)
        keywords = [t.a.org, "Out of office"]
    else:
        subject = ("Thank you for hosting our team" if kind == "thanks" else "With our sympathy")
        d.line(t.a.org, role="letterhead")
        d.line(F("communication_date", sent.isoformat()))
        d.blank()
        d.line(["Dear ", F("recipient", t.b.name), ","], role="salutation")
        d.line(F("subject_matter", subject), role="title")
        d.line(topics.COURTESY[kind]["typed"])
        cue = _cue(urgency, sent + timedelta(days=7))
        if cue:
            d.line(cue)
        d.blank()
        d.line("With best regards,", role="closing")
        d.line(F("sender", t.a.name), role="signature")
        keywords = [t.a.org, subject]
    # ``_kind`` tells the generator which note it wrote, so it can label the tone its body carries.
    return d, _values("other", t.a.name, t.b.name, sent, subject, urgency=urgency, intent="other", actions=[], cc=[],
                      amount=None, keywords=keywords) | {"_kind": kind}


TEMPLATES: dict[str, Callable[[Thread, str], tuple[Doc, dict]]] = {
    "email": email, "memo": memo, "letter": letter, "notice": notice, "demand": demand,
    "attorney_demand": attorney_demand, "press_release": press_release, "meeting_request": meeting_request,
    "other": courtesy,
}
assert tuple(TEMPLATES) == CORRESPONDENCE_SUBCLASSES


def complete(t: Thread, scenario: str, subclass: str, variant: str, layout: Doc,
             values: dict) -> tuple[dict, dict]:
    """The template's values with ``content_topic`` and ``sentiment_label`` added, and the evidence
    for both: the cue the document prints for its topic, and the tone sentence (``None`` when the
    tone is neutral). A courtesy note's tone is its body's, by the kind its template wrote."""
    from ..render.to_text import render_text

    kind = values.pop("_kind", None)
    text = render_text(layout).text()
    topic, cue = topics.topic_of(scenario, subclass, variant, t.facts | ({"kind": kind} if kind else {}), text)
    if kind:
        tone, sentence = topics.courtesy_tone(kind, variant == "notecard")
    else:
        tone, sentence = t.facts.get("tone", "neutral"), t.facts.get("tone_sentence")
    assert (sentence is None) == (tone == "neutral") and (sentence is None or sentence in text)
    return (values | {"content_topic": topic, "sentiment_label": tone},
            topics.evidence(cue, sentence))


def matter_id(seed: int, index: int) -> str:
    return f"ICM-CORR-s{seed}-{index:06d}"


def generate_correspondence(cfg) -> Iterator[MailMatter]:
    """The correspondence stream's matters: each a scenario's thread. Matter ``i`` depends only
    on the config and ``i``."""
    from .. import splits
    from . import handwritten

    cc = cfg.correspondence_mail
    names = sorted(cc.scenario_weights)
    for index in range(cc.n_matters):
        rng = substream(cfg.seed, "correspondence", index)
        scenario = rng.choices(names, weights=[cc.scenario_weights[n] for n in names])[0]
        heldout = splits.set_of_stream(cfg, "correspondence", index) == splits.HELDOUT
        start = cfg.as_of_date - timedelta(days=rng.randint(30, 120))
        t = _thread(substream(cfg.seed, "correspondence-thread", index), start, heldout)
        mid = matter_id(cfg.seed, index)
        docs = []
        if scenario in topics.SUBJECT_AREAS:
            # A single memo or notice draws what it is about, from a stream of its own.
            t.facts["area"] = substream(cfg.seed, "correspondence-topic", index).choice(topics.SUBJECT_AREAS[scenario])
        for position, subclass in enumerate(SCENARIOS[scenario]):
            # Whether it is handwritten comes from a stream of its own, so the typed thread is
            # the same document for document when handwriting is off.
            hand_rng = substream(cfg.seed, "correspondence-hand", index, position)
            plan = None
            # Its tone comes from a stream of its own too, and is on the thread while the template runs.
            # Whether it is handwritten is known first (its stream is its own), so the tone can follow the layout.
            by_hand = subclass in handwritten.TEMPLATES and hand_rng.random() < cc.handwritten_rate
            t.facts |= topics.draw_tone(scenario, subclass, substream(cfg.seed, "correspondence-tone", index, position),
                                        hand=by_hand)
            if by_hand:
                layout, values, plan = handwritten.write(t, scenario, subclass, None, hand_rng)
            else:
                layout, values = TEMPLATES[subclass](t, scenario)
            variant = values.pop("_variant", subclass)
            values, evidence = complete(t, scenario, subclass, variant, layout, values)
            t.facts.pop("tone", None)
            t.facts.pop("tone_sentence", None)
            if plan is not None:
                plan = handwritten.stamped(plan, date.fromisoformat(values["communication_date"]), hand_rng)
            label = label_with_spec(layout, CORRESPONDENCE, mid, subclass, values)
            expect = {"scenario": scenario, "variant": variant, "handwritten": plan is not None}
            if plan is not None:
                expect |= {"hand": plan["hand"]["font"], "paper": plan["paper"]}
            docs.append(MailDocument(layout, label, CORRESPONDENCE.key, subclass, expect, plan, evidence))
        seed = _panning_seed(cfg, index, scenario, heldout, mid, docs)
        if seed is not None:
            at, doc = seed
            docs.insert(at, doc)
        yield MailMatter("correspondence", index, mid, t.start, docs)


#: The ``other`` kinds a thread's scenario draws as its panning seed: the paper that travels with
#: such a thread and looks like part of it (the vendor's invoice in a dispute).
PANNING_KINDS = {
    "vendor_dispute": ("invoice", "account_statement", "purchase_order"),
    "kickoff": ("newsletter", "shipping_notice"),
    "policy_change": ("newsletter",),
    "launch": ("marketing", "newsletter"),
    "courtesy": ("personal",),
}
PANNING_DEFAULT = ("invoice", "receipt", "marketing", "spam")


def _panning_seed(cfg, index: int, scenario: str, heldout: bool, mid: str,
                  docs: list[MailDocument]) -> tuple[int, MailDocument] | None:
    """Maybe one document of class ``other`` placed in the thread after its first document: a
    panning seed. Routing must leave it in the ``other`` bin however correspondence-like its
    neighbours are; the DFE archives or discards it with the triage of its kind. Drawn from a
    stream of its own, after the thread is written, so the thread's own documents never change."""
    from . import other

    rate = cfg.correspondence_mail.panning_seed_rate
    if not rate:
        return None
    rng = substream(cfg.seed, "correspondence-seed", index)
    if rng.random() >= rate:
        return None
    kind = rng.choice(PANNING_KINDS.get(scenario, PANNING_DEFAULT))
    at = rng.randint(1, len(docs))
    received = date.fromisoformat(docs[at - 1].label.fields["communication_date"].value) + timedelta(
        days=rng.randint(0, 6))
    doc = other.document(kind, substream(cfg.seed, "correspondence-seed-doc", index, kind), received, heldout, mid, {
        "calibration_group": "panning_seed", "seeded_in": "correspondence", "scenario": scenario})
    return at, doc
