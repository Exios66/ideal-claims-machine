"""One description per mailroom class: what a row of that class is routed to and scored on.

mailroom-dojo is the source of truth (its ADR-0009). A spec marked ``registered_in_dojo`` is
copied from dojo's ``scoring.yaml``, ``profile.yaml`` and ``extraction-schema/`` at
``MAILROOM_DOJO_COMMIT``; ``tests/test_mailroom_dojo.py`` checks it against a dojo checkout. A
spec that is not registered yet (``other``) is this generator's proposal, written into
``docs/handoff/mailroom-dojo-requirements.md``; rows of that class are scored with this spec
until dojo registers one.

Code that reads a written dataset (the audit, the Hub export, coverage, the gallery) looks up
each row's spec by its ``expected`` class, so one dataset can hold several classes.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ..schema import contract

#: Where the registered specs were read from.
DOJO_PIN = contract.MAILROOM_DOJO_COMMIT


@dataclass(frozen=True)
class ClassSpec:
    #: The class key, as ``expected`` carries it.
    key: str
    #: The specialist a row of this class is routed to (``expected_specialist``).
    specialist: str
    #: Every scored field and the type dojo scores it as.
    field_types: Mapping[str, str]
    #: The fields of the class's core extraction schema: valued on every document that speaks
    #: for the whole matter.
    core_fields: tuple[str, ...]
    #: Subclass tokens dojo allows for the class (``fold: allowed_set``), in its order.
    known_subclasses: tuple[str, ...]
    #: Subclass tokens this generator emits that dojo has not registered yet.
    new_subclasses: tuple[str, ...] = ()
    #: Closed vocabularies of label fields.
    vocabularies: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: Copied from dojo (True), or this generator's proposal awaiting registration (False).
    registered_in_dojo: bool = True
    #: Where the spec comes from, for the manifest.
    source: str = ""
    #: The subclasses this generator writes (coverage floors bind these); empty means all of them.
    emitted: tuple[str, ...] = ()
    #: The fields dojo's ``scoring.yaml`` scores; the rest are profile-only labels. Defaults to all.
    scored: frozenset[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.scored is None:
            object.__setattr__(self, "scored", frozenset(self.field_types))

    @property
    def list_fields(self) -> frozenset[str]:
        return frozenset(k for k, v in self.field_types.items() if v.startswith("entity_list"))

    @property
    def subclasses(self) -> tuple[str, ...]:
        return (*self.known_subclasses, *self.new_subclasses)

    @property
    def emitted_subclasses(self) -> tuple[str, ...]:
        return self.emitted or self.subclasses


INSURANCE_CLAIM = ClassSpec(
    key=contract.DOC_TYPE,
    specialist=contract.SPECIALIST,
    field_types=MappingProxyType(dict(contract.FIELD_TYPES)),
    core_fields=contract.CORE_FIELDS,
    known_subclasses=contract.KNOWN_SUBCLASSES,
    new_subclasses=contract.NEW_SUBCLASSES,
    vocabularies=MappingProxyType({
        "claim_type": contract.CLAIM_TYPES,
        "coverage_determination": contract.DETERMINATIONS,
        "intent": contract.INTENTS,
    }),
    source=contract.CONTRACT_PINS["extraction_schema"],
    # Every line's subclass: the CMS source tables (dojo's variant markers) and both health forms included.
    emitted=tuple(dict.fromkeys(contract.SUBCLASS_BY_LINE.values())),
)

#: ``scoring.yaml`` class ``correspondence`` and ``extraction-schema/correspondence/core.v3.yaml``.
CORRESPONDENCE_SUBCLASSES = ("email", "memo", "letter", "notice", "demand", "attorney_demand", "press_release",
                             "meeting_request", "other")
#: ``profile.yaml`` class ``correspondence``: the two label fields dojo does not score yet. The value
#: sets are those of dojo's label snapshot ``labels/hub-ccd040f6/documents.jsonl``.
TOPICS = ("general_business", "energy_market", "hr_personnel", "marketing_clients", "scheduling",
          "legal_contracts", "regulatory", "it_systems", "finance_earnings", "travel_logistics", "announcements")
SENTIMENTS = ("neutral", "positive", "negative")
_CORRESPONDENCE_SCORED = ("sender", "recipient", "additional_recipients", "communication_type",
                          "communication_date", "demand_amount", "action_items", "urgency", "intent",
                          "subject_matter", "keywords")
CORRESPONDENCE = ClassSpec(
    key="correspondence",
    specialist="correspondence_specialist",
    field_types=MappingProxyType({
        "sender": "name",
        "recipient": "name",
        "additional_recipients": "entity_list",
        "communication_type": "label",
        "communication_date": "date",
        "demand_amount": "money",
        "action_items": "entity_list",
        "urgency": "label",
        "intent": "label",
        "subject_matter": "free_text",
        "keywords": "entity_list:name",
        "content_topic": "label",
        "sentiment_label": "label",
    }),
    scored=frozenset(_CORRESPONDENCE_SCORED),
    core_fields=("sender", "recipient", "communication_date"),
    known_subclasses=CORRESPONDENCE_SUBCLASSES,
    vocabularies=MappingProxyType({
        "communication_type": CORRESPONDENCE_SUBCLASSES,
        "urgency": ("routine", "time-sensitive", "urgent", "critical"),
        "intent": ("payment_demand", "notice", "analysis", "request", "update", "meeting_invite",
                   "press_communication", "other"),
        "content_topic": TOPICS,
        "sentiment_label": SENTIMENTS,
    }),
    source="config/clients/mailroom-dataset/extraction-schema/correspondence/core.v3.yaml",
    # All nine: typed correspondence (``icm.mail.correspondence``) writes every subclass.
)

#: The ``other`` class: dojo's ``unknown_label``, the last-resort route. Not registered in dojo
#: yet; this is the proposed ``other/core.v1`` (scope doc, stack 12). ``key_facts`` is the
#: open-schema list of what a document states that no prepared schema asks for.
OTHER_KINDS = ("invoice", "receipt", "account_statement", "purchase_order", "shipping_notice", "marketing",
               "newsletter", "spam", "phishing", "blank_or_illegible", "personal", "other")
TRIAGE_ACTIONS = ("discard_spam", "archive", "reclaim", "review")
OTHER = ClassSpec(
    key="other",
    specialist="digital_forensics_expert",
    field_types=MappingProxyType({
        "other_kind": "label",
        "issuer": "name",
        "recipient": "name",
        "document_date": "date",
        "reference_number": "id",
        "total_amount": "money",
        "due_date": "date",
        "key_facts": "entity_list:free_text",
        "triage_action": "label",
        "reclaim_class": "label",
        "subject_matter": "free_text",
        "keywords": "entity_list:name",
    }),
    core_fields=("other_kind", "triage_action"),
    known_subclasses=(),
    new_subclasses=OTHER_KINDS,
    vocabularies=MappingProxyType({
        "other_kind": OTHER_KINDS,
        "triage_action": TRIAGE_ACTIONS,
        "reclaim_class": ("insurance_claim", "correspondence", "contract", "corporate_record", "merger_agreement",
                          "none"),
    }),
    registered_in_dojo=False,
    source="proposed other/core.v1 (docs/handoff/mailroom-dojo-requirements.md)",
)

REGISTRY: Mapping[str, ClassSpec] = MappingProxyType({s.key: s for s in (INSURANCE_CLAIM, CORRESPONDENCE, OTHER)})


def spec_for(class_key: str) -> ClassSpec:
    try:
        return REGISTRY[class_key]
    except KeyError:
        raise KeyError(f"no class spec for {class_key!r}; known: {sorted(REGISTRY)}") from None
