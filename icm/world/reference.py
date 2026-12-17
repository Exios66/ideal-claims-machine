"""Reference data for the claim world. Every name here is invented.

Phone numbers use the reserved 555-01xx range and e-mail uses example.com,
so no generated contact detail can reach a real person.
"""

from __future__ import annotations

from dataclasses import dataclass, field

CARRIERS = (
    # (name, claim number pattern, policy number pattern); {y}=year, {n}=serial, {L}=line code
    ("Harborlight Mutual Insurance Company", "HL-{y}-{n:07d}", "HLM{L}{n:08d}"),
    ("Cedar Ridge Casualty Company", "CR{y2}{L}{n:06d}", "CRC-{L}-{n:07d}"),
    ("Northgate Assurance Group", "{y}-{L}-{n:06d}", "NG{n:09d}"),
    ("Bluewater Fidelity Insurance", "BWF{n:08d}", "{L}-{n:07d}-BW"),
    ("Prairie Standard Insurance Company", "PS-{L}{n:07d}", "PSI {n:08d}"),
    ("Summit Lantern Indemnity", "SLI/{y2}/{n:06d}", "SL-{y2}-{n:07d}"),
    ("Old Quarry Mutual", "OQ{y}{n:06d}", "OQM-{n:08d}-{L}"),
    ("Tidewater Commonwealth Insurance", "TC-{n:08d}", "TCI{L}{n:07d}"),
)
AGENCIES = (
    "Maple Street Insurance Agency", "Kestrel & Row Insurance Services", "Four Corners Agency",
    "Lakeshore Independent Agents", "Brightwell Insurance Partners", "Stonebridge Agency Group",
)
FIRST_NAMES = (
    "Amara", "Benjamin", "Carmen", "Darnell", "Elena", "Farid", "Grace", "Hiroshi", "Imani", "Jacob",
    "Keisha", "Liam", "Mei", "Nikhil", "Olivia", "Pablo", "Quinn", "Rosa", "Samuel", "Tanya",
    "Umar", "Valerie", "Wei", "Ximena", "Yusuf", "Zoe", "Andre", "Bridget", "Caleb", "Deepa",
)
LAST_NAMES = (
    "Abernathy", "Baptiste", "Castellano", "Delacroix", "Eastwood", "Fontaine", "Guerrero", "Halloran",
    "Ishikawa", "Jankowski", "Kowalczyk", "Lindqvist", "Montgomery", "Nakamura", "Okafor", "Pemberton",
    "Quintero", "Rasmussen", "Santangelo", "Thibodeaux", "Underhill", "Vasquez", "Whitcombe", "Yamamoto",
    "Zielinski", "Ashworth", "Bellamy", "Carrington", "Dunmore", "Ellsworth",
)
BUSINESSES = (
    "Copperline Bakery LLC", "Fernhill Hardware Inc.", "Larkspur Fitness Studio", "Redfern Auto Detailing LLC",
    "Saltmarsh Coffee Roasters", "Wrenfield Property Management", "Harrow & Pike Restaurant Group",
    "Juniper Lane Daycare Inc.", "Millrace Landscaping LLC", "Oakhollow Dental Supply Co.",
)
STREETS = (
    "Alder Street", "Birchwood Avenue", "Canal Road", "Dogwood Lane", "Elm Court", "Foundry Street",
    "Granite Way", "Hawthorne Drive", "Ironwood Terrace", "Juniper Place", "Kingfisher Road", "Linden Boulevard",
)
CITIES = (
    ("Ashford Falls", "OH", "44"), ("Briar Glen", "PA", "17"), ("Cobalt Springs", "CO", "80"),
    ("Dunmore Heights", "NC", "27"), ("Eastlake Crossing", "MI", "48"), ("Fairhaven Mills", "GA", "30"),
    ("Greywater", "WA", "98"), ("Hollis Landing", "TX", "75"), ("Ironbridge", "IL", "60"),
    ("Jasper Point", "AZ", "85"),
)

