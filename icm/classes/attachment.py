"""What the Digital Forensics Expert (DFE) is expected to report on each claim attachment.

The DFE assists the insurance claims specialist: for every attachment in a claim file it names
the kind of document, extracts its most important facts, says which claim fields they bear on,
flags what is wrong with the file, and decides where the attachment goes in the archived
package. This module is the proposed ``attachment/core.v1`` schema and the fact table it is
labelled from; ``icm.export.dfe`` writes the expectations (``dfe.jsonl``, ``packages.jsonl``).

Two sources of key facts, both verbatim at their spans in the final ``doc_text``:

- **Claim-field statements.** Every scored claim field the attachment prints (a police report's
  date of loss, an estimate made out to the insured). Its label already follows every kind of
  noise; it ``supports`` that field.
- **The attachment's own facts.** What the document states that no claim field asks for (report
  and case numbers, officers, providers, courts, totals), from the table below. A fact is
  expected only where its value is printed verbatim in the text as delivered; a fact that text
  or scan noise destroyed is listed as not legible instead of expected.

Nothing here is registered in mailroom-dojo yet (the handoff asks for the DFE and this schema).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

#: The proposed ``attachment/core.v1`` schema, typed as dojo types fields.
FIELD_TYPES: Mapping[str, str] = MappingProxyType({
    "attachment_kind": "label",
    "key_facts": "entity_list:free_text",
    "flags": "entity_list",
    "disposition": "label",
})

#: Every attachment kind a claim file carries (``icm.templates.library.ALL``), in its order.
ATTACHMENT_KINDS = (
    "police_report", "medical_bill", "repair_estimate", "contractor_estimate", "receipts",
    "fire_report", "incident_report", "contents_inventory", "wage_statement", "travel_itinerary",
    "photos", "demand_letter", "attorney_letter", "summons_complaint", "sworn_proof_of_loss",
    "recorded_statement", "physician_report", "death_certificate", "beneficiary_form", "declarations_page",
)

#: Forensic flags, by the file defect behind them (``icm.scenarios.file_defects``). A conflict is
#: flagged by the kind of value the attachment contradicts the file on.
CONFLICT_FLAGS = MappingProxyType({
    "date_of_loss": "date_conflict",
    "insured_party": "identity_conflict",
    "claimed_amount": "amount_conflict",
})
#: ``foreign_document`` (an unrelated piece of mail interleaved with the attachments) arrives with
#: the ``other`` bin's documents (scope doc, stack 12).
FLAGS = (*CONFLICT_FLAGS.values(), "stray", "duplicate", "foreign_document")
#: Where the attachment goes: in the package (``keep``), in the package after a person checks the
#: contradiction (``review``), out of this claim's package and to the claim it belongs to
#: (``detach``), or dropped as a second copy (``drop_duplicate``).
DISPOSITIONS = ("keep", "review", "detach", "drop_duplicate")

IMPORTANCE = ("core", "supporting")


@dataclass(frozen=True)
class FactSpec:
    #: The entity key (``Doc.entities``) and the fact's name.
    name: str
    #: How dojo would score the value: ``id``, ``name``, ``date``, ``money``, ``label``,
    #: ``free_text`` or ``entity_list`` (each item printed on its own).
    type: str
    #: ``core``: what identifies the document or decides what it proves; ``supporting``: the rest.
    importance: str = "supporting"
    #: The claim field this fact bears on, if any.
    supports: str | None = None


def _f(name: str, type_: str, importance: str = "supporting", supports: str | None = None) -> FactSpec:
    return FactSpec(name, type_, importance, supports)


#: The attachment's own key facts, by kind. Line-item tables (inventory articles, bill and wage
#: lines) are not facts yet: a fact is one value or a list of printed values.
FACTS: Mapping[str, tuple[FactSpec, ...]] = MappingProxyType({
    "police_report": (_f("report_number", "id", "core"), _f("department", "name", "core"),
                      _f("officer", "name")),
    "medical_bill": (_f("provider", "name", "core"), _f("account_number", "id", "core")),
    "repair_estimate": (_f("issuer", "name", "core"), _f("estimate_number", "id", "core"),
                        _f("total", "money", "core", "claimed_amount")),
    "contractor_estimate": (_f("issuer", "name", "core"), _f("estimate_number", "id", "core"),
                            _f("total", "money", "core", "claimed_amount")),
    "receipts": (_f("vendor", "name", "core"), _f("receipt_number", "id", "core"),
                 _f("total", "money", "core", "claimed_amount")),
    "fire_report": (_f("incident_number", "id", "core"), _f("department", "name", "core"),
                    _f("officer", "name"), _f("alarm_time", "free_text"), _f("units", "entity_list")),
    "incident_report": (_f("prepared_by", "name", "core"), _f("person_involved", "name", "core"),
                        _f("witnesses", "entity_list")),
    "contents_inventory": (_f("total", "money", "core", "claimed_amount"),),
    "wage_statement": (_f("employee", "name", "core"), _f("average_weekly_wage", "money", "core"),
                       _f("certified_by", "name")),
    "travel_itinerary": (_f("booking_reference", "id", "core"), _f("issuer", "name"),
                         _f("segments", "entity_list")),
    "photos": (_f("taken", "date", "core"), _f("captions", "entity_list")),
    "demand_letter": (_f("sender", "name", "core"),),
    "attorney_letter": (_f("firm", "name", "core"), _f("attorney", "name", "core"), _f("client", "name")),
    "summons_complaint": (_f("court", "name", "core"), _f("case_number", "id", "core"), _f("filed", "date", "core"),
                          _f("plaintiff", "name"), _f("plaintiff_counsel", "name")),
    "sworn_proof_of_loss": (_f("sworn_on", "date", "core"), _f("notary", "name"), _f("commission_number", "id")),
    "recorded_statement": (_f("taken", "date", "core"), _f("speakers", "entity_list", "core")),
    "physician_report": (_f("provider", "name", "core"), _f("physician", "name", "core"), _f("seen", "date", "core"),
                         _f("diagnosis", "free_text", "core"), _f("patient", "name"), _f("work_status", "free_text")),
    "death_certificate": (_f("certificate_number", "id", "core"), _f("manner", "label", "core"),
                          _f("office", "name"), _f("registrar", "name"), _f("registered", "date")),
    "beneficiary_form": (_f("primary", "name", "core"), _f("relationship", "label"), _f("contingent", "name"),
                         _f("signed", "date")),
    "declarations_page": (_f("limit", "money", "core"), _f("deductible", "money", "core"), _f("agency", "name"),
                          _f("policy_period", "entity_list")),
})
