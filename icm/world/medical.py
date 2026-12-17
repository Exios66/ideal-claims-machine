"""Medical code sets and identifier makers for the health and Medicare lines.

The code values are real public code sets used as values only: ICD-9-CM (dotless, as the CMS rows
print it), ICD-10-CM, HCPCS/CPT code numbers and MS-DRG numbers. The short descriptions beside
the HCPCS codes are our own wording, never CPT descriptor text. The identifiers are synthetic by
construction: an NPI made here fails the NPI Luhn check, so it can never be a real provider's, and
an NDC uses labeler segment 00000, which is never assigned.
"""

from __future__ import annotations

import random

ICD9: tuple[str, ...] = (
    "42830", "3882", "E9323", "V5869", "4019", "25000", "2724", "41401", "78650", "4280", "42731", "5990",
    "486", "49390", "5849", "2859", "311", "71590", "V4581", "V5861", "78900", "72252", "1983", "2449",
    "53081", "6827", "27800", "30000", "V1582", "41400", "V4582", "78659",
)
ICD10: tuple[str, ...] = (
    "E11.9", "I10", "J45.909", "M54.5", "E78.5", "K21.9", "F41.9", "J02.9", "N39.0", "G43.909", "M25.561",
    "R07.9", "L30.9", "J06.9", "Z00.00", "I25.10", "E03.9", "M17.11", "R51.9", "K59.00", "F32.9", "S93.401A",
)
#: HCPCS/CPT code numbers with our own short descriptions.
HCPCS: tuple[tuple[str, str], ...] = (
    ("99213", "Established patient office visit, low complexity"),
    ("99214", "Established patient office visit, moderate complexity"),
    ("99212", "Established patient office visit, brief"),
    ("99203", "New patient office visit, low complexity"),
    ("99232", "Subsequent hospital care visit"),
    ("99285", "Emergency department visit, high severity"),
    ("85025", "Complete blood count with differential"),
    ("80053", "Comprehensive metabolic panel"),
    ("93005", "Electrocardiogram tracing"),
    ("93000", "Electrocardiogram with interpretation"),
    ("71046", "Chest X-ray, two views"),
    ("73721", "MRI of a leg joint without contrast"),
    ("70450", "CT of the head without contrast"),
    ("36415", "Routine blood draw"),
    ("81001", "Urinalysis with microscopy"),
    ("82947", "Blood glucose test"),
    ("83036", "Hemoglobin A1c test"),
    ("84443", "Thyroid stimulating hormone test"),
    ("90471", "Immunization administration"),
    ("90658", "Seasonal influenza vaccine"),
    ("97110", "Therapeutic exercise, each 15 minutes"),
    ("97140", "Manual therapy, each 15 minutes"),
    ("G0008", "Influenza vaccine administration"),
    ("J2405", "Injection of an anti-nausea drug"),
    ("J1100", "Injection of a corticosteroid"),
    ("A0425", "Ground ambulance mileage"),
    ("E0601", "Home breathing pressure device"),
    ("G0283", "Electrical stimulation therapy"),
    ("Q4081", "Injection of an anemia drug"),
    ("99221", "Initial hospital care visit, low complexity"),
    ("99223", "Initial hospital care visit, high complexity"),
    ("99244", "Specialist consultation, moderate complexity"),
    ("11102", "Skin biopsy of a single lesion"),
    ("20610", "Injection into a large joint"),
    ("J7050", "Saline infusion, 250 cc"),
    ("29881", "Knee arthroscopy with cartilage repair"),
    ("47562", "Gallbladder removal by keyhole surgery"),
    ("44970", "Appendix removal by keyhole surgery"),
    ("01400", "Anesthesia for a knee joint procedure"),
    ("00840", "Anesthesia for a lower abdominal procedure"),
    ("G0378", "Hospital observation service, per hour"),
    ("99199", "Unlisted service"),
)
#: The codes a commercial health line item may carry, by the item's printed description, so a form never
#: prints a code for a service the bill does not list. Every code is in ``HCPCS``.
CODES_FOR_ITEM: dict[str, tuple[str, ...]] = {
    "Office visit": ("99212", "99213", "99214", "99203"),
    "Laboratory panel": ("80053", "85025", "83036", "81001", "82947"),
    "Diagnostic imaging": ("71046", "73721", "70450"),
    "Specialist consultation": ("99244", "99214", "99203"),
    "Minor procedure": ("11102", "20610", "J1100"),
    "Room and board": ("99221", "99223", "99232"),
    "Pharmacy": ("J2405", "J1100", "J7050"),
    "Laboratory": ("80053", "85025", "36415", "81001"),
    "Operating room services": ("29881", "47562", "44970"),
    "Outpatient surgery facility fee": ("29881", "47562", "44970"),
    "Anesthesia": ("01400", "00840"),
    "Recovery room": ("G0378",),
    # The items a defect adds that the plan does not cover.
    "Missed appointment fee": ("99199",),
    "Treatment unrelated to the claimed visit": ("99199",),
    "Private room upgrade": ("99199",),
    "Personal comfort items": ("99199",),
}
#: Our own short wording for each ICD-10-CM code in ``ICD10``, as a physician's report states a diagnosis.
ICD10_TEXT: dict[str, str] = {
    "E11.9": "Type 2 diabetes", "I10": "High blood pressure", "J45.909": "Asthma", "M54.5": "Low back pain",
    "E78.5": "High cholesterol", "K21.9": "Acid reflux", "F41.9": "Anxiety", "J02.9": "Sore throat",
    "N39.0": "Urinary tract infection", "G43.909": "Migraine", "M25.561": "Right knee pain",
    "R07.9": "Chest pain", "L30.9": "Skin inflammation", "J06.9": "Upper respiratory infection",
    "Z00.00": "General health examination", "I25.10": "Coronary artery disease", "E03.9": "Underactive thyroid",
    "M17.11": "Right knee arthritis", "R51.9": "Headache", "K59.00": "Constipation", "F32.9": "Depression",
    "S93.401A": "Ankle sprain",
}
MS_DRG: tuple[str, ...] = (
    "261", "291", "871", "470", "292", "690", "194", "392", "193", "189", "603", "310", "683", "377", "329", "065",
)
#: Invented product names; none is a registered drug name.
DRUGS: tuple[str, ...] = (
    "Valtrexa", "Lorimend", "Cardovane", "Nephrazol", "Glucovera", "Respiflo", "Thyrovane", "Aldexin",
    "Bronzolan", "Mevarin", "Dolestra", "Pravelix",
)