ATTACHMENT_LABELS = {
    "claim_form": "Signed claim form",
    "repair_estimate": "Repair estimate",
    "police_report": "Police report",
    "fire_report": "Fire department incident report",
    "contractor_estimate": "Contractor estimate",
    "contents_inventory": "Contents inventory",
    "photos": "Photographs of damage",
    "incident_report": "Incident report",
    "medical_bill": "Medical bill",
    "receipts": "Receipts",
    "demand_letter": "Demand letter",
    "wage_statement": "Wage statement",
    "death_certificate": "Certified death certificate",
    "beneficiary_form": "Beneficiary designation",
    "travel_itinerary": "Travel itinerary",
    # Optional supporting documents (phase 5): sent with some claims, never required.
    "declarations_page": "Policy declarations page",
    "recorded_statement": "Recorded statement transcript",
    "sworn_proof_of_loss": "Sworn statement in proof of loss",
    "attorney_letter": "Attorney letter of representation",
    "physician_report": "Physician's report",
    "summons_complaint": "Summons and complaint",
}

#: Injury perils: a physician reports on them.
INJURY_PERILS = frozenset({"premises_injury", "products_injury", "employee_injury"})

#: Per line: optional supporting documents a claimant may send, with the chance of each and
#: the perils it belongs to (None: any peril of the line). Never required, so the rules never
#: read them; the claim form lists them like any other document sent.
OPTIONAL_DOCUMENTS: dict[str, tuple[tuple[str, float, frozenset[str] | None], ...]] = {
    "auto": (("declarations_page", 0.3, None), ("recorded_statement", 0.3, None)),
    "property": (("declarations_page", 0.3, None), ("sworn_proof_of_loss", 0.35, None)),
    "liability": (("recorded_statement", 0.35, None), ("attorney_letter", 0.35, INJURY_PERILS),
                  ("physician_report", 0.35, INJURY_PERILS), ("summons_complaint", 0.15, INJURY_PERILS),
                  ("demand_letter", 0.3, None)),
    "workers_comp": (("physician_report", 0.5, None),),
    "life": (("declarations_page", 0.3, None),),
    "travel": (("declarations_page", 0.3, None),),
    "health_professional": (("physician_report", 0.3, None),),
    "health_institutional": (("physician_report", 0.3, None),),
}

#: Line items a medical provider bills for; an itemised medical bill lists these.
MEDICAL_ITEMS = frozenset({
    "Emergency room treatment", "Follow-up medical care", "Medical treatment", "Physical therapy",
    "Prescription medication", "Surgical repair", "Diagnostic imaging",
    # Commercial health lines (health_professional, health_institutional).
    "Office visit", "Laboratory panel", "Specialist consultation", "Minor procedure", "Room and board",
    "Pharmacy", "Laboratory", "Operating room services", "Outpatient surgery facility fee", "Anesthesia",
    "Recovery room",
})

# Line-specific reference data (Layer B), all invented.
VEHICLE_MAKES = (
    ("Larkfield", ("Sedan LX", "Tourer", "Compact S")), ("Ostrander", ("Ridgeline 4x4", "Metro", "Wagon")),
    ("Velloria", ("GT Coupe", "Crossover", "Hatch")), ("Brennick", ("Pickup HD", "Utility", "Van")),
)
REPAIR_SHOPS = ("Quarry Road Collision Center", "Fenwick Auto Body & Glass", "Two Rivers Paint and Body",
                "Northside Collision Works", "Ridgeback Auto Repair")
CONTRACTORS = ("Keystone Restoration Services", "Hearthline Builders LLC", "Graywell Roofing & Exteriors",
               "Drymark Water Mitigation", "Copperleaf Construction Co.")
MEDICAL_PROVIDERS = ("Riverside Commons Medical Center", "Lantern Hill Urgent Care", "Mercy Vale Orthopedic Group",
                     "Westbrook Family Clinic", "Saint Anselm Regional Hospital")
#: Hospitals: an institutional health claim's facility is its medical provider, and a facility that bills
#: a stay is one that has beds.
HOSPITALS = ("Riverside Commons Medical Center", "Saint Anselm Regional Hospital", "Harlow Bridge General Hospital",
             "Cedar Ford University Hospital", "Marrow Lake Community Hospital")
JOB_TITLES = ("Warehouse associate", "Line cook", "Delivery driver", "Machine operator", "Retail clerk",
              "Maintenance technician", "Home health aide", "Carpenter")
BODY_PARTS = ("lower back", "right shoulder", "left knee", "right wrist", "left hand", "neck")
RELATIONSHIPS = ("spouse", "child", "sibling", "parent", "domestic partner")
LAW_FIRMS = ("Halvorsen & Pike LLP", "Ostrowski Abernathy Law Group", "Calloway Brandt PC",
             "Merriwether Lane Injury Law", "Dunleavy & Ruiz Attorneys")
