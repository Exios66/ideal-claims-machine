"""The ``other`` bin: mail that fits no class of the mailroom (scope doc, stack 12).

``other`` is classification's last resort: a document goes there only when it fails the
definition of every named class, and a partial fit goes to that class with review. What does
land there still has an owner, the Digital Forensics Expert, and is still scored: each kind
prints the fields of the proposed ``other/core.v1`` it states (issuer, recipient, dates,
reference number, amount), the facts no schema asks for (``key_facts``), and carries the triage
it must get (``triage_action``: discard spam, archive, reclaim to a named class, or review).

Invoices come first and are the largest share: a standalone invoice is ``other`` (a bill inside
a claim file is the claim's attachment). Every vendor and brand is invented, links and mail
addresses use reserved ``.example`` domains, and a phishing-style message has no working form
and imitates no real organization: it exists to train the discard decision.

Held-out isolation: some layouts are drawn only for held-out matters (``HELDOUT_ONLY``), so a
held-out score measures layouts no dev or calibration document showed.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from ..classes.registry import OTHER, OTHER_KINDS
from ..render.layout import Doc, F, bullet, kv
from ..render.text import label_with_spec, money
from ..rng import substream
from . import world
from .matter import MailDocument, MailMatter

#: What triage of the bin must do with each kind.
TRIAGE = {
    "invoice": "archive", "receipt": "archive", "account_statement": "archive", "purchase_order": "archive",
    "shipping_notice": "archive", "newsletter": "archive", "other": "archive",
    "marketing": "discard_spam", "spam": "discard_spam", "phishing": "discard_spam",
    "blank_or_illegible": "review", "personal": "review",
}
#: Layout variants per kind; the held-out set alone draws the variants listed in HELDOUT_ONLY.
VARIANTS = {"invoice": ("vendor_invoice", "past_due_invoice", "utility_bill")}
HELDOUT_ONLY = {"invoice": ("utility_bill",)}


@dataclass(frozen=True)
class Ctx:
    rng: random.Random
    received: date
    variant: str


def _values(kind: str, **fields) -> dict:
    return {"other_kind": kind, "triage_action": TRIAGE[kind], "reclaim_class": "none", **fields}


def _items(rng: random.Random, pool: tuple[tuple[str, int, int], ...], n: int) -> list[tuple[str, int]]:
    picked = rng.sample(pool, n)
    return [(name, rng.randint(lo, hi) * 100 + rng.choice((0, 25, 50, 75, 99))) for name, lo, hi in picked]


SUPPLIES = (("Copy paper, 10 reams", 40, 70), ("Toner cartridge", 60, 140), ("Floor cleaner, 4 gal", 30, 55),
            ("Monthly service visit", 120, 260), ("Replacement valve kit", 45, 90), ("Network switch", 180, 420),
            ("Courier pickups, 12", 90, 160), ("Lawn maintenance, 4 visits", 220, 380), ("Business cards, 500", 35, 60))


def invoice(ctx: Ctx) -> tuple[Doc, dict]:
    rng, utility = ctx.rng, ctx.variant == "utility_bill"
    vendor = world.vendor(rng, utility=utility)
    to, address = world.addressee(rng)
    # A past-due notice is sent once the invoice is over 30 days past its Net 30 due date.
    late = ctx.variant == "past_due_invoice"
    issued = ctx.received - timedelta(days=rng.randint(62, 90) if late else rng.randint(2, 20))
    due = issued + timedelta(days=30)
    number = f"{'UB' if utility else 'INV'}-{rng.randint(10000, 99999)}"
    account = f"ACCT {rng.randint(100000, 999999)}"
    d = Doc("invoice", "form", title="Invoice")
    d.issuer = vendor.name
    d.line(F("issuer", vendor.name), role="letterhead")
    d.line(f"{vendor.address} | {vendor.phone} | billing@{vendor.domain}", role="letterhead_sub")
    title = {"vendor_invoice": "INVOICE", "past_due_invoice": "PAST DUE NOTICE", "utility_bill": "STATEMENT OF SERVICE"}
    d.line(title[ctx.variant], role="title")
    d.blank()
    d.kv("Bill To", F("recipient", to))
    d.kv("Address", address, hint="wide")
    d.kv("Invoice Number" if not utility else "Bill Number", F("reference_number", number))
    d.kv("Account", F("key_facts", account))
    d.kv("Invoice Date" if not utility else "Bill Date", F("document_date", issued.isoformat()))
    if utility:
        start = issued - timedelta(days=30)
        period = f"Service period {start.isoformat()} to {issued.isoformat()}"
        d.kv("Usage", F("key_facts", period), hint="wide")
        usage = rng.randint(300, 1400)
        items = [(f"Usage charge, {usage} units", usage * rng.randint(9, 16)), ("Basic service charge", 1850)]
        facts = [account, period]
    else:
        items = _items(rng, SUPPLIES, rng.randint(1, 4))
        facts = [account]
    table = d.section("Charges:", kind="table")
    for name, cents in items:
        table.blocks.append(kv(name, money(cents), indent="  ", hint="money"))
    total = sum(c for _, c in items)
    if late:
        fee = 2500
        table.blocks.append(kv("Late fee", money(fee), indent="  ", hint="money"))
        total += fee
        overdue = F("key_facts", "This invoice is more than 30 days past due.")
        d.line(overdue, role="note")
        facts.append("This invoice is more than 30 days past due.")
    d.kv("Amount Due", F("total_amount", money(total)), hint="total")
    d.kv("Payment Due", F("due_date", due.isoformat()))
    terms = "Terms: Net 30. Make checks payable to the issuer above."
    d.line(terms, role="note")
    values = _values("invoice", issuer=vendor.name, recipient=to, document_date=issued.isoformat(),
                     reference_number=number, total_amount=round(total / 100, 2), due_date=due.isoformat(),
                     key_facts=facts, subject_matter=f"{title[ctx.variant].title()} {number} from {vendor.name} to {to}.",
                     keywords=[vendor.name, "Invoice"])
    return d, values


def receipt(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    vendor = world.vendor(rng)
    to, _ = world.addressee(rng)
    paid = ctx.received - timedelta(days=rng.randint(1, 10))
    number = f"RCPT-{rng.randint(100000, 999999)}"
    method = rng.choice(("Paid by check no. ", "Paid by card ending "))
    tender = f"{method}{rng.randint(1000, 9999)}"
    d = Doc("receipt", "form", title="Receipt")
    d.issuer = vendor.name
    d.line(F("issuer", vendor.name), role="letterhead")
    d.line(f"{vendor.address} | {vendor.phone}", role="letterhead_sub")
    d.line("RECEIPT", role="title")
    d.blank()
    d.kv("Receipt Number", F("reference_number", number))
    d.kv("Date", F("document_date", paid.isoformat()))
    d.kv("Received From", F("recipient", to))
    items = _items(rng, SUPPLIES, rng.randint(1, 3))
    table = d.section("Items:", kind="table")
    for name, cents in items:
        table.blocks.append(kv(name, money(cents), indent="  ", hint="money"))
    total = sum(c for _, c in items)
    d.kv("Total Paid", F("total_amount", money(total)), hint="total")
    d.line(F("key_facts", tender), role="note")
    values = _values("receipt", issuer=vendor.name, recipient=to, document_date=paid.isoformat(),
                     reference_number=number, total_amount=round(total / 100, 2), key_facts=[tender],
                     subject_matter=f"Receipt {number} from {vendor.name}.", keywords=[vendor.name, "Receipt"])
    return d, values


def account_statement(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    vendor = world.vendor(rng)
    to, address = world.addressee(rng)
    closing = ctx.received - timedelta(days=rng.randint(3, 12))
    due = closing + timedelta(days=25)
    account = f"{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}"
    previous, payments = rng.randint(200, 2400) * 100, rng.randint(100, 2000) * 100
    charges = rng.randint(80, 1600) * 100
    balance = max(previous - payments, 0) + charges
    d = Doc("account_statement", "form", title="Account Statement")
    d.issuer = vendor.name
    d.line(F("issuer", vendor.name), role="letterhead")
    d.line("ACCOUNT STATEMENT", role="title")
    d.blank()
    d.kv("Account Holder", F("recipient", to))
    d.kv("Mailing Address", address, hint="wide")
    d.kv("Account Number", F("reference_number", account))
    d.kv("Statement Date", F("document_date", closing.isoformat()))
    summary = d.section("Summary:", kind="table")
    summary.blocks.append(kv("Previous balance", money(previous), indent="  ", hint="money"))
    summary.blocks.append(kv("Payments received", money(payments), indent="  ", hint="money"))
    summary.blocks.append(kv("New charges", money(charges), indent="  ", hint="money"))
    d.kv("New Balance", F("total_amount", money(balance)), hint="total")
    d.kv("Payment Due Date", F("due_date", due.isoformat()))
    minimum = money(max(2500, balance // 20))
    fact = f"Minimum payment {minimum}"
    d.line(F("key_facts", fact), role="note")
    values = _values("account_statement", issuer=vendor.name, recipient=to, document_date=closing.isoformat(),
                     reference_number=account, total_amount=round(balance / 100, 2), due_date=due.isoformat(),
                     key_facts=[fact], subject_matter=f"Statement of account {account} from {vendor.name}.",
                     keywords=[vendor.name, "Account Statement"])
    return d, values


def purchase_order(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    buyer, address = world.addressee(rng)
    vendor = world.vendor(rng)
    ordered = ctx.received - timedelta(days=rng.randint(1, 7))
    number = f"PO-{rng.randint(1000, 9999)}-{rng.randint(10, 99)}"
    deliver = ordered + timedelta(days=rng.randint(7, 21))
    d = Doc("purchase_order", "form", title="Purchase Order")
    d.issuer = buyer
    d.line(F("issuer", buyer), role="letterhead")
    d.line("PURCHASE ORDER", role="title")
    d.blank()
    d.kv("PO Number", F("reference_number", number))
    d.kv("Order Date", F("document_date", ordered.isoformat()))
    d.kv("Vendor", F("recipient", vendor.name))
    ship = f"Ship to {address}"
    d.kv("Delivery", F("key_facts", ship), hint="wide")
    d.kv("Deliver By", deliver.isoformat())
    items = _items(rng, SUPPLIES, rng.randint(2, 4))
    table = d.section("Ordered:", kind="table")
    for name, cents in items:
        table.blocks.append(kv(name, money(cents), indent="  ", hint="money"))
    total = sum(c for _, c in items)
    d.kv("Order Total", F("total_amount", money(total)), hint="total")
    d.line("Reference the PO number on every invoice and packing slip.", role="note")
    values = _values("purchase_order", issuer=buyer, recipient=vendor.name, document_date=ordered.isoformat(),
                     reference_number=number, total_amount=round(total / 100, 2), key_facts=[ship],
                     subject_matter=f"Purchase order {number} from {buyer} to {vendor.name}.",
                     keywords=[buyer, "Purchase Order"])
    return d, values


def shipping_notice(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    shipper = world.org(rng, f"{rng.choice(world.VENDOR_STEMS)} Courier Services")
    to, address = world.addressee(rng)
    shipped = ctx.received - timedelta(days=rng.randint(1, 4))
    tracking = f"TRK{rng.randint(10**9, 10**10 - 1)}"
    items = [name for name, _, _ in rng.sample(SUPPLIES, rng.randint(1, 3))]
    d = Doc("shipping_notice", "form", title="Packing Slip")
    d.issuer = shipper.name
    d.line(F("issuer", shipper.name), role="letterhead")
    d.line("PACKING SLIP", role="title")
    d.blank()
    d.kv("Tracking Number", F("reference_number", tracking))
    d.kv("Ship Date", F("document_date", shipped.isoformat()))
    d.kv("Deliver To", F("recipient", to))
    d.kv("Address", address, hint="wide")
    contents = d.section("Contents:", kind="list")
    for item in items:
        contents.blocks.append(bullet(F("key_facts", item)))
    d.line("Report damaged or missing items within 5 days of delivery.", role="note")
    values = _values("shipping_notice", issuer=shipper.name, recipient=to, document_date=shipped.isoformat(),
                     reference_number=tracking, key_facts=items,
                     subject_matter=f"Packing slip for shipment {tracking} to {to}.",
                     keywords=[shipper.name, "Packing Slip"])
    return d, values


def marketing(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    brand = world.org(rng, rng.choice(world.BRANDS))
    to, _ = world.addressee(rng)
    sent = ctx.received - timedelta(days=rng.randint(2, 15))
    code = f"SAVE{rng.randint(10, 60)}"
    offer = f"Take {rng.choice((15, 20, 25, 30, 40))}% off your next order with code {code}"
    ends = sent + timedelta(days=rng.randint(10, 30))
    d = Doc("marketing", "letter", title="Special Offer")
    d.issuer = brand.name
    d.line(F("issuer", brand.name), role="letterhead")
    d.line(f"shop.{brand.domain}", role="letterhead_sub")
    d.blank()
    d.line(F("document_date", sent.isoformat()))
    d.line(F("recipient", to), role="address")
    d.blank()
    d.line("An exclusive offer, just for you!", role="title")
    d.line(F("key_facts", offer))
    d.line(f"Offer ends {ends.isoformat()}. Not valid with other promotions.")
    d.line(f"To stop receiving these mailings, visit optout.{brand.domain}.", role="note")
    values = _values("marketing", issuer=brand.name, recipient=to, document_date=sent.isoformat(), key_facts=[offer],
                     subject_matter=f"Promotional mailer from {brand.name}.", keywords=[brand.name, "Promotion"])
    return d, values


HEADLINES = ("Main Street repaving to begin next month", "New members welcomed at spring mixer",
             "Small business grant applications open", "Parking changes near the courthouse",
             "Annual awards dinner returns to the riverfront", "Workshop: cybersecurity for small offices")


def newsletter(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    publisher = world.org(rng, rng.choice(world.PUBLISHERS))
    to, _ = world.addressee(rng)
    issued = ctx.received - timedelta(days=rng.randint(1, 10))
    issue = f"Volume {rng.randint(3, 19)}, Issue {rng.randint(1, 12)}"
    headlines = rng.sample(HEADLINES, 3)
    d = Doc("newsletter", "report", title="Newsletter")
    d.issuer = publisher.name
    d.line(F("issuer", publisher.name), role="letterhead")
    d.line(F("key_facts", issue), role="letterhead_sub")
    d.line("MEMBER NEWSLETTER", role="title")
    d.kv("Date", F("document_date", issued.isoformat()))
    d.kv("Mailed To", F("recipient", to))
    news = d.section("In this issue:", kind="list")
    for h in headlines:
        news.blocks.append(bullet(F("key_facts", h)))
    d.line(f"Read more at news.{publisher.domain}.", role="note")
    values = _values("newsletter", issuer=publisher.name, recipient=to, document_date=issued.isoformat(),
                     key_facts=[issue, *headlines], subject_matter=f"{issue} of the {publisher.name} newsletter.",
                     keywords=[publisher.name, "Newsletter"])
    return d, values


def spam(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    brand = world.org(rng, rng.choice(world.BRANDS))
    to = world.person(rng)
    sent = ctx.received - timedelta(days=rng.randint(0, 3))
    prize = f"You have been selected to receive a {rng.choice(('$500 gift card', 'free cruise', 'luxury watch'))}"
    d = Doc("spam", "letter", title="Email")
    d.issuer = brand.name
    d.kv("From", [F("issuer", brand.name), f" <winners@{brand.domain}>"])
    d.kv("To", F("recipient", to))
    d.kv("Date", F("document_date", sent.isoformat()))
    d.kv("Subject", "CONGRATULATIONS!!! Claim your reward today")
    d.blank()
    d.line(F("key_facts", prize))
    d.line(f"Reply within 24 hours or visit claim.{brand.domain} to collect. Act now, supplies are limited!")
    values = _values("spam", issuer=brand.name, recipient=to, document_date=sent.isoformat(), key_facts=[prize],
                     subject_matter=f"Unsolicited prize email claiming to be from {brand.name}.",
                     keywords=[brand.name, "Prize"])
    return d, values


def phishing(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    brand = world.org(rng, f"{rng.choice(world.VENDOR_STEMS)} Payroll Services")
    to = world.person(rng)
    sent = ctx.received - timedelta(days=rng.randint(0, 3))
    link = f"http://verify-account.{brand.domain}/login"
    action = "Confirm your account details within 12 hours to avoid suspension"
    d = Doc("phishing", "letter", title="Email")
    d.issuer = brand.name
    d.kv("From", [F("issuer", brand.name), f" <security-alert@{brand.domain}>"])
    d.kv("To", F("recipient", to))
    d.kv("Date", F("document_date", sent.isoformat()))
    d.kv("Subject", "Urgent: unusual sign-in activity on your account")
    d.blank()
    d.line("We detected an unusual sign-in attempt on your account.")
    d.line(F("key_facts", action))
    d.line(["Review the activity at ", F("key_facts", link)])
    d.line("This message was generated automatically. Do not reply.", role="note")
    values = _values("phishing", issuer=brand.name, recipient=to, document_date=sent.isoformat(),
                     key_facts=[action, link],
                     subject_matter=f"Suspicious account-verification email claiming to be from {brand.name}.",
                     keywords=[brand.name, "Account verification"])
    return d, values


def blank_or_illegible(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    d = Doc("blank_or_illegible", "letter", title="Illegible page")
    noise = "".join(rng.choice(".,:;'`~-_ ") for _ in range(rng.randint(20, 60))).strip() or "."
    d.line(noise)
    d.blank()
    d.line(f"Page {rng.randint(1, 4)}", role="note")
    values = _values("blank_or_illegible", subject_matter="A page with no legible content.", keywords=[])
    return d, values


NOTES = ("Thank you so much for the lovely flowers. They brightened the whole week.",
         "Congratulations on the new job! We are all so proud of you.",
         "Happy birthday! Hope the year ahead is a wonderful one.",
         "Just a note to say we miss you here. Come visit when you can.")


def personal(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    sender, to = world.person(rng), world.person(rng)
    written = ctx.received - timedelta(days=rng.randint(2, 9))
    note = rng.choice(NOTES)
    d = Doc("personal", "letter", title="Personal note")
    d.line(F("document_date", written.isoformat()))
    d.blank()
    d.line(["Dear ", F("recipient", to), ","], role="salutation")
    d.line(F("key_facts", note))
    d.blank()
    d.line("Warmly,", role="closing")
    d.line(F("issuer", sender), role="signature")
    values = _values("personal", issuer=sender, recipient=to, document_date=written.isoformat(), key_facts=[note],
                     subject_matter=f"A personal note from {sender} to {to}.", keywords=[])
    return d, values


def other(ctx: Ctx) -> tuple[Doc, dict]:
    rng = ctx.rng
    office = world.org(rng, f"{rng.choice(('Ashford Falls', 'Greywater', 'Ironbridge'))} Parking Authority")
    to, address = world.addressee(rng)
    issued = ctx.received - timedelta(days=rng.randint(2, 14))
    permit = f"PERMIT-{rng.randint(10000, 99999)}"
    expires = issued + timedelta(days=rng.randint(20, 45))
    renewal = f"Permit expires {expires.isoformat()}; renew online or in person"
    d = Doc("other", "letter", title="Permit renewal")
    d.issuer = office.name
    d.line(F("issuer", office.name), role="letterhead")
    d.line(F("document_date", issued.isoformat()))
    d.line(F("recipient", to), role="address")
    d.line(address, role="address")
    d.blank()
    d.kv("Permit Number", F("reference_number", permit))
    d.line(F("key_facts", renewal))
    values = _values("other", issuer=office.name, recipient=to, document_date=issued.isoformat(),
                     reference_number=permit, key_facts=[renewal],
                     subject_matter=f"Parking permit renewal reminder from {office.name}.",
                     keywords=[office.name, "Permit renewal"])
    return d, values


TEMPLATES: dict[str, Callable[[Ctx], tuple[Doc, dict]]] = {
    "invoice": invoice, "receipt": receipt, "account_statement": account_statement, "purchase_order": purchase_order,
    "shipping_notice": shipping_notice, "marketing": marketing, "newsletter": newsletter, "spam": spam,
    "phishing": phishing, "blank_or_illegible": blank_or_illegible, "personal": personal, "other": other,
}
assert tuple(TEMPLATES) == OTHER_KINDS


def matter_id(seed: int, index: int) -> str:
    return f"ICM-OTHER-s{seed}-{index:06d}"


def generate_other(cfg) -> Iterator[MailMatter]:
    """The ``other`` stream's matters. Matter ``i`` depends only on the config and ``i``: a
    must-be-other document (an invoice sometimes with its dunning letter), or a
    must-not-be-other hard positive (``icm.mail.boundary``)."""
    from .. import splits
    from . import boundary

    oc = cfg.other_mail
    kinds = sorted(oc.kind_weights)
    for index in range(oc.n_matters):
        rng = substream(cfg.seed, "other-mail", index)
        mid = matter_id(cfg.seed, index)
        received = cfg.as_of_date - timedelta(days=rng.randint(1, 60))
        if rng.random() < oc.hard_positive_rate:
            which = rng.choice(boundary.HARD_POSITIVES)
            make = boundary.claim_note if which == "claim_note" else boundary.invoice_email
            doc = make(cfg, index, mid, substream(cfg.seed, "other-hard", index, which))
            yield MailMatter("other", index, mid, received, [doc])
            continue
        kind = rng.choices(kinds, weights=[oc.kind_weights[k] for k in kinds])[0]
        heldout = splits.set_of_stream(cfg, "other", index) == splits.HELDOUT
        variants = [v for v in VARIANTS.get(kind, (kind,)) if heldout or v not in HELDOUT_ONLY.get(kind, ())]
        variant = rng.choice(variants)
        ctx = Ctx(substream(cfg.seed, "other-doc", index, kind), received, variant)
        layout, values = TEMPLATES[kind](ctx)
        label = label_with_spec(layout, OTHER, mid, "other_document", values)
        expect = {"calibration_group": "must_be_other", "other_risk": "none", "variant": variant,
                  "triage_action": values["triage_action"], "reclaim_class": "none"}
        docs = [MailDocument(layout, label, OTHER.key, kind, expect)]
        if kind == "invoice" and rng.random() < oc.pair_rate:
            docs[0].expect["calibration_group"] = "boundary_pair"
            docs.append(boundary.dunning_letter(cfg, mid, substream(cfg.seed, "other-pair", index), values, received))
        yield MailMatter("other", index, mid, received, docs)


def document(kind: str, rng: random.Random, received: date, heldout: bool, owner_id: str,
             expect: dict) -> MailDocument:
    """One ``other`` document of ``kind``, for mail that arrives outside the ``other`` stream (a
    foreign document in a claim's envelope, a panning seed in a thread). Its layout variant is
    drawn from ``rng`` as the stream draws it (held-out-only variants for held-out matters only);
    ``expect`` adds to the triage the kind calls for."""
    variants = [v for v in VARIANTS.get(kind, (kind,)) if heldout or v not in HELDOUT_ONLY.get(kind, ())]
    variant = rng.choice(variants)
    layout, values = TEMPLATES[kind](Ctx(rng, received, variant))
    label = label_with_spec(layout, OTHER, owner_id, "other_document", values)
    return MailDocument(layout, label, OTHER.key, kind, {
        "other_risk": "none", "variant": variant, "triage_action": values["triage_action"],
        "reclaim_class": "none", **expect})