def _luhn_valid(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def npi_is_valid(npi: str) -> bool:
    """The NPI Luhn check: the ten digits with the prefix 80840 in front pass it."""
    return len(npi) == 10 and npi.isdigit() and _luhn_valid("80840" + npi)


def npi(rng: random.Random) -> str:
    """Ten digits that fail the NPI Luhn check, so they can never be a real provider's number."""
    while True:
        candidate = f"{rng.randint(1, 2)}{rng.randint(0, 10**9 - 1):09d}"
        if not npi_is_valid(candidate):
            return candidate


def ndc(rng: random.Random) -> str:
    """An 11-digit NDC with labeler 00000 (never assigned): labeler, product and package segments."""
    return f"00000{rng.randint(0, 9999):04d}{rng.randint(0, 99):02d}"


def facility_id(rng: random.Random) -> str:
    """A 6-character facility provider id: four digits, two capital letters (``3301BB``)."""
    return f"{rng.randint(1000, 9999)}{rng.choice('ABCDEFGHJKLMNPRSTUVWXYZ')}{rng.choice('ABCDEFGHJKLMNPRSTUVWXYZ')}"


def beneficiary_id(rng: random.Random) -> str:
    """A 16-digit uppercase hex beneficiary id."""
    return f"{rng.getrandbits(64):016X}"
