"""The Digital Forensics Expert's expected output: one row per claim attachment (``dfe.jsonl``)
and one archive package per claim file (``packages.jsonl``).

``dfe.jsonl`` says, for every attachment: its kind, its key facts (each verbatim at its spans in
the attachment's ``doc_text``, with its importance and the claim field it supports), how it
relates to the claim, its forensic flags and its disposition. The fact table and vocabularies
are ``icm.classes.attachment``.

``packages.jsonl`` is what the archivist should store: the claim form as the parent, with its
fields; the attachments as nested relations of it, each with its kind, the claim fields it
supports, flags and disposition; the claimant's cover letter and the carrier's own documents;
and what was detached (a stray from another claim). Every document of the claim file is in
exactly one place, and the package lists the same documents as the ``claim_file`` bundle.
"""

from __future__ import annotations

import re
from typing import Any

from ..classes import attachment as spec
from ..render.text import money
from ..schema import contract
from ..schema.labels import DocumentLabel

#: Roles the carrier writes; ``claim_form`` is the parent and ``cover_letter`` the claimant's letter.
#: ``claim_record`` is a CMS row's one document, not something a carrier writes about a claim.
CARRIER_ROLES = tuple(r for r in contract.CLAIM_LEVEL_ROLES if r not in ("claim_form", "claim_record"))


def _renderings(fact: spec.FactSpec, value: Any) -> list[str]:
    """How a fact's value is printed: one string, or one per item of a list."""
    if value is None or value == "" or value == []:
        return []
    if fact.type == "money":
        return [money(round(float(value) * 100))]
    if isinstance(value, list):
        return [str(v) for v in value if str(v)]
    return [str(value)]


def _spans(text: str, printed: str) -> list[tuple[int, int]]:
    """Every place ``printed`` stands in ``text`` as a whole (not inside a longer word or number)."""
    pattern = re.compile(r"(?<![\w$])" + re.escape(printed) + r"(?![\w])")
    return [(m.start(), m.end()) for m in pattern.finditer(text)]


