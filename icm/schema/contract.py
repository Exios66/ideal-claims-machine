"""The mailroom's claim extraction contract, pinned to mailroom-dojo.

mailroom-dojo is the source of truth for schemas and scoring (its ADR-0009). These values are
copied from it, not invented here: the ``insurance_claim`` class of the mailroom-dataset scoring
profile and the ``insurance_claim/core@v4`` extraction schema. ``tests/test_mailroom_dojo.py``
checks every one of them against a dojo checkout when one is available, so drift upstream is
caught rather than silently diverging.
"""

from __future__ import annotations

#: What this contract was read from.
MAILROOM_DOJO_COMMIT = "159500eee3b6af0547606885411e9a5dd8a71678"
CONTRACT_PINS = {
    "source_of_truth": f"Exios66/mailroom-dojo @ {MAILROOM_DOJO_COMMIT[:7]}",
    "scoring_profile": "config/clients/mailroom-dataset/scoring.yaml (version 2026-12-03), class insurance_claim",
    "extraction_schema": "config/clients/mailroom-dataset/extraction-schema/insurance_claim/core.v4.yaml",
    "hub_importer": "packages/labels/src/mailroom_labels/importers/hub.py",
    "dataset": "mailroom-dataset v9.3",
}

DOC_TYPE = "insurance_claim"
SPECIALIST = "insurance_claims_specialist"

#: Scored fields and the type dojo scores each as (scoring.yaml, class insurance_claim).
FIELD_TYPES: dict[str, str] = {
    "claim_number": "id",
    "policy_number": "id",
    "insurer": "name",
    "insured_party": "name",
    "claim_type": "label",
    "date_of_loss": "date",
    "date_filed": "date",
    "claimed_amount": "money",
    "adjuster": "name",
    "damages_description": "free_text",
    "coverage_determination": "label",
    "denial_reasons": "entity_list:free_text",
    "supporting_documents": "entity_list",
    "intent": "label",
    "subject_matter": "free_text",
    "keywords": "entity_list:name",
    "claim_checklist": "entity_list:free_text",
}
LIST_FIELDS = frozenset(k for k, v in FIELD_TYPES.items() if v.startswith("entity_list"))

#: The confirmed fields of ``insurance_claim/core@v4``: what dojo extracts and scores on every claim,
#: whatever its subclass. Every claim-level document states and values all seven (the audit checks).
CORE_FIELDS = ("claim_number", "policy_number", "insured_party", "date_of_loss", "claimed_amount",
               "insurer", "date_filed")
#: Document roles that speak for the whole claim, so they carry the core. An attachment (a receipt,
#: a police report) values only the fields it prints.
CLAIM_LEVEL_ROLES = ("claim_form", "determination_letter", "adjuster_report", "reservation_of_rights",
                     "claim_record")

CLAIM_TYPES = ("auto", "property", "liability", "health", "life", "workers_comp", "other")
DETERMINATIONS = ("approved", "denied", "partial", "pending")
INTENTS = ("claim_filing", "coverage_determination", "loss_report", "claim_data_record", "other")
CHECKLIST_CATEGORIES = (
    "Coverage Determination",
    "Policy Limits",
    "Exclusions Cited",
    "Deductible",
    "Reservation Of Rights",
    "Timely Notice",
    "Proof Of Loss",
    "Subrogation",
    "Independent Medical Exam",
    "Amount Consistency",
)

#: Subclass tokens dojo's profile allows for insurance_claim (``fold: allowed_set``), in its order.
KNOWN_SUBCLASSES = ("carrier", "inpatient", "outpatient", "pde", "property", "auto")
#: Dojo's CMS DE-SynPUF source tables. A row with one of these subclasses is scored with the
#: ``cms_desynpuf`` row variant (``cms_source_table`` added, adjuster and denial reasons
#: documented-absent). The four Medicare lines emit them: each claim is one CMS Medicare record.
CMS_SOURCE_TABLES = ("carrier", "inpatient", "outpatient", "pde")
#: The insurer of every Medicare row, as the dataset prints it.
CMS_INSURER = "CMS Medicare"
#: Keys this generator emits that dojo has not registered yet. Until it does, dojo scores these
#: rows on the class core; ``docs/handoff/mailroom-dojo-requirements.md`` asks for registration.
NEW_SUBCLASSES = ("liability", "workers_comp", "life", "travel", "health_professional", "health_institutional")
#: Subclass of a claim, by line of business. The Medicare line keys never equal their subclass:
#: "carrier" already means the insurance company in ``Policy.carrier``.
SUBCLASS_BY_LINE = {
    "auto": "auto",
    "property": "property",
    "liability": "liability",
    "workers_comp": "workers_comp",
    "life": "life",
    "travel": "travel",
    "health_professional": "health_professional",
    "health_institutional": "health_institutional",
    "medicare_carrier": "carrier",
    "medicare_inpatient": "inpatient",
    "medicare_outpatient": "outpatient",
    "medicare_pde": "pde",
}


def subclass_for(line: str) -> str:
    """The ``expected_subclass`` of a claim on ``line``; a CMS source table on the Medicare lines."""
    return SUBCLASS_BY_LINE[line]

PRESENCE_CODES = ("populated", "schema_documented_absence", "pending_annotation", "not_applicable")
#: Presence codes that are a decided label. Every generated row uses only these on every scored
#: field, so no generated document ever needs annotation: ``pending_annotation`` is never emitted.
DECIDED_PRESENCE_CODES = ("populated", "schema_documented_absence", "not_applicable")
#: Ground-truth columns every generated row fills, so routing is labelled as well as extraction.
ROUTING_COLUMNS = ("expected", "expected_subclass", "expected_specialist", "expected_stage",
                   "review_expected", "matter_id", "group_role", "split", "annotation_method")

#: Our corpus key in ``source_corpus`` / ``annotation_source``.
SOURCE_CORPUS = "Exios66/ideal-claims-machine"
