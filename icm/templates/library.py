"""The full attachment library (spec section 6a, phase 5).

Every attachment kind the claim world calls for renders as a document of its own, and so do the
optional supporting documents a claimant may send (declarations page, recorded statement, sworn
proof of loss, attorney letter, physician's report, summons and complaint).

As in the phase 3 core set (``icm.templates.attachments``), a document is labelled against the
claim schema with only the fields it prints; the rest are documented-absent. Its own entities
(report and case numbers, officers, providers, courts, speakers, line items) go in
``Doc.entities``, sidecar truth. Facts an attachment needs beyond the claim world (a fire
captain, a notary, a court's case number) come from a stream seeded by the claim and the kind,
so they never change the claim. Every agency, court, firm and facility is invented, and every
layout is our own: no real seal, caption or form number (spec section 12).
"""

from __future__ import annotations

import itertools
import random
from collections.abc import Callable
from datetime import timedelta

from ..render.layout import Doc, F, bullet, kv, line
from ..render.text import label_document, money
from ..rng import substream
from ..schema.labels import DocumentLabel
from ..schema.world import Attachment, Claim
from ..world import medical
from ..world import reference as ref
from ..world.sampler import _person, booked_on
from . import attachments
from .attachments import _base_values, _items_table

Rendered = "tuple[Doc, DocumentLabel] | None"


def _rng(claim: Claim, kind: str) -> random.Random:
    """A stream for one attachment's own facts, independent of every claim draw."""
    return substream(0, "attachment", claim.claim_number, claim.policy.number, kind)


def _city(address: str) -> str:
    """``"412 Elm Court, Greywater, WA 98123"`` -> ``"Greywater"``."""
    parts = [p.strip() for p in address.split(",")]
    return parts[1] if len(parts) > 2 else parts[0]


def _county(address: str) -> str:
    return _city(address).split()[0] + " County"