def own_facts(kind: str, entities: dict[str, Any], text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """The attachment's own facts found verbatim in ``text``, and the names of those it states
    by construction that the text as delivered no longer shows (destroyed by noise). A list fact
    the text shows only in part is expected with its legible items; each lost item is named
    ``name[i]``, its place in the list as printed."""
    found, lost = [], []
    for fact in spec.FACTS.get(kind, ()):
        printed = _renderings(fact, entities.get(fact.name))
        if not printed:
            continue  # nothing to state (no witnesses listed)
        # A letterhead may print a name in capitals; the value stays as written, the span is the capitals.
        hits = [(p, _spans(text, p) or (_spans(text, p.upper()) if fact.type == "name" else [])) for p in printed]
        legible = [(p, s) for p, s in hits if s]
        if not legible:
            lost.append(fact.name)
            continue
        if fact.type == "entity_list":
            value: Any = [p for p, _ in legible]
            lost += [f"{fact.name}[{i}]" for i, (_, s) in enumerate(hits) if not s]
        elif fact.type == "money":
            value = round(float(entities[fact.name]), 2)
        else:
            value = entities[fact.name]
        spans = sorted(s for _, ss in legible for s in ss)
        found.append({"name": fact.name, "value": value, "type": fact.type, "importance": fact.importance,
                      "supports": fact.supports, "source": "attachment",
                      "spans": [list(s) for s in spans], "as_printed": [text[s:e] for s, e in spans]})
    return found, lost


def field_facts(doc: DocumentLabel) -> list[dict[str, Any]]:
    """The claim fields the attachment prints, each as a fact that supports that field."""
    out = []
    for name, label in doc.fields.items():
        if label.presence != "populated" or not label.spans:
            continue
        out.append({"name": name, "value": label.value, "type": contract.FIELD_TYPES[name],
                    "importance": "core" if name in contract.CORE_FIELDS else "supporting",
                    "supports": name, "source": "claim_field", "status": label.status,
                    "spans": [list(s) for s in label.spans], "as_printed": list(label.as_printed)})
    return out


def _forensics(flag: dict[str, Any], ids: list[str]) -> tuple[list[str], str, dict[str, Any]]:
    """Flags, disposition and extra relation facts of one document, from its file-defect flag."""
    kind = flag.get("file_defect")
    if kind == "conflict":
        return [spec.CONFLICT_FLAGS[flag["field"]]], "review", {}
    if kind == "stray":
        return ["stray"], "detach", {"belongs_to_claim": False, "claim_number": flag["belongs_to_claim"]}
    if kind == "duplicate":
        return ["duplicate"], "drop_duplicate", {"duplicate_of": ids[flag["duplicate_of_position"] - 1]}
    return [], "keep", {}


def expectations(claim: Any, documents: list[DocumentLabel], layouts: list[Any], flags: list[dict[str, Any]],
                 rows: list[dict[str, dict[str, Any]]], bundle_id: str | None) -> tuple[list[dict], dict]:
    """The claim file's ``dfe.jsonl`` rows and its ``packages.jsonl`` row. ``rows`` are the
    file's mailroom rows (``rows_for``), in file order; ``bundle_id`` is its ``claim_file``
    bundle's document id, if bundles are written."""
    ids = [r["ground_truth"]["document_id"] for r in rows]
    matter = rows[0]["ground_truth"]["matter_id"]
    out: list[dict[str, Any]] = []
    package: dict[str, Any] = {"matter_id": matter, "claim_id": claim.claim_id, "claim_number": claim.claim_number,
                               "claim_file_bundle": bundle_id, "parent": None, "attachments": [],
                               "correspondence": [], "carrier_documents": [], "detached": []}
    for position, (doc, layout, flag, row) in enumerate(zip(documents, layouts, flags, rows), start=1):
        gt = row["ground_truth"]
        entry = {"document_id": gt["document_id"], "filename": gt["filename"], "position": position,
                 "doc_kind": doc.doc_kind}
        if doc.group_role == "claim_form":
            fields = {n: l.value for n, l in doc.fields.items() if l.presence == "populated"}
            package["parent"] = {**entry, "class": gt["expected"], "subclass": gt["expected_subclass"],
                                 "fields": fields}
            continue
        if doc.group_role == "cover_letter":
            package["correspondence"].append(entry)
            continue
        if doc.group_role in CARRIER_ROLES:
            package["carrier_documents"].append({**entry, "group_role": doc.group_role})
            continue
        # An attachment: the DFE's to triage.
        forensic_flags, disposition, relation_extra = _forensics(flag, ids)
        facts, lost = own_facts(doc.doc_kind, (layout.entities if layout is not None else {}) or {}, doc.doc_text)
        facts = field_facts(doc) + facts
        relation = {"belongs_to_claim": True, "claim_number": claim.claim_number, "matter_id": matter,
                    "position": position, **relation_extra}
        out.append({
            "document_id": gt["document_id"], "filename": gt["filename"], "matter_id": matter,
            "claim_id": claim.claim_id, "attachment_kind": doc.doc_kind, "key_facts": facts,
            "facts_not_legible": lost, "relation": relation, "flags": forensic_flags, "disposition": disposition,
        })
        member = {**entry, "attachment_kind": doc.doc_kind,
                  "supports": sorted({f["supports"] for f in facts if f["supports"]}),
                  "flags": forensic_flags, "disposition": disposition}
        if disposition == "detach":
            package["detached"].append({**member, "belongs_to_claim": relation["claim_number"]})
        else:
            if "duplicate_of" in relation_extra:
                member["duplicate_of"] = relation_extra["duplicate_of"]
            package["attachments"].append(member)
    return out, package


def scored_fields(row: dict[str, Any]) -> dict[str, Any]:
    """A ``dfe.jsonl`` row as the proposed ``attachment/core.v1`` fields dojo would score:
    ``key_facts`` as the printed values (each verbatim in the text, so dojo's verified-text
    audit applies), once each, in the row's order."""
    printed: list[str] = []
    for fact in row["key_facts"]:
        for value in fact["as_printed"]:
            if value not in printed:
                printed.append(value)
    return {"attachment_kind": row["attachment_kind"], "key_facts": printed, "flags": list(row["flags"]),
            "disposition": row["disposition"]}
