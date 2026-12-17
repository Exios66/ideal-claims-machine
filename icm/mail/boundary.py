"""The other bin's calibration groups beyond ``must_be_other`` (scope doc, stack 12).

``other`` is the last resort, so a classifier must not send a document there because it looks
odd. These documents carry what a weak classifier mistakes for ``other`` while fitting a named
class, and each records what triage of the bin must do if one lands there anyway: reclaim it to
its class, with that class's full labels.

- **must_not_be_other** (``other_risk: high``):
  - ``claim_note``: a terse note from an insured (a policy number, a date, an amount, a name):
    an ``insurance_claim`` however short.
  - ``invoice_email``: an email whose body is mostly an invoice, sent to ask for payment:
    ``correspondence``, not the invoice it quotes.
- **boundary_pair**: an invoice (``other``) arriving with its dunning letter
  (``correspondence``, subclass ``demand``) from the same vendor, about the same invoice
  number and amount. Same matter, two classes: the pair measures where the line is drawn.
"""

from __future__ import annotations

import random
from datetime import date, timedelta

from ..classes.registry import CORRESPONDENCE
from ..render.layout import Doc, F
from ..render.text import label_document, label_with_spec, money
from ..rng import substream
from ..templates.attachments import _base_values
from ..world import reference as ref
from ..world.sampler import sample_claim
from . import topics, world
from .matter import MailDocument

#: Claim indices for the notes' claim worlds: far from any dataset's claims and from the strays'.
NOTE_BASE = 800_000

HARD_POSITIVES = ("claim_note", "invoice_email")


#: Both boundary documents ask for payment of an invoice: about finance, with no tone line.
FIXED_LABELS = {"content_topic": "finance_earnings", "sentiment_label": "neutral"}


def _evidence(cue: str, d: Doc) -> dict:
    """The topic's printed cue, and no tone sentence (neutral)."""
    from ..render.to_text import render_text

    assert cue in render_text(d).text()
    return topics.evidence(cue, None)


def _reclaim(doc_class: str, group: str, risk: str) -> dict:
    return {"calibration_group": group, "other_risk": risk, "triage_action": "reclaim", "reclaim_class": doc_class}


def claim_note(cfg, index: int, matter_id: str, rng: random.Random) -> MailDocument:
    # A Medicare matter is one CMS record, never a note: draw among the weighted claim-file lines.
    lines = sorted(k for k in cfg.lob_weights if not ref.LINES[k].cms_table)
    lob = rng.choice(lines or sorted(k for k in type(cfg).model_fields["lob_weights"].default
                                     if not ref.LINES[k].cms_table))
    claim = sample_claim(substream(cfg.seed, "note-claim", index), NOTE_BASE + index, lob, cfg.as_of_date)
    peril = ref.LINES[lob].peril(claim.loss.peril)
    written = claim.date_filed
    d = Doc("claim_note", "letter", title="Note")
    d.issuer = claim.insured.name
    d.line(written.isoformat())
    d.line(["To ", F("insurer", claim.policy.carrier), " -"])
    d.line(["Re policy ", F("policy_number", claim.policy.number)])
    d.line([f"{peril.label} on ", F("date_of_loss", claim.loss.date_of_loss.isoformat()), ". Estimate ",
            F("claimed_amount", money(claim.claimed_cents)), "."])
    d.line("Pls call me back about the claim.")
    d.line(["- ", F("insured_party", claim.insured.name)], role="signature")
    values = _base_values(claim, intent="claim_filing") | {
        "insurer": claim.policy.carrier, "policy_number": claim.policy.number,
        "date_of_loss": claim.loss.date_of_loss.isoformat(), "claimed_amount": claim.claimed_cents / 100,
        "insured_party": claim.insured.name,
        "subject_matter": f"Terse note from {claim.insured.name} reporting a {peril.label.lower()} loss.",
        "keywords": [claim.policy.carrier, "Claim note"],
    }
    label = label_document(d, claim, "claim_note", values).model_copy(update={"claim_id": matter_id})
    from ..schema import contract

    return MailDocument(d, label, contract.DOC_TYPE, contract.subclass_for(lob),
                        _reclaim(contract.DOC_TYPE, "must_not_be_other", "high"))


def _email(d: Doc, sender: str, sender_addr: str, to: str, to_addr: str, sent: date, subject: str) -> None:
    d.kv("From", [F("sender", sender), f" <{sender_addr}>"])
    d.kv("To", [F("recipient", to), f" <{to_addr}>"])
    d.kv("Date", F("communication_date", sent.isoformat()))
    d.kv("Subject", subject)
    d.blank()