NOTARY_TITLES = ("Notary Public", "Notary Public, commission on file")
VENDORS = ("Blue Heron Travel Outfitters", "Gatewood Air", "Harborview Suites", "Meridian Rail Tours",
           "Cobblestone Luggage Co.")


@dataclass(frozen=True)
class Peril:
    key: str
    label: str
    descriptions: tuple[str, ...]
    #: (description, low dollars, high dollars)
    items: tuple[tuple[str, int, int], ...]
    extra_documents: tuple[str, ...] = ()


@dataclass(frozen=True)
class Line:
    key: str
    code: str
    title: str
    coverage_code: str
    coverage_name: str
    limits: tuple[int, ...]  # dollars
    deductibles: tuple[int, ...]  # dollars
    notice_limit_days: int
    base_documents: tuple[str, ...]
    third_party: bool
    covered: tuple[Peril, ...]
    excluded: tuple[Peril, ...]
    non_covered_items: tuple[str, ...] = field(default=())
    #: "person" or "business": who holds the policy.
    insured_kind: str = "person"
    #: The scored ``claim_type`` of a claim on this line (dojo's closed vocabulary).
    claim_type: str = ""
    #: The CMS source table of a Medicare line (``carrier``, ``inpatient``, ``outpatient``, ``pde``);
    #: empty on every other line. A Medicare claim is one CMS record, not a claim file.
    cms_table: str = ""

    def peril(self, key: str) -> Peril:
        return next(p for p in (*self.covered, *self.excluded) if p.key == key)


AUTO = Line(
    key="auto", code="AU", title="Automobile", coverage_code="PHYS", coverage_name="Physical Damage (Collision and Comprehensive)",
    limits=(18000, 25000, 32000, 45000, 60000), deductibles=(250, 500, 1000), notice_limit_days=60,
    base_documents=("claim_form", "repair_estimate", "photos"), third_party=False,
    covered=(
        Peril("collision", "Collision", (
            "The insured vehicle was struck from behind while stopped at a red light. The rear bumper, trunk lid and both tail lamps were damaged.",
            "While changing lanes on the highway the insured vehicle made contact with another car. The front passenger door and fender were crushed.",
            "The insured vehicle slid on wet pavement and hit a guardrail. The front bumper, radiator support and left headlamp need replacement.",
        ), (("Body repair labor", 900, 4200), ("Replacement parts", 600, 5200), ("Paint and refinish", 400, 1800), ("Towing", 90, 280)),
            ("police_report",)),
        Peril("theft", "Theft", (
            "The insured vehicle was stolen from a parking garage overnight. It was recovered three days later with the ignition column broken and the stereo removed.",
            "A rear window was broken and the catalytic converter was cut from the insured vehicle while it was parked on the street.",
        ), (("Ignition and lock repair", 500, 1900), ("Stolen component replacement", 700, 3600), ("Glass replacement", 250, 700)),
            ("police_report",)),
        Peril("hail", "Hail", (
            "A hailstorm dented the hood, roof and trunk of the insured vehicle while it was parked in an open lot. The windshield was cracked.",
        ), (("Paintless dent repair", 800, 3800), ("Windshield replacement", 350, 900), ("Roof panel repair", 600, 2400))),
        Peril("vandalism", "Vandalism", (
            "The insured vehicle was found with all four tires slashed and deep scratches along both sides.",
        ), (("Tire replacement", 480, 1100), ("Paint and refinish", 700, 2600)), ("police_report",)),
    ),
    excluded=(
        Peril("mechanical_breakdown", "Mechanical breakdown", (
            "The transmission of the insured vehicle failed while driving. No collision or outside event was involved.",
        ), (("Transmission replacement", 2800, 5200), ("Towing", 90, 280))),
        Peril("racing", "Racing or speed contest", (
            "The insured vehicle left the track and struck a tire barrier during an amateur timed racing event.",
        ), (("Body repair labor", 1500, 4200), ("Suspension parts", 900, 3200))),
    ),
    non_covered_items=("Aftermarket stereo upgrade", "Custom wheel upgrade", "Pre-existing rust repair"),
    claim_type="auto",
)

