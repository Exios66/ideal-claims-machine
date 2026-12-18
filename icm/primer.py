"""``icm primer``: what a specialist triaging the ``other`` bin, or the Digital Forensics Expert
reading a claim file, needs to know about each kind of document, written from the template
registries and a generated dataset so it cannot drift from what the generator produces (the
same rule as dojo's ADR-0018 and ADR-0019: prompts are generated from the schemas).

Three files:

- ``other-templates.json``: one card per ``other`` kind (what it looks like, the fields it
  states and how often, its triage action, cues to discard or reclaim, two examples), plus
  the hard positives that must be reclaimed. The ``other_templates`` tool of every specialist
  reads this file; the DFE owns the bin, and the core specialists use it when idle for long.
- ``attachment-templates.json``: one card per attachment kind for the DFE's attachment role
  (its key facts with importance and the claim field each supports, the claim fields it
  usually prints, two examples).
- ``other-bin-primer.md``: the same, for people and for prompts: the last-resort rule first.

Examples are drawn from the ``dev`` set only, and no card describes a layout drawn only for
held-out matters, so no calibration or held-out document is ever shown to a prompt; a dataset without experiment sets lends examples from its Hub ``train`` split.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .classes import attachment as attachment_spec
from .classes.registry import OTHER, OTHER_KINDS, TRIAGE_ACTIONS
from .mail.other import TRIAGE
from .world import reference as ref

#: The routing rule every classifier and triager is given.
LAST_RESORT_RULE = (
    "`other` is the final option. Choose it only when the document fails the definition of every named "
    "class (insurance_claim, correspondence, contract, corporate_record, merger_agreement, ...). A partial "
    "fit goes to that class, with review, never to `other`. A document in the `other` bin is still scored: "
    "extract its fields and its key facts, and give it a triage action."
)
#: What each triage action means.
ACTIONS = {
    "discard_spam": "unsolicited or deceptive mail: record its fields, then discard it",
    "archive": "legitimate business mail no class covers: keep it with its fields extracted",
    "reclaim": "a document of a named class that was misrouted: send it to that class's specialist",
    "review": "nothing to extract or not addressed to the business: a person decides",
}

CARDS: dict[str, dict[str, Any]] = {
    "invoice": {"looks_like": "A vendor's bill: letterhead, Bill To, invoice number, charges, amount due, payment due date. A past-due notice adds a late fee.",
                "cues": ["A standalone invoice is `other`; a bill inside a claim file is the claim's attachment.",
                         "An email asking someone to approve or pay an invoice is correspondence, not the invoice."]},
    "receipt": {"looks_like": "Proof of a payment already made: receipt number, date, items, total paid, tender.",
                "cues": ["A receipt sent with a claim to prove a loss is the claim's attachment."]},
    "account_statement": {"looks_like": "A periodic statement of an account: account number, statement date, previous balance, payments, new charges, new balance, due date.",
                          "cues": ["A demand for an overdue balance is correspondence (demand)."]},
    "purchase_order": {"looks_like": "A buyer's order to a vendor: PO number, order date, vendor, ship-to, items, order total.",
                       "cues": ["Signed terms of supply are a contract, not a purchase order."]},
    "shipping_notice": {"looks_like": "A packing slip or shipping notice: tracking number, ship date, deliver-to, contents.",
                        "cues": []},
    "marketing": {"looks_like": "A promotional mailer: brand letterhead, an offer with a code, an end date, an opt-out line.",
                  "cues": ["Discard as junk mail after extracting the issuer and the offer."]},
    "newsletter": {"looks_like": "A publication: issue and volume, date, headlines.", "cues": []},
    "spam": {"looks_like": "An unsolicited email promising a prize or reward, urging action now.",
             "cues": ["Discard. Never follow its links or reply."]},
    "phishing": {"looks_like": "An email imitating an account or security notice, asking to confirm details through a link.",
                 "cues": ["Discard and report. Never follow its links. Its brand is not the business's real vendor."]},
    "blank_or_illegible": {"looks_like": "A page with no legible content: a blank sheet, a smudged fax, stray marks.",
                           "cues": ["Route to review: a person checks whether a page of something else is missing."]},
    "personal": {"looks_like": "A personal note or card addressed to a person, not to the business.",
                 "cues": ["Route to review, so it reaches the person."]},
    "other": {"looks_like": "Business mail no class and no other kind covers (a permit renewal reminder, ...).",
              "cues": []},
}
#: Documents of named classes a weak classifier sends to ``other``: they must be reclaimed.
HARD_POSITIVES = {
    "claim_note": {"class": "insurance_claim",
                   "looks_like": "A terse note from an insured: a policy number, a date of loss, an amount, a name.",
                   "cues": ["However short, it reports a loss under a policy: it is an insurance_claim."]},
    "invoice_email": {"class": "correspondence",
                      "looks_like": "An email whose body quotes an invoice and asks for approval or payment.",
                      "cues": ["The email is correspondence (subclass email, intent request); the invoice it quotes is not attached."]},
    "dunning_letter": {"class": "correspondence",
                       "looks_like": "A letter demanding payment of an unpaid invoice, often arriving with that invoice.",
                       "cues": ["It is correspondence (subclass demand) even when it travels with an invoice, which stays `other`."]},
}

EXAMPLE_CHARS = 600


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _example_pool(dataset: Path) -> tuple[str, dict[str, dict], dict[str, dict], dict[str, str]]:
    truth = {r["filename"]: r for r in _read(dataset / "ground_truth.jsonl")}
    extended = {r["filename"]: r for r in _read(dataset / "extended.jsonl")}
    text = {r["filename"]: r["doc_text"] for r in _read(dataset / "default.jsonl")}
    has_sets = any("set" in r for r in extended.values())
    source = "dev" if has_sets else "train"
    allowed = {n for n, r in extended.items() if r.get("set") == "dev"} if has_sets else \
        {n for n, r in truth.items() if r["split"] == "train"}
    return source, {n: truth[n] for n in sorted(allowed)}, extended, text


def _examples(names: list[str], truth: dict[str, dict], text: dict[str, str]) -> list[dict[str, Any]]:
    return [{"document_id": truth[n]["document_id"], "filename": n, "excerpt": text[n][:EXAMPLE_CHARS]}
            for n in names[:2]]


def build_primer(dataset: str | Path, out_dir: str | Path) -> dict[str, Any]:
    dataset, out = Path(dataset), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    source, truth, extended, text = _example_pool(dataset)

    # --- the other bin ---------------------------------------------------------------------
    by_kind: dict[str, list[str]] = defaultdict(list)
    printed: dict[str, Counter[str]] = defaultdict(Counter)
    for name, row in truth.items():
        ext = extended[name]
        kind = row["expected_subclass"] if row["expected"] == "other" else ext["doc_kind"]
        if row["expected"] != "other" and kind not in HARD_POSITIVES:
            continue
        by_kind[kind].append(name)
        for field, label in ext["fields"].items():
            if label["presence"] == "populated" and label["spans"]:
                printed[kind][field] += 1
    other_cards = []
    for kind in OTHER_KINDS:
        n = len(by_kind[kind])
        other_cards.append({
            "kind": kind, "class": OTHER.key, "triage_action": TRIAGE[kind], **CARDS[kind],
            "fields_stated": {f: round(c / n, 2) for f, c in printed[kind].most_common()} if n else {},
            "examples": _examples(by_kind[kind], truth, text),
        })
    hard = [{"kind": kind, "triage_action": "reclaim", "reclaim_class": card["class"], **card,
             "examples": _examples(by_kind[kind], truth, text)} for kind, card in HARD_POSITIVES.items()]
    other_doc = {"schema": "icm.other_templates/v1", "examples_from": source, "rule": LAST_RESORT_RULE,
                 "triage_actions": {a: ACTIONS[a] for a in TRIAGE_ACTIONS}, "owner": OTHER.specialist,
                 "fields": dict(OTHER.field_types), "kinds": other_cards, "reclaim": hard}

    # --- the DFE's attachments -------------------------------------------------------------
    att_names: dict[str, list[str]] = defaultdict(list)
    claim_fields: dict[str, Counter[str]] = defaultdict(Counter)
    for name, row in truth.items():
        if row["group_role"] in attachment_spec.ATTACHMENT_KINDS:
            att_names[row["group_role"]].append(name)
            for field, label in extended[name]["fields"].items():
                if label["presence"] == "populated" and label["spans"]:
                    claim_fields[row["group_role"]][field] += 1
    att_cards = []
    for kind in attachment_spec.ATTACHMENT_KINDS:
        n = len(att_names[kind])
        att_cards.append({
            "kind": kind, "label": ref.ATTACHMENT_LABELS[kind],
            "key_facts": [{"name": f.name, "type": f.type, "importance": f.importance, "supports": f.supports}
                          for f in attachment_spec.FACTS[kind]],
            "claim_fields_printed": {f: round(c / n, 2) for f, c in claim_fields[kind].most_common()} if n else {},
            "examples": _examples(att_names[kind], truth, text),
        })
    att_doc = {"schema": "icm.attachment_templates/v1", "examples_from": source,
               "fields": dict(attachment_spec.FIELD_TYPES), "flags": list(attachment_spec.FLAGS),
               "dispositions": list(attachment_spec.DISPOSITIONS), "kinds": att_cards}

    (out / "other-templates.json").write_text(json.dumps(other_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "attachment-templates.json").write_text(json.dumps(att_doc, indent=2, sort_keys=True) + "\n",
                                                   encoding="utf-8")
    (out / "other-bin-primer.md").write_text(_markdown(other_doc, att_doc), encoding="utf-8")
    return {"out": str(out), "examples_from": source, "other_kinds": len(other_cards), "reclaim": len(hard),
            "attachment_kinds": len(att_cards)}


def _markdown(other_doc: dict[str, Any], att_doc: dict[str, Any]) -> str:
    lines = ["# The other bin and claim attachments: a primer", "",
             ("Generated by `icm primer` from the template registries and the dataset's "
              f"`{other_doc['examples_from']}` documents. Do not edit by hand."), "",
             "## The rule", "", other_doc["rule"], "",
             (f"The bin is owned by the Digital Forensics Expert (`{other_doc['owner']}`). When it is idle it pans "
              "the bin for documents the classifier missed. A core specialist idle for long takes a turn too, "
              "with this primer and the `other_templates` tool; responsibility stays with the DFE."), "",
             "## Triage actions", ""]
    lines += [f"- `{a}`: {d}" for a, d in other_doc["triage_actions"].items()]
    lines += ["", "## Reclaim: these are not `other`", ""]
    for card in other_doc["reclaim"]:
        lines += [f"### {card['kind']} → `{card['reclaim_class']}`", "", card["looks_like"], ""]
        lines += [f"- {c}" for c in card["cues"]] + [""]
    lines += ["## Kinds of `other`", ""]
    for card in other_doc["kinds"]:
        lines += [f"### {card['kind']} (triage: `{card['triage_action']}`)", "", card["looks_like"], ""]
        if card["fields_stated"]:
            lines.append("Fields it states: " + ", ".join(f"`{f}` ({s:.0%})" for f, s in card["fields_stated"].items()))
            lines.append("")
        lines += [f"- {c}" for c in card["cues"]]
        if card["cues"]:
            lines.append("")
        for ex in card["examples"][:1]:
            lines += ["```", ex["excerpt"].rstrip(), "```", ""]
    lines += ["## Claim attachments (the DFE's attachment role)", "",
              ("Report the kind, the key facts verbatim with the claim field each supports, flags "
               f"({', '.join('`' + f + '`' for f in att_doc['flags'])}) and a disposition "
               f"({', '.join('`' + d + '`' for d in att_doc['dispositions'])})."), ""]
    for card in att_doc["kinds"]:
        facts = ", ".join(f"`{f['name']}`" + (f" → `{f['supports']}`" if f["supports"] else "")
                          + (" (core)" if f["importance"] == "core" else "") for f in card["key_facts"])
        lines += [f"### {card['kind']}: {card['label']}", "", f"Key facts: {facts}.", ""]
    return "\n".join(lines).rstrip() + "\n"
