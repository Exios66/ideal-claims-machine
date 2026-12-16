"""Document roles: what each ``group_role`` the generator writes means for its class.

mailroom-dojo reads a document's ``group_role`` through its client's ``document-roles.yaml``
(dojo ADR-0027; the file arrives with its pull request #105, step S2 of its synthetic claims
design). Each role token of a class sits in one group:

- ``claim_level``: speaks for the whole claim (or, for correspondence, for itself) and carries
  the class core;
- ``attachment``: values only what it prints; its absences are labelled;
- ``package``: several documents read as one input (a separate dataset revision).

A token the file does not list for its class is an ``unknown_group_role`` error in dojo's label
quality gate. ``DOJO_ROLES`` is a copy of that file at ``DOJO_ROLES_COMMIT``; ``ADDITIONS`` are
the tokens this generator writes that it does not list yet, which the handoff asks dojo to add
(item 6). ``ROLES`` is both together: every role the generator writes must be in it.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from . import attachment

GROUPS = ("claim_level", "attachment", "package")

#: dojo's ``config/clients/mailroom-dataset/document-roles.yaml`` on its pull request #105.
DOJO_ROLES_COMMIT = "fa3b5768c2d7b5c7c12bce11f0d414c11190ab69"
DOJO_ROLES: Mapping[str, Mapping[str, tuple[str, ...]]] = MappingProxyType({
    "insurance_claim": MappingProxyType({
        "claim_level": ("claim_form", "determination_letter", "adjuster_report", "reservation_of_rights"),
        "attachment": ("cover_letter", "police_report", "medical_bill", "repair_estimate", "contractor_estimate",
                       "receipts"),
        "package": ("claim_submission", "claim_file"),
    }),
    "correspondence": MappingProxyType({
        "claim_level": ("correspondence",),
    }),
})

#: Roles this generator writes that ``DOJO_ROLES`` does not list: every attachment kind of the
#: attachment library beyond dojo's six, the terse claim note (a must-not-be-other hard positive,
#: which speaks for its claim), and the ``other`` class's one role (dojo's DFE design puts it in
#: the expert's overlay, so it exists only while the expert is on).
ADDITIONS: Mapping[str, Mapping[str, tuple[str, ...]]] = MappingProxyType({
    "insurance_claim": MappingProxyType({
        "claim_level": ("claim_note", "claim_record"),
        "attachment": tuple(sorted(set(attachment.ATTACHMENT_KINDS)
                                   - set(DOJO_ROLES["insurance_claim"]["attachment"]))),
    }),
    "other": MappingProxyType({
        "claim_level": ("other_document",),
    }),
})


def _merge() -> Mapping[str, Mapping[str, tuple[str, ...]]]:
    merged: dict[str, dict[str, tuple[str, ...]]] = {}
    for source in (DOJO_ROLES, ADDITIONS):
        for doc_class, groups in source.items():
            for group, tokens in groups.items():
                have = merged.setdefault(doc_class, {}).get(group, ())
                merged[doc_class][group] = have + tuple(t for t in tokens if t not in have)
    return MappingProxyType({c: MappingProxyType(g) for c, g in merged.items()})


#: Every role the generator writes, by class and group.
ROLES = _merge()


def group_of(doc_class: str, role: str | None) -> str | None:
    """The group of ``role`` in ``doc_class``; no role is a standalone, claim-level document.

    ``None`` for a token the class does not list, as dojo's gate would report it.
    """
    if not role:
        return "claim_level"
    for group, tokens in ROLES.get(doc_class, {}).items():
        if role in tokens:
            return group
    return None


#: The role every correspondence document carries. The Hub gives it to the members of its email
#: threads; dojo reads it as claim-level, exactly as it reads a message with no role, so a message
#: on its own carries it too and no routing column is left empty. Its kind (email, memo, demand,
#: ...) is its subclass and its ``doc_kind``, never its role.
CORRESPONDENCE_ROLE = "correspondence"