PROPERTY = Line(
    key="property", code="HO", title="Homeowners Property", coverage_code="DWL", coverage_name="Dwelling and Personal Property",
    limits=(150000, 220000, 300000, 425000, 550000), deductibles=(500, 1000, 2500), notice_limit_days=60,
    base_documents=("claim_form", "contractor_estimate", "photos"), third_party=False,
    covered=(
        Peril("fire", "Fire", (
            "A kitchen fire started at the stove and spread to the cabinets and ceiling. Smoke damaged the adjoining dining room.",
            "A space heater ignited a curtain in the bedroom. The fire damaged the wall, flooring and furniture before it was put out.",
        ), (("Structural repair", 4000, 38000), ("Smoke cleaning", 1200, 6500), ("Damaged contents", 800, 9000), ("Temporary housing", 600, 4800)),
            ("fire_report", "contents_inventory")),
        Peril("water_discharge", "Sudden water discharge", (
            "A supply line to the upstairs bathroom burst and water ran through the ceiling into the living room below.",
            "The water heater tank failed and flooded the finished basement, ruining carpet and drywall.",
        ), (("Water extraction and drying", 1100, 5200), ("Drywall and flooring repair", 2400, 16000), ("Damaged contents", 500, 6000))),
        Peril("wind", "Wind", (
            "High winds tore shingles from the roof and a fallen limb broke a section of fence and a rear window.",
        ), (("Roof repair", 2800, 14000), ("Fence repair", 600, 3200), ("Window replacement", 350, 1400))),
        Peril("burglary", "Burglary", (
            "The back door was forced open while the family was away. Electronics, jewelry and tools were taken.",
        ), (("Stolen electronics", 900, 5200), ("Stolen jewelry", 600, 4800), ("Door and lock repair", 300, 1300)),
            ("police_report", "contents_inventory")),
    ),
    excluded=(
        Peril("flood", "Flood", (
            "Heavy rain caused the nearby creek to overflow and surface water entered the ground floor of the home.",
        ), (("Water extraction and drying", 2200, 7800), ("Flooring replacement", 3000, 15000), ("Damaged contents", 1500, 9000))),
        Peril("wear_and_tear", "Wear and tear", (
            "The roof has leaked gradually over several seasons because the shingles are worn out, staining the bedroom ceiling.",
        ), (("Roof replacement", 7000, 18000), ("Ceiling repair", 700, 2600))),
    ),
    non_covered_items=("Landscaping upgrade", "Maintenance of unrelated plumbing", "Home office business equipment"),
    claim_type="property",
)

LIABILITY = Line(
    key="liability", code="GL", title="General Liability", coverage_code="BIPD", coverage_name="Bodily Injury and Property Damage Liability",
    limits=(100000, 300000, 500000, 1000000), deductibles=(0, 500, 1000), notice_limit_days=90,
    base_documents=("claim_form", "incident_report"), third_party=True,
    covered=(
        Peril("premises_injury", "Premises slip and fall", (
            "A customer slipped on a wet floor near the entrance and fell, injuring a wrist and hip. An ambulance took the customer to the emergency room.",
            "A visitor tripped on a loose stair tread on the premises and fell, fracturing an ankle.",
        ), (("Emergency room treatment", 1800, 9500), ("Follow-up medical care", 900, 12000), ("Lost wages", 600, 7500)),
            ("medical_bill",)),
        Peril("damage_to_property_of_others", "Damage to property of others", (
            "While working at a client's site, the insured's employee knocked over shelving that crushed the client's display equipment.",
            "A delivery cart operated by the insured's employee rolled into a customer's parked vehicle and damaged the door panel.",
        ), (("Repair of damaged property", 900, 14000), ("Replacement equipment", 700, 11000)), ("receipts",)),
        Peril("products_injury", "Product-related injury", (
            "A customer reported burns after a product sold by the insured overheated during normal use.",
        ), (("Medical treatment", 1200, 16000), ("Lost wages", 500, 6000)), ("medical_bill",)),
    ),
    excluded=(
        Peril("employee_injury", "Injury to an employee", (
            "An employee of the insured strained their back lifting stock in the storeroom during a regular shift.",
        ), (("Medical treatment", 1500, 9000), ("Lost wages", 800, 6000)), ("medical_bill",)),
        Peril("intentional_act", "Intentional act", (
            "During an argument the insured's manager deliberately pushed a customer, who fell and was injured.",
        ), (("Medical treatment", 1400, 8000),), ("medical_bill",)),
    ),
    non_covered_items=("Punitive damages demanded", "Claimant's unrelated prior treatment"),
    insured_kind="business", claim_type="liability",
)

