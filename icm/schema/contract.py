"""The mailroom's claim extraction contract, pinned.

These values are copied from the mailroom repositories, not invented here.
``tests/test_dojo_scoring.py`` checks them against the scorer when a checkout
is available, so drift upstream is caught rather than silently diverging.
"""

from __future__ import annotations

#: What this contract was read from.
CONTRACT_PINS = {
    "pipeline": "llm-mailroom 0.9.3 @ 8cebcd8 (InsuranceClaimExtraction)",
    "scorer": "llm-dojo-scoring 0.30.1 @ 7d69bbd",
    "dataset": "mailroom-dataset v9.3",
}

DOC_TYPE = "insurance_claim"
SPECIALIST = "insurance_claims_specialist"

#: Scored fields and the scorer's type for each (doc_classes.py).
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

#: Subclass keys the frozen scorer already knows for insurance_claim.
KNOWN_SUBCLASSES = ("auto", "carrier", "inpatient", "outpatient", "pde", "property")
#: Keys this dataset adds; defined for consumers in the mailroom-dojo module.
NEW_SUBCLASSES = ("liability",)

PRESENCE_CODES = ("populated", "schema_documented_absence", "pending_annotation", "not_applicable")
#: Presence codes that are a decided label. Every generated row uses only these on every scored
#: field, so no generated document ever needs annotation: ``pending_annotation`` is never emitted.
DECIDED_PRESENCE_CODES = ("populated", "schema_documented_absence", "not_applicable")
#: Ground-truth columns every generated row fills, so routing is labelled as well as extraction.
ROUTING_COLUMNS = ("expected", "expected_subclass", "expected_specialist", "expected_stage",
                   "review_expected", "matter_id", "group_role", "split", "annotation_method")

#: Our corpus key in ``source_corpus`` / ``annotation_source``.
SOURCE_CORPUS = "Exios66/ideal-claims-machine"