def _split(rng: random.Random, cents: int, parts: int) -> list[int]:
    """``cents`` in ``parts`` positive amounts that add up exactly."""
    parts = max(1, min(parts, cents // 100))
    cuts = sorted(rng.sample(range(1, cents), parts - 1)) if parts > 1 else []
    edges = [0, *cuts, cents]
    return [b - a for a, b in itertools.pairwise(edges)]


# --- authority reports ---------------------------------------------------------------------------

def fire_report(claim: Claim, attachment: Attachment) -> Rendered:
    rng = _rng(claim, "fire_report")
    department = f"{_city(claim.insured.address)} Fire Department"
    captain = f"Captain {_person(rng)}"
    alarm = f"{rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}"
    units = rng.sample(("Engine 3", "Engine 7", "Engine 12", "Ladder 2", "Ladder 5", "Rescue 1", "Battalion 4"), 3)
    d = Doc("fire_report", "form", title="Fire Incident Report")
    d.issuer = department
    d.line(department, role="letterhead")
    d.line("Office of the Fire Marshal", role="letterhead_sub")
    d.line("FIRE INCIDENT REPORT", role="title")
    d.blank()
    d.kv("Incident Number", attachment.reference or "")
    d.kv("Date of Incident", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Alarm Time", alarm)
    d.kv("Address", claim.loss.location, hint="wide")
    d.kv("Owner or Occupant", F("insured_party", claim.insured.name))
    d.kv("Units Responding", ", ".join(units))
    d.kv("Cause Classification", "Accidental")
    d.section("Narrative:").blocks.append(line(F("damages_description", claim.loss.description)))
    d.blank()
    d.kv("Officer in Charge", captain)
    d.line("Released to the property owner on request. Personal information of other persons is withheld.", role="note")
    d.entities = {"incident_number": attachment.reference, "department": department, "officer": captain,
                  "alarm_time": alarm, "units": units}
    values = _base_values(claim) | {
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "insured_party": claim.insured.name,
        "damages_description": claim.loss.description,
        "subject_matter": f"Fire department report of a fire at {claim.loss.location} on {claim.loss.date_of_loss.isoformat()}.",
        "keywords": [department, "Fire Incident Report"],
    }
    return d, label_document(d, claim, "fire_report", values)


def incident_report(claim: Claim, attachment: Attachment) -> Rendered:
    """The insured business's own record of what happened on its premises."""
    rng = _rng(claim, "incident_report")
    manager = _person(rng)
    witnesses = [_person(rng) for _ in range(rng.randint(0, 2))]
    involved = claim.claimant
    d = Doc("incident_report", "form", title="Incident Report")
    d.issuer = claim.insured.name
    d.line(F("insured_party", claim.insured.name), role="letterhead")
    d.line("Internal Incident Report", role="title")
    d.blank()
    d.kv("Date of Incident", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Location", claim.loss.location, hint="wide")
    d.kv("Person Involved", involved.name)
    d.kv("Contact Phone", involved.phone)
    d.section("What happened:").blocks.append(line(F("damages_description", claim.loss.description)))
    witness_list = d.section("Witnesses:", kind="list")
    for name in witnesses or ["None identified"]:
        witness_list.blocks.append(bullet(name))
    d.blank()
    d.kv("Report Prepared By", manager)
    d.kv("Title", "Store Manager")
    d.line("Prepared for the insurer. Not an admission of liability.", role="note")
    d.entities = {"prepared_by": manager, "person_involved": involved.name, "witnesses": witnesses}
    values = _base_values(claim) | {
        "insured_party": claim.insured.name,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "damages_description": claim.loss.description,
        "subject_matter": f"{claim.insured.name}'s incident report of {claim.loss.date_of_loss.isoformat()}.",
        "keywords": [claim.insured.name, "Incident Report"],
    }
    return d, label_document(d, claim, "incident_report", values)


# --- costs ---------------------------------------------------------------------------------------

ARTICLES = {
    "electronics": ("Laptop computer", "Tablet", "Television", "Game console", "Digital camera", "Headphones"),
    "jewelry": ("Gold necklace", "Diamond earrings", "Wristwatch", "Wedding band", "Pearl bracelet"),
    "contents": ("Sofa", "Area rug", "Bookshelf", "Clothing", "Kitchen appliances", "Bedding", "Dining chairs"),
}


def _articles_for(description: str) -> tuple[str, ...]:
    lowered = description.lower()
    return next((v for k, v in ARTICLES.items() if k in lowered), ARTICLES["contents"])


def contents_inventory(claim: Claim, attachment: Attachment) -> Rendered:
    """The claimant's list of lost or damaged articles, with age and value."""
    rng = _rng(claim, "contents_inventory")
    # Only lost or stolen contents: ``settle`` sends an inventory only with a claim that has some.
    items = [i for i in claim.line_items if "content" in i.description.lower() or "stolen" in i.description.lower()]
    d = Doc("contents_inventory", "form", title="Contents Inventory")
    d.issuer = claim.insured.name
    d.line("PERSONAL PROPERTY INVENTORY", role="title")
    d.blank()
    d.kv("Policyholder", F("insured_party", claim.insured.name))
    d.kv("Policy Number", F("policy_number", claim.policy.number))
    d.kv("Date of Loss", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Address", claim.insured.address, hint="wide")
    d.blank()
    table = d.section("Articles:", kind="table")
    rows = []
    for item in items:
        names = rng.sample(_articles_for(item.description), k=min(3, rng.randint(2, 3)))
        for name, cents in zip(names, _split(rng, item.amount_cents, len(names))):
            age = rng.randint(1, 9)
            table.blocks.append(kv(f"{name} ({age} yr)", money(cents), indent="  ", hint="money"))
            rows.append({"article": name, "age_years": age, "value": cents / 100})
    total = sum(i.amount_cents for i in items)
    d.kv("Total Value", money(total), hint="total")
    d.line("I declare this list is true and complete to the best of my knowledge.", role="note")
    d.line(claim.insured.name, role="signature")
    d.entities = {"articles": rows, "total": total / 100}
    values = _base_values(claim) | {
        "insured_party": claim.insured.name,
        "policy_number": claim.policy.number,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "subject_matter": f"Inventory of personal property lost or damaged on {claim.loss.date_of_loss.isoformat()}.",
        "keywords": ["Contents Inventory", claim.insured.name],
    }
    return d, label_document(d, claim, "contents_inventory", values)


def wage_statement(claim: Claim, attachment: Attachment) -> Rendered:
    """The employer's statement of the injured worker's earnings before the injury."""
    rng = _rng(claim, "wage_statement")
    det = claim.details
    weekly = int(float(det.get("weekly_wage", "$800.00").strip("$").replace(",", "")) * 100)
    payroll = _person(rng)
    d = Doc("wage_statement", "form", title="Wage Statement")
    d.issuer = claim.insured.name
    d.line(F("insured_party", claim.insured.name), role="letterhead")
    d.line("Payroll Department", role="letterhead_sub")
    d.line("STATEMENT OF EARNINGS", role="title")
    d.blank()
    d.kv("Employee", claim.claimant.name)
    d.kv("Job Title", det.get("job_title", ""))
    d.kv("Date of Hire", det.get("hire_date", ""))
    d.kv("Date of Injury", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.blank()
    table = d.section("Weekly gross earnings before the injury:", kind="table")
    weeks = []
    end = claim.loss.date_of_loss - timedelta(days=claim.loss.date_of_loss.weekday() + 1)
    for n in range(4):
        week_end = end - timedelta(days=7 * n)
        gross = weekly + rng.randint(-8, 8) * 500
        table.blocks.append(kv(f"Week ending {week_end.isoformat()}", money(gross), indent="  ", hint="money"))
        weeks.append({"week_ending": week_end.isoformat(), "gross": gross / 100})
    average = sum(round(w["gross"] * 100) for w in weeks) // 4
    d.kv("Average Weekly Wage", money(average), hint="total")
    d.kv("Certified By", payroll)
    d.entities = {"employee": claim.claimant.name, "weeks": weeks, "average_weekly_wage": average / 100,
                  "certified_by": payroll}
    values = _base_values(claim) | {
        "insured_party": claim.insured.name,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "subject_matter": f"Earnings of {claim.claimant.name} in the four weeks before the injury.",
        "keywords": [claim.insured.name, "Wage Statement"],
    }
    return d, label_document(d, claim, "wage_statement", values)


def travel_itinerary(claim: Claim, attachment: Attachment) -> Rendered:
    rng = _rng(claim, "travel_itinerary")
    det = claim.details
    booking = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    home, away = _city(claim.insured.address), claim.loss.location
    depart, back = det.get("departure", claim.loss.date_of_loss.isoformat()), det.get("return", "")
    airlines = ("Gatewood Air", "Northstar Regional", "Pellucid Airways")
    carrier = rng.choice(airlines)
    if det.get("vendor") in airlines:  # the trip was booked with the airline the claim names
        carrier = det["vendor"]
    d = Doc("travel_itinerary", "form", title="Travel Itinerary")
    # The airline issues the itinerary, never the claim's hotel or luggage shop.
    d.issuer = carrier
    d.line(d.issuer, role="letterhead")
    d.line("TRIP ITINERARY", role="title")
    d.blank()
    d.kv("Booking Reference", booking)
    d.kv("Traveler", F("insured_party", claim.insured.name))
    d.kv("Booked On", booked_on(claim).isoformat())
    d.blank()
    trip = d.section("Itinerary:", kind="list")
    segments = [f"{depart}  {carrier} {rng.randint(100, 2999)}  {home} to {away}"]
    if back:
        segments.append(f"{back}  {carrier} {rng.randint(100, 2999)}  {away} to {home}")
    for segment in segments:
        trip.blocks.append(bullet(segment))
    d.line("Fares are non-refundable except as stated in the fare rules.", role="note")
    d.entities = {"booking_reference": booking, "segments": segments, "issuer": d.issuer}
    values = _base_values(claim) | {
        "insured_party": claim.insured.name,
        "subject_matter": f"Itinerary for {claim.insured.name}'s trip to {away}.",
        "keywords": [d.issuer, "Itinerary", booking],
    }
    return d, label_document(d, claim, "travel_itinerary", values)


# --- evidence ------------------------------------------------------------------------------------

def photos(claim: Claim, attachment: Attachment) -> Rendered:
    """A photo sheet: damage photographs as labelled placeholders, with captions."""
    rng = _rng(claim, "photos")
    peril = ref.LINES[claim.lob].peril(claim.loss.peril)
    taken = claim.loss.date_of_loss + timedelta(days=rng.randint(0, max(0, (claim.date_filed - claim.loss.date_of_loss).days)))
    views = ("overview", "close-up", "from the left", "from the right", "detail")
    captions = [f"{item.description}: {rng.choice(views)}" for item in claim.line_items
                for _ in range(rng.randint(1, 2))][:8]
    d = Doc("photos", "form", title="Photo Sheet")
    d.issuer = claim.claimant.name
    d.line("PHOTOGRAPH LOG", role="title")
    d.blank()
    d.kv("Insured", F("insured_party", claim.insured.name))
    d.kv("Date of Loss", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Loss", peril.label)
    d.kv("Photos Taken", taken.isoformat())
    d.blank()
    sheet = d.section("Photographs:", kind="list")
    for n, caption in enumerate(captions, start=1):
        sheet.blocks.append(bullet(f"[Photo {n}] {caption}", prefix="  "))
    d.line("Photographs are on file with the original submission.", role="note")
    d.entities = {"photo_count": len(captions), "captions": captions, "taken": taken.isoformat()}
    values = _base_values(claim) | {
        "insured_party": claim.insured.name,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "subject_matter": f"{len(captions)} photographs of {peril.label.lower()} damage.",
        "keywords": ["Photographs", peril.label],
    }
    return d, label_document(d, claim, "photos", values)


# --- correspondence and legal --------------------------------------------------------------------

def demand_letter(claim: Claim, attachment: Attachment) -> Rendered:
    """The third-party claimant demands payment of their damages from the insured's carrier."""
    sender = claim.claimant
    d = Doc("demand_letter", "letter", title="Demand Letter")
    d.issuer = sender.name
    d.line(sender.name, role="letterhead")
    d.line(sender.address, role="letterhead_sub")
    d.blank()
    d.line(f"Date: {claim.date_filed.isoformat()}", role="dateline")
    d.line(F("insurer", claim.policy.carrier), role="address")
    d.line("Claims Department", role="address")
    d.blank()
    d.line(["RE: Damages caused by your insured, ", F("insured_party", claim.insured.name)], role="title")
    d.kv("Date of Incident", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.blank()
    d.line("To whom it may concern,", role="salutation")
    d.blank()
    d.line("I am writing to demand payment for the damages I suffered in the incident described below.")
    d.line(F("damages_description", claim.loss.description), role="quote")
    d.blank()
    _items_table(d, "My damages:", claim.line_items)
    d.kv("Total Demand", F("claimed_amount", money(claim.claimed_cents)), hint="total")
    d.blank()
    d.line("Please respond within thirty days.")
    d.line("Sincerely,", role="closing")
    d.line(sender.name, role="signature")
    d.entities = {"sender": sender.name, "items": [{"description": i.description, "amount": i.amount_cents / 100}
                                                   for i in claim.line_items]}
    values = _base_values(claim) | {
        "insurer": claim.policy.carrier,
        "insured_party": claim.insured.name,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "damages_description": claim.loss.description,
        "claimed_amount": claim.claimed_cents / 100,
        "subject_matter": f"{sender.name} demands {money(claim.claimed_cents)} for damages caused by {claim.insured.name}.",
        "keywords": ["Demand Letter", claim.policy.carrier, claim.insured.name],
    }
    return d, label_document(d, claim, "demand_letter", values)


def attorney_letter(claim: Claim, attachment: Attachment) -> Rendered:
    rng = _rng(claim, "attorney_letter")
    firm = rng.choice(ref.LAW_FIRMS)
    lawyer = _person(rng)
    d = Doc("attorney_letter", "letter", title="Letter of Representation")
    d.issuer = firm
    d.line(firm, role="letterhead")
    d.line("Attorneys at Law", role="letterhead_sub")
    d.blank()
    d.line(f"Date: {claim.date_filed.isoformat()}", role="dateline")
    d.line(F("insurer", claim.policy.carrier), role="address")
    d.line("Claims Department", role="address")
    d.blank()
    d.line("RE: Letter of representation", role="title")
    d.kv("Our Client", claim.claimant.name)
    d.kv("Your Insured", F("insured_party", claim.insured.name))
    d.kv("Date of Incident", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.blank()
    d.line("Dear Claims Representative,", role="salutation")
    d.line(f"This office represents {claim.claimant.name} for injuries sustained in the incident above. "
           "Please direct all further communication about this matter to this office, and do not contact our "
           "client directly. Please preserve all records, video and statements relating to the incident.")
    d.blank()
    d.line("Very truly yours,", role="closing")
    d.line(lawyer, role="signature")
    d.line(f"{lawyer}, Esq.")
    d.entities = {"firm": firm, "attorney": lawyer, "client": claim.claimant.name}
    values = _base_values(claim) | {
        "insurer": claim.policy.carrier,
        "insured_party": claim.insured.name,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "subject_matter": f"{firm} represents {claim.claimant.name} in a claim against {claim.insured.name}.",
        "keywords": [firm, "Letter of Representation", claim.policy.carrier],
    }
    return d, label_document(d, claim, "attorney_letter", values)


def summons_complaint(claim: Claim, attachment: Attachment) -> Rendered:
    """An excerpt of the summons and complaint served on the insured, forwarded with the claim."""
    rng = _rng(claim, "summons_complaint")
    court = f"Circuit Court of {_county(claim.claimant.address)}"
    filed = claim.loss.date_of_loss + timedelta(days=rng.randint(0, max(0, (claim.date_filed - claim.loss.date_of_loss).days)))
    case = f"{filed.year}-CV-{rng.randint(1000, 99999):05d}"
    firm = rng.choice(ref.LAW_FIRMS)
    d = Doc("summons_complaint", "report", title="Summons and Complaint")
    d.issuer = court
    d.line(court.upper(), role="letterhead")
    d.line("Civil Division", role="letterhead_sub")
    d.blank()
    d.kv("Plaintiff", claim.claimant.name)
    d.kv("Defendant", F("insured_party", claim.insured.name))
    d.kv("Case Number", case)
    d.kv("Date Filed", filed.isoformat())
    d.blank()
    d.line("SUMMONS", role="title")
    d.line("You are being sued. You must file a written answer with this court within thirty days after this "
           "summons is served on you. If you do not, judgment may be entered against you by default.")
    d.blank()
    d.line("COMPLAINT FOR DAMAGES (EXCERPT)", role="title")
    d.line(["1. On ", F("date_of_loss", claim.loss.date_of_loss.isoformat()),
            f", at {claim.loss.location}, the following occurred:"])
    d.line(F("damages_description", claim.loss.description), role="quote")
    d.line("2. Defendant owed Plaintiff a duty of reasonable care and breached that duty.")
    d.line("3. As a direct result, Plaintiff suffered bodily injury, medical expense and lost earnings.")
    d.line("WHEREFORE, Plaintiff demands judgment against Defendant in an amount to be proven at trial.")
    d.blank()
    d.kv("Attorney for Plaintiff", firm)
    d.entities = {"court": court, "case_number": case, "filed": filed.isoformat(), "plaintiff": claim.claimant.name,
                  "plaintiff_counsel": firm}
    values = _base_values(claim) | {
        "insured_party": claim.insured.name,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "damages_description": claim.loss.description,
        "subject_matter": f"{claim.claimant.name} v. {claim.insured.name}, case {case}: summons and complaint.",
        "keywords": [court, "Summons", "Complaint", case],
    }
    return d, label_document(d, claim, "summons_complaint", values)


def sworn_proof_of_loss(claim: Claim, attachment: Attachment) -> Rendered:
    rng = _rng(claim, "sworn_proof_of_loss")
    notary = _person(rng)
    commission = f"NC-{rng.randint(100000, 999999)}"
    peril = ref.LINES[claim.lob].peril(claim.loss.peril)
    d = Doc("sworn_proof_of_loss", "form", title="Sworn Statement in Proof of Loss")
    d.issuer = claim.insured.name
    d.line("SWORN STATEMENT IN PROOF OF LOSS", role="title")
    d.blank()
    d.kv("Insurer", F("insurer", claim.policy.carrier))
    d.kv("Policy Number", F("policy_number", claim.policy.number))
    d.kv("Insured", F("insured_party", claim.insured.name))
    d.kv("Date of Loss", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Cause of Loss", peril.label)
    d.kv("Location", claim.loss.location, hint="wide")
    d.blank()
    _items_table(d, "Loss and damage:", claim.line_items)
    d.kv("Amount Claimed", F("claimed_amount", money(claim.claimed_cents)), hint="total")
    d.blank()
    d.line("The insured states that the loss did not originate by any act, design or procurement of the insured, "
           "that nothing has been done to void the policy, and that the statements above are true.")
    d.line(claim.insured.name, role="signature")
    d.blank()
    d.line(f"Subscribed and sworn to before me on {claim.date_filed.isoformat()}.")
    d.kv(rng.choice(ref.NOTARY_TITLES), notary)
    d.kv("Commission Number", commission)
    d.entities = {"notary": notary, "commission_number": commission, "sworn_on": claim.date_filed.isoformat()}
    values = _base_values(claim) | {
        "insurer": claim.policy.carrier,
        "policy_number": claim.policy.number,
        "insured_party": claim.insured.name,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "claimed_amount": claim.claimed_cents / 100,
        "subject_matter": f"Sworn proof of a {peril.label.lower()} loss of {money(claim.claimed_cents)}.",
        "keywords": ["Proof of Loss", claim.policy.carrier, peril.label],
    }
    return d, label_document(d, claim, "sworn_proof_of_loss", values)


# --- transcripts ---------------------------------------------------------------------------------

def recorded_statement(claim: Claim, attachment: Attachment) -> Rendered:
    """An excerpt of the recorded statement the adjuster took: the insured's own account, or the
    insured business's manager's."""
    rng = _rng(claim, "recorded_statement")
    business = claim.insured.kind == "business"
    speaker = _person(rng) if business else claim.insured.name
    room = max(0, min(3, (claim.decision_date - claim.date_filed).days))
    taken = claim.date_filed + timedelta(days=rng.randint(0, room))
    account = claim.loss.description
    if not business:
        account = account.replace("The insured vehicle", "My car").replace("the insured vehicle", "my car")
    d = Doc("recorded_statement", "report", title="Recorded Statement")
    d.issuer = claim.policy.carrier
    d.line(F("insurer", claim.policy.carrier), role="letterhead")
    d.line("Claims Department", role="letterhead_sub")
    d.line("RECORDED STATEMENT (TRANSCRIPT EXCERPT)", role="title")
    d.blank()
    d.kv("Claim Number", F("claim_number", claim.claim_number))
    d.kv("Insured", F("insured_party", claim.insured.name))
    d.kv("Date of Loss", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Statement Of", speaker + (f", on behalf of {claim.insured.name}" if business else ""))
    d.kv("Taken By", claim.adjuster)
    d.kv("Date Taken", taken.isoformat())
    d.blank()
    adj, you = "Q", "A"
    turns = [
        (adj, "This call is being recorded. Do I have your permission to record it?"),
        (you, "Yes, you do."),
        (adj, "Please state your name for the record."),
        (you, speaker + "."),
        (adj, "In your own words, what happened?"),
        (you, account),
        (adj, "Was anyone else present?"),
        (you, rng.choice(("No, nobody else.", "A couple of people saw it.", "Not that I know of."))),
        (adj, "Is there anything else you would like to add?"),
        (you, rng.choice(("No, that is everything.", "Only that I sent the documents you asked for."))),
    ]
    for who, said in turns:
        d.line(f"{who}: {said}")
    d.line("[End of excerpt]", role="note")
    d.entities = {"speakers": [claim.adjuster, speaker], "taken": taken.isoformat(),
                  "turns": len(turns)}
    values = _base_values(claim) | {
        "insurer": claim.policy.carrier,
        "claim_number": claim.claim_number,
        "insured_party": claim.insured.name,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "subject_matter": f"Recorded statement of {speaker} about the loss of {claim.loss.date_of_loss.isoformat()}.",
        "keywords": ["Recorded Statement", claim.policy.carrier, speaker],
    }
    return d, label_document(d, claim, "recorded_statement", values)


# --- medical -------------------------------------------------------------------------------------

DIAGNOSES = {
    "premises_injury": "Sprain and contusion; fracture ruled out or confirmed by imaging",
    "products_injury": "Partial-thickness burns",
    "employee_injury": "Lumbar strain",
}


def physician_report(claim: Claim, attachment: Attachment) -> Rendered:
    rng = _rng(claim, "physician_report")
    det = claim.details
    provider = det["medical_provider"]
    doctor = f"{_person(rng)}, MD"
    workers_comp = claim.lob == "workers_comp"
    health = ref.LINES[claim.lob].claim_type == "health"
    span = max(0, (claim.date_filed - claim.loss.date_of_loss).days)
    seen = claim.loss.date_of_loss + timedelta(days=rng.randint(0, span))
    if health:  # the claim's first diagnosis code, in our own words
        diagnosis = medical.ICD10_TEXT[det["diagnosis_codes"].split(",")[0]]
    else:
        diagnosis = (f"Strain of the {det['body_part']}" if workers_comp and "body_part" in det
                     else DIAGNOSES.get(claim.loss.peril, "Soft-tissue injury"))
    off_until = seen + timedelta(days=rng.randint(3, 28))
    status = rng.choice((f"Off work until {off_until.isoformat()}", f"Modified duty until {off_until.isoformat()}",
                         "Released to full duty"))
    d = Doc("physician_report", "report", title="Physician's Report")
    d.issuer = provider
    d.line(provider, role="letterhead")
    d.line("Department of Clinical Services" if health else "Department of Occupational and Emergency Medicine",
           role="letterhead_sub")
    d.line("ATTENDING PHYSICIAN'S REPORT", role="title")
    d.blank()
    d.kv("Patient", claim.claimant.name)
    d.kv("Date of Service" if health else "Date of Injury", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Date Seen", seen.isoformat())
    if workers_comp:
        d.kv("Employer", F("insured_party", claim.insured.name))
    d.kv("Diagnosis", diagnosis, hint="wide")
    if not health:
        d.kv("Work Status", status)
    d.kv("Next Visit", (seen + timedelta(days=rng.randint(7, 21))).isoformat())
    d.blank()
    d.kv("Attending Physician", doctor)
    d.line("This report states the physician's findings on the date seen.", role="note")
    d.entities = {"provider": provider, "physician": doctor, "patient": claim.claimant.name,
                  "seen": seen.isoformat(), "diagnosis": diagnosis} | ({} if health else {"work_status": status})
    values = _base_values(claim) | {
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "subject_matter": (f"Physician's report on {claim.claimant.name}'s care on {claim.loss.date_of_loss.isoformat()}."
                           if health else
                           f"Physician's report on {claim.claimant.name}'s injury of {claim.loss.date_of_loss.isoformat()}."),
        "keywords": [provider, "Physician's Report", diagnosis],
    }
    if workers_comp:
        values["insured_party"] = claim.insured.name
    return d, label_document(d, claim, "physician_report", values)


# --- identity and status -------------------------------------------------------------------------

def death_certificate(claim: Claim, attachment: Attachment) -> Rendered:
    rng = _rng(claim, "death_certificate")
    county = _county(claim.insured.address)
    office = f"{county} Office of Vital Records"
    registrar = _person(rng)
    number = f"DC-{claim.loss.date_of_loss.year}-{rng.randint(100000, 999999)}"
    # Registered before the claim that encloses a certified copy was filed.
    registered = min(claim.loss.date_of_loss + timedelta(days=rng.randint(2, 6)), claim.date_filed)
    manner = {"natural_causes": "Natural", "accidental_death": "Accident", "suicide_exclusion_period": "Suicide",
              "hazardous_aviation": "Accident"}.get(claim.loss.peril, "Pending investigation")
    d = Doc("death_certificate", "form", title="Certificate of Death")
    d.issuer = office
    d.line(office, role="letterhead")
    d.line("CERTIFICATE OF DEATH (CERTIFIED COPY)", role="title")
    d.blank()
    d.kv("Certificate Number", number)
    d.kv("Decedent", F("insured_party", claim.insured.name))
    d.kv("Date of Birth", claim.details.get("date_of_birth", ""))
    d.kv("Date of Death", F("date_of_loss", claim.loss.date_of_loss.isoformat()))
    d.kv("Place of Death", claim.loss.location, hint="wide")
    d.kv("Manner of Death", manner)
    d.section("Circumstances:").blocks.append(line(F("damages_description", claim.loss.description)))
    d.blank()
    d.kv("Informant", f"{claim.claimant.name} ({claim.details.get('relationship', 'relative')})")
    d.kv("Date Registered", registered.isoformat())
    d.kv("Registrar", registrar)
    d.line("Certified to be a true copy of the record on file.", role="note")
    d.entities = {"certificate_number": number, "office": office, "registrar": registrar, "manner": manner,
                  "registered": registered.isoformat()}
    values = _base_values(claim) | {
        "insured_party": claim.insured.name,
        "date_of_loss": claim.loss.date_of_loss.isoformat(),
        "damages_description": claim.loss.description,
        "subject_matter": f"Certified death certificate of {claim.insured.name}.",
        "keywords": [office, "Death Certificate", manner],
    }
    return d, label_document(d, claim, "death_certificate", values)


def beneficiary_form(claim: Claim, attachment: Attachment) -> Rendered:
    rng = _rng(claim, "beneficiary_form")
    contingent = _person(rng)
    d = Doc("beneficiary_form", "form", title="Beneficiary Designation")
    d.issuer = claim.policy.carrier
    d.line(F("insurer", claim.policy.carrier), role="letterhead")
    d.line("BENEFICIARY DESIGNATION", role="title")
    d.blank()
    d.kv("Policy Number", F("policy_number", claim.policy.number))
    d.kv("Insured", F("insured_party", claim.insured.name))
    d.blank()
    primary = d.section("Primary beneficiary:", kind="table")
    primary.blocks.append(kv(f"{claim.claimant.name} ({claim.details.get('relationship', 'relative')})", "100%", indent="  "))
    second = d.section("Contingent beneficiary:", kind="table")
    second.blocks.append(kv(contingent, "100%", indent="  "))
    d.blank()
    d.line("I revoke any earlier designation and name the beneficiaries above.")
    d.line(claim.insured.name, role="signature")
    d.kv("Date Signed", claim.policy.effective.isoformat())
    d.entities = {"primary": claim.claimant.name, "relationship": claim.details.get("relationship"),
                  "contingent": contingent, "signed": claim.policy.effective.isoformat()}
    values = _base_values(claim) | {
        "insurer": claim.policy.carrier,
        "policy_number": claim.policy.number,
        "insured_party": claim.insured.name,
        "subject_matter": f"{claim.insured.name} names {claim.claimant.name} primary beneficiary.",
        "keywords": ["Beneficiary Designation", claim.policy.carrier],
    }
    return d, label_document(d, claim, "beneficiary_form", values)


def declarations_page(claim: Claim, attachment: Attachment) -> Rendered:
    policy = claim.policy
    line_ = ref.LINES[claim.lob]
    d = Doc("declarations_page", "form", title="Policy Declarations")
    d.issuer = policy.carrier
    d.line(F("insurer", policy.carrier), role="letterhead")
    d.line(f"{line_.title} Policy", role="letterhead_sub")
    d.line("DECLARATIONS", role="title")
    d.blank()
    d.kv("Policy Number", F("policy_number", policy.number))
    d.kv("Named Insured", F("insured_party", claim.insured.name))
    d.kv("Mailing Address", claim.insured.address, hint="wide")
    d.kv("Policy Period", f"{policy.effective.isoformat()} to {policy.expiration.isoformat()}")
    d.kv("Agency", policy.agency)
    d.blank()
    cov = d.section("Coverage:", kind="table")
    cov.blocks.append(kv("Coverage", policy.coverage.name, indent="  ", hint="wide"))
    cov.blocks.append(kv("Limit of Liability", money(policy.coverage.limit_cents), indent="  ", hint="money"))
    cov.blocks.append(kv("Deductible", money(policy.coverage.deductible_cents), indent="  ", hint="money"))
    covered = d.section("Covered causes of loss:", kind="list")
    for key in policy.coverage.covered_perils:
        covered.blocks.append(bullet(line_.peril(key).label))
    d.line("This page is part of your policy. Read the policy for its full terms and exclusions.", role="note")
    d.entities = {"policy_period": [policy.effective.isoformat(), policy.expiration.isoformat()],
                  "agency": policy.agency, "limit": policy.coverage.limit_cents / 100,
                  "deductible": policy.coverage.deductible_cents / 100}
    values = _base_values(claim) | {
        "insurer": policy.carrier,
        "policy_number": policy.number,
        "insured_party": claim.insured.name,
        "subject_matter": f"Declarations of {line_.title.lower()} policy {policy.number}.",
        "keywords": [policy.carrier, "Declarations", line_.title],
    }
    return d, label_document(d, claim, "declarations_page", values)


#: Kinds this module renders.
TEMPLATES: dict[str, Callable[[Claim, Attachment], tuple[Doc, DocumentLabel] | None]] = {
    "fire_report": fire_report,
    "incident_report": incident_report,
    "contents_inventory": contents_inventory,
    "wage_statement": wage_statement,
    "travel_itinerary": travel_itinerary,
    "photos": photos,
    "demand_letter": demand_letter,
    "attorney_letter": attorney_letter,
    "summons_complaint": summons_complaint,
    "sworn_proof_of_loss": sworn_proof_of_loss,
    "recorded_statement": recorded_statement,
    "physician_report": physician_report,
    "death_certificate": death_certificate,
    "beneficiary_form": beneficiary_form,
    "declarations_page": declarations_page,
}
#: Every attachment kind that renders as a document.
ALL = attachments.TEMPLATES | TEMPLATES
#: Attachments that state the policy number, or an amount claimed, as part of what they are.
STATES_POLICY = frozenset({"contents_inventory", "sworn_proof_of_loss", "beneficiary_form", "declarations_page"})
STATES_AMOUNT = frozenset({"demand_letter", "sworn_proof_of_loss"})