WORKERS_COMP = Line(
    key="workers_comp", code="WC", title="Workers Compensation", coverage_code="WCEL",
    coverage_name="Workers Compensation and Employers Liability",
    limits=(100000, 250000, 500000), deductibles=(0, 500, 1000), notice_limit_days=30,
    base_documents=("claim_form", "medical_bill", "wage_statement"), third_party=True,
    covered=(
        Peril("lifting_strain", "Lifting strain", (
            "The employee strained their lower back lifting a loaded carton from a pallet during a scheduled shift.",
            "While moving inventory to a high shelf, the employee felt a sharp pain in the shoulder and could not continue working.",
        ), (("Medical treatment", 900, 6500), ("Physical therapy", 600, 4200), ("Temporary disability wage benefit", 800, 7200))),
        Peril("fall_at_work", "Fall at work", (
            "The employee slipped on a wet floor in the stock room and fell, injuring a knee.",
            "The employee fell from a stepladder while replacing a light fixture and fractured a wrist.",
        ), (("Emergency room treatment", 1500, 8500), ("Surgical repair", 4000, 18000), ("Temporary disability wage benefit", 900, 9000))),
        Peril("equipment_laceration", "Laceration from equipment", (
            "The employee cut a hand on an unguarded blade while clearing a jam in a cutting machine.",
        ), (("Emergency room treatment", 900, 4800), ("Follow-up medical care", 300, 1800), ("Temporary disability wage benefit", 400, 3000))),
    ),
    excluded=(
        Peril("intoxication", "Injury while intoxicated", (
            "The employee was injured in a fall in the parking area after drinking alcohol during a lunch break, as confirmed by a test at the hospital.",
        ), (("Emergency room treatment", 1200, 6000), ("Temporary disability wage benefit", 600, 4000))),
        Peril("commuting", "Injury while commuting", (
            "The employee was hurt in a traffic accident while driving from home to the workplace before the shift began.",
        ), (("Medical treatment", 1500, 9000), ("Temporary disability wage benefit", 700, 5000))),
    ),
    non_covered_items=("Treatment unrelated to the work injury", "Elective cosmetic procedure"),
    insured_kind="business", claim_type="workers_comp",
)

LIFE = Line(
    key="life", code="LF", title="Group Term Life", coverage_code="GTL",
    coverage_name="Group Term Life with Accidental Death and Funeral Benefits",
    limits=(150000, 300000, 500000, 750000), deductibles=(0,), notice_limit_days=180,
    base_documents=("claim_form", "death_certificate", "beneficiary_form"), third_party=True,
    covered=(
        Peril("natural_causes", "Natural causes", (
            "The insured died at home of a heart attack. The death was attended by the family physician.",
            "The insured died in hospital of complications of pneumonia after a short illness.",
        ), (("Basic life benefit", 50000, 400000), ("Funeral expense benefit", 5000, 15000))),
        Peril("accidental_death", "Accidental death", (
            "The insured died of injuries sustained when struck by a vehicle while crossing a street.",
            "The insured drowned in a boating accident on a lake while fishing.",
        ), (("Basic life benefit", 50000, 300000), ("Accidental death benefit", 25000, 200000), ("Funeral expense benefit", 5000, 15000))),
    ),
    excluded=(
        Peril("suicide_exclusion_period", "Suicide within the exclusion period", (
            "The insured's death was ruled a suicide by the medical examiner, within the policy's first two years.",
        ), (("Basic life benefit", 50000, 300000), ("Funeral expense benefit", 5000, 15000))),
        Peril("hazardous_aviation", "Excluded aviation activity", (
            "The insured died when the experimental aircraft the insured was piloting crashed during a test flight.",
        ), (("Basic life benefit", 50000, 300000), ("Accidental death benefit", 25000, 150000))),
    ),
    non_covered_items=("Estate administration costs", "Outstanding medical bills of the insured"),
    claim_type="life",
)