def invoice_email(cfg, index: int, matter_id: str, rng: random.Random) -> MailDocument:
    vendor = world.vendor(rng)
    clerk, to = world.person(rng), world.person(rng)
    sent = cfg.as_of_date - timedelta(days=rng.randint(1, 40))
    number = f"INV-{rng.randint(10000, 99999)}"
    total = rng.randint(80, 2400) * 100 + rng.choice((0, 50, 99))
    due = sent + timedelta(days=14)
    ask = f"Please approve payment of invoice {number} by {due.isoformat()}"
    d = Doc("invoice_email", "letter", title="Email")
    d.issuer = vendor.name
    _email(d, clerk, f"billing@{vendor.domain}", to, f"{world.slug(to)}@mail.example", sent,
           f"Invoice {number} for your approval")
    d.line(f"Hello {to.split()[0]},")
    d.line(f"Our invoice is below for the services delivered last month. The amount due is {money(total)}.")
    d.line(f"Invoice number: {number}")
    d.line(f"Bill to: {to}")
    d.line(f"Amount due: {money(total)}")
    d.line(f"Due date: {due.isoformat()}")
    d.blank()
    d.line(F("action_items", ask))
    d.line(f"Thanks, {clerk}, {vendor.name}", role="signature")
    values = {"sender": clerk, "recipient": to, "additional_recipients": [], "communication_type": "email",
              "communication_date": sent.isoformat(), "demand_amount": None, "action_items": [ask],
              "urgency": "routine", "intent": "request",
              "subject_matter": f"Email from {vendor.name} asking {to} to approve invoice {number}.",
              "keywords": [vendor.name, "Invoice approval"], **FIXED_LABELS}
    label = label_with_spec(d, CORRESPONDENCE, matter_id, "email", values)
    return MailDocument(d, label, CORRESPONDENCE.key, "email",
                        _reclaim(CORRESPONDENCE.key, "must_not_be_other", "high"),
                        evidence=_evidence("invoice", d))


def dunning_letter(cfg, matter_id: str, rng: random.Random, invoice_values: dict, received: date) -> MailDocument:
    """The demand that follows an unpaid invoice: same vendor, number and amount, sent after the
    invoice's due date has passed (and no earlier than the invoice arrived)."""
    vendor, to = invoice_values["issuer"], invoice_values["recipient"]
    number, amount = invoice_values["reference_number"], invoice_values["total_amount"]
    collector = world.person(rng)
    due = date.fromisoformat(invoice_values["due_date"])
    sent = max(received, due) + timedelta(days=rng.randint(1, 10))
    cents = round(amount * 100)
    urgent = rng.random() < 0.5
    urgency = "urgent" if urgent else "time-sensitive"
    cue = ("FINAL NOTICE. Your account will be referred to collections in 10 days."
           if urgent else "Please remit within 15 days to avoid a late fee.")
    ask = f"Remit {money(cents)} for invoice {number}"
    d = Doc("dunning_letter", "letter", title="Payment demand")
    d.issuer = vendor
    d.line(F("sender", vendor), role="letterhead")
    d.line(F("communication_date", sent.isoformat()))
    d.line(F("recipient", to), role="address")
    d.blank()
    d.line(f"Re: Invoice {number}", role="title")
    d.line(["Our records show a balance of ", F("demand_amount", money(cents)),
            f" on invoice {number}, now past its due date."])
    d.line(cue)
    d.line(F("action_items", ask))
    d.blank()
    d.line("Sincerely,", role="closing")
    d.line(f"{collector}, Accounts Receivable", role="signature")
    values = {"sender": vendor, "recipient": to, "additional_recipients": [], "communication_type": "demand",
              "communication_date": sent.isoformat(), "demand_amount": amount, "action_items": [ask],
              "urgency": urgency, "intent": "payment_demand",
              "subject_matter": f"Demand from {vendor} for payment of invoice {number}.",
              "keywords": [vendor, "Payment demand"], **FIXED_LABELS}
    label = label_with_spec(d, CORRESPONDENCE, matter_id, "dunning_letter", values)
    return MailDocument(d, label, CORRESPONDENCE.key, "demand",
                        {"calibration_group": "boundary_pair", "other_risk": "medium", "triage_action": "reclaim",
                         "reclaim_class": CORRESPONDENCE.key},
                        evidence=_evidence("balance of", d))