TRAVEL = Line(
    key="travel", code="TR", title="Travel Protection", coverage_code="TRIP",
    coverage_name="Trip Cancellation, Interruption and Baggage",
    limits=(5000, 10000, 20000), deductibles=(0, 100, 250), notice_limit_days=90,
    base_documents=("claim_form", "receipts", "travel_itinerary"), third_party=False,
    covered=(
        Peril("trip_cancellation_illness", "Trip cancellation for illness", (
            "The insured was admitted to hospital with appendicitis two days before departure and could not travel.",
            "The insured's child developed a high fever and was ordered not to travel by a physician the day before departure.",
        ), (("Non-refundable airfare", 400, 2600), ("Prepaid hotel", 300, 2400), ("Tour deposit", 200, 1500))),
        Peril("lost_baggage", "Lost baggage", (
            "The airline lost the insured's checked suitcase on a connecting flight and did not recover it within 21 days.",
        ), (("Lost luggage contents", 300, 2500), ("Replacement essentials", 60, 400))),
        Peril("trip_interruption", "Trip interruption", (
            "The insured cut the trip short and flew home after a family member was hospitalised.",
        ), (("Return airfare", 300, 1800), ("Unused prepaid hotel nights", 200, 1600))),
    ),
    excluded=(
        Peril("pre_existing_condition", "Pre-existing medical condition", (
            "The insured cancelled the trip because of a back condition that had been treated in the months before the policy was bought.",
        ), (("Non-refundable airfare", 400, 2600), ("Prepaid hotel", 300, 2400))),
        Peril("change_of_plans", "Change of plans", (
            "The insured decided not to travel because the weather forecast at the destination was poor.",
        ), (("Non-refundable airfare", 400, 2600), ("Tour deposit", 200, 1500))),
    ),
    non_covered_items=("Travel insurance premium", "Currency exchange fees"),
    claim_type="other",
)

HEALTH_PROFESSIONAL = Line(
    key="health_professional", code="HP", title="Group Health - Professional Services", coverage_code="GHP",
    coverage_name="Group Health Plan - Professional Services",
    limits=(25000, 50000, 100000), deductibles=(250, 500, 1000), notice_limit_days=365,
    base_documents=("claim_form", "medical_bill"), third_party=False,
    covered=(
        Peril("office_visit", "Office visit", (
            "The insured saw a primary care physician for persistent headaches. Blood work and a scan were ordered at the visit.",
            "The insured was seen at a family practice for a recurring cough and had a laboratory panel drawn.",
        ), (("Office visit", 150, 400), ("Laboratory panel", 80, 600), ("Diagnostic imaging", 300, 2500))),
        Peril("specialist_procedure", "Specialist procedure", (
            "The insured was referred to a dermatology specialist, who removed a growth in the office and sent it for testing.",
            "The insured consulted an orthopedic specialist about a sore knee and had a minor injection procedure.",
        ), (("Specialist consultation", 250, 700), ("Minor procedure", 400, 3000), ("Laboratory panel", 80, 600))),
    ),
    excluded=(
        Peril("cosmetic_procedure", "Cosmetic procedure", (
            "The insured had a cosmetic skin procedure at a specialist's office for appearance only.",
            "The insured paid a specialist for an elective cosmetic injection treatment.",
        ), (("Specialist consultation", 250, 700), ("Minor procedure", 400, 3000))),
        Peril("experimental_treatment", "Experimental treatment", (
            "The insured received an experimental treatment from a specialist that is not an accepted medical practice.",
            "The insured was treated at a clinic with an unproven therapy offered under a research study.",
        ), (("Specialist consultation", 250, 700), ("Minor procedure", 400, 3000), ("Laboratory panel", 80, 600))),
    ),
    non_covered_items=("Missed appointment fee", "Treatment unrelated to the claimed visit"),
    claim_type="health",
)

HEALTH_INSTITUTIONAL = Line(
    key="health_institutional", code="HI", title="Group Health - Hospital Services", coverage_code="GHI",
    coverage_name="Group Health Plan - Hospital Services",
    limits=(250000, 500000, 1000000), deductibles=(1000, 2500, 5000), notice_limit_days=365,
    base_documents=("claim_form", "medical_bill"), third_party=False,
    covered=(
        Peril("inpatient_admission", "Inpatient admission", (
            "The insured was admitted to hospital through the emergency department with severe abdominal pain and stayed four nights.",
            "The insured was admitted for pneumonia and treated on the medical ward for five nights.",
        ), (("Room and board", 3000, 18000), ("Pharmacy", 300, 4000), ("Laboratory", 200, 3000), ("Operating room services", 4000, 25000))),
        Peril("outpatient_surgery", "Outpatient surgery", (
            "The insured had a scheduled knee arthroscopy at a hospital surgery center and went home the same day.",
            "The insured had a gallbladder removed by keyhole surgery at a hospital and was discharged after recovery.",
        ), (("Outpatient surgery facility fee", 2500, 15000), ("Anesthesia", 600, 3000), ("Recovery room", 400, 2500))),
    ),
    excluded=(
        Peril("cosmetic_surgery", "Cosmetic surgery", (
            "The insured had an elective cosmetic surgery at a hospital surgery center for appearance only.",
            "The insured was admitted for a planned cosmetic procedure that was not medically necessary.",
        ), (("Outpatient surgery facility fee", 2500, 15000), ("Anesthesia", 600, 3000))),
        Peril("experimental_treatment", "Experimental treatment", (
            "The insured was admitted for an experimental therapy that is not an accepted medical practice.",
            "The insured had a hospital procedure that is still an investigational treatment.",
        ), (("Room and board", 3000, 18000), ("Pharmacy", 300, 4000), ("Operating room services", 4000, 25000))),
    ),
    non_covered_items=("Private room upgrade", "Personal comfort items"),
    claim_type="health",
)


def _medicare(table: str, title: str, description: str, item: str) -> Line:
    """A Medicare line: each claim is one CMS record, so it has no base documents and no excluded perils."""
    return Line(
        key=f"medicare_{table}", code="MC", title=title, coverage_code="MED", coverage_name=title,
        limits=(1000000,), deductibles=(0,), notice_limit_days=365, base_documents=(), third_party=False,
        covered=(Peril(table, title, (description,), ((item, 10, 5000),)),), excluded=(),
        claim_type="health", cms_table=table,
    )


MEDICARE_CARRIER = _medicare("carrier", "Medicare Part B - Physician/Supplier",
                             "Physician and supplier services paid under Medicare Part B.", "Physician and supplier services")
MEDICARE_INPATIENT = _medicare("inpatient", "Medicare Part A - Inpatient",
                               "An inpatient hospital stay paid under Medicare Part A.", "Inpatient hospital stay")
MEDICARE_OUTPATIENT = _medicare("outpatient", "Medicare Part B - Outpatient",
                                "Outpatient facility services paid under Medicare Part B.", "Outpatient facility services")
MEDICARE_PDE = _medicare("pde", "Medicare Part D - Prescription Drug",
                         "A prescription drug fill paid under Medicare Part D.", "Prescription drug fill")

LINES: dict[str, Line] = {line.key: line for line in (
    AUTO, PROPERTY, LIABILITY, WORKERS_COMP, LIFE, TRAVEL, HEALTH_PROFESSIONAL, HEALTH_INSTITUTIONAL,
    MEDICARE_CARRIER, MEDICARE_INPATIENT, MEDICARE_OUTPATIENT, MEDICARE_PDE)}
#: Lines whose claims are claim files (a form, attachments, a determination); the Medicare lines are not.
CLAIM_FILE_LINES: tuple[str, ...] = tuple(k for k, line in LINES.items() if not line.cms_table)

#: Reason codes, the determination each leads to, and the sentence a letter prints.
REASONS: dict[str, tuple[str, str]] = {
    "R_OK": ("approved", ""),
    "R_LOSS_BEFORE_INCEPTION": ("denied", "The loss occurred on {date_of_loss}, before the policy took effect on {effective}."),
    "R_LOSS_AFTER_EXPIRATION": ("denied", "The loss occurred on {date_of_loss}, after the policy expired on {expiration}."),
    "R_POLICY_NOT_IN_FORCE": ("denied", "The policy was cancelled on {cancelled_on} for {cancel_reason} and was not in force on the date of loss."),
    "R_DUPLICATE": ("denied", "This loss was already submitted and handled under claim {duplicate_of}."),
    "R_EXCLUSION": ("denied", "The policy excludes loss caused by {peril_lower}."),
    "R_LATE_NOTICE": ("denied", "The loss was reported {delay} days after it occurred, beyond the {notice_limit_days}-day notice requirement of the policy."),
    "R_BELOW_DEDUCTIBLE": ("denied", "The covered amount of {covered} does not exceed the policy deductible of {deductible}."),
    "R_OVER_LIMIT": ("partial", "The covered amount of {covered} exceeds the policy limit of {limit}; payment is capped at the limit."),
    "R_ITEM_NOT_COVERED": ("partial", "The following items are not covered by the policy: {not_covered}."),
    "R_DOCS_MISSING": ("pending", ""),
    "R_SIU_REFERRAL": ("pending", ""),
}
