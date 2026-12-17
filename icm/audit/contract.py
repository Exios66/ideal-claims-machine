"""Audit a written dataset against the mailroom contract.

Reads only the files on disk, so it checks what a consumer will actually load.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .. import splits
from ..classes import REGISTRY
from ..classes import attachment as dfe_spec
from ..export import mailroom
from ..noise.text import EMPTY_CAUSE
from ..rules.rederive import rederive
from ..schema import contract
from ..schema.extraction import ClaimExtraction

#: Scalar fields whose label must appear verbatim in the document text.
VERBATIM_TYPES = ("id", "name", "date")


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def audit(dataset_dir: str | Path) -> list[str]:
    """Return every finding; an empty list means the dataset conforms."""
    root = Path(dataset_dir)
    findings: list[str] = []
    manifest = json.loads((root / "manifest.json").read_text())
    for name, info in manifest["files"].items():
        if not (root / name).is_file():
            findings.append(f"{name}: listed in the manifest but missing")
        elif hashlib.sha256((root / name).read_bytes()).hexdigest() != info["sha256"]:
            findings.append(f"{name}: sha256 differs from the manifest")

    default_rows = _read(root / "default.jsonl")
    default = {r["filename"]: r for r in default_rows}
    truth = _read(root / "ground_truth.jsonl")
    if len(default) != len(default_rows):
        findings.append("default.jsonl repeats a filename")
    if len({r["filename"] for r in truth}) != len(truth):
        findings.append("ground_truth.jsonl repeats a filename")
    if set(default) != {r["filename"] for r in truth}:
        findings.append("default.jsonl and ground_truth.jsonl do not hold the same documents")

    extended = {r["filename"]: r for r in _read(root / "extended.jsonl")} if (root / "extended.jsonl").exists() else {}
    labels = {name: r["fields"] for name, r in extended.items()}
    written = {name: r.get("content_noise", {}).get("fields", {}) for name, r in extended.items()}
    # Text noise and OCR damage what was printed ("examp1e.com"), so the check reads clean text only:
    # a noisy set is checked through the clean set of the same config, which prints the same values.
    generated = manifest.get("config", {})
    if generated.get("text_grade", "T0") == "T0" and generated.get("image_grade", "Q1") == "Q1":
        findings += audit_fiction(default_rows)
    by_matter = _audit_rows(truth, default, findings, labels, written)
    for name, record in extended.items():
        text = default.get(name, {}).get("doc_text", "")
        for field, label in record["fields"].items():
            if len(label["spans"]) != len(label["as_printed"]):
                findings.append(f"{name}: {field} has {len(label['spans'])} spans for "
                                f"{len(label['as_printed'])} printed values")
            for (start, end), printed in zip(label["spans"], label["as_printed"]):
                if text[start:end] != printed:
                    findings.append(f"{name}: {field} span does not hold its printed value")

    # The evidence for topic and tone is read where it was printed: doc_text at T0/Q1, the scan's
    # clean text at Q2-Q5. T1-T4 keep no clean text, so nothing is checked there.
    renditions = _read(root / "renditions.jsonl") if (root / "renditions.jsonl").exists() else []
    scan_text = {r["filename"]: r["clean_text"] for r in renditions if "clean_text" in r}
    if generated.get("text_grade", "T0") == "T0":
        scanned = generated.get("image_grade", "Q1") != "Q1"
        for row in truth:
            name = row["filename"]
            if name in extended and (not scanned or name in scan_text):
                findings += _evidence_findings(row, extended[name], scan_text[name] if scanned
                                               else default.get(name, {}).get("doc_text", ""))

    ids = {r["document_id"] for r in truth}
    for matter, rows in by_matter.items():
        sets = {extended.get(r["filename"], {}).get("set") for r in rows}
        if len(sets) > 1:
            findings.append(f"{matter}: the claim file's documents are in different experiment sets {sorted(map(str, sets))}")
        (set_name,) = sets if len(sets) == 1 else (None,)
        want = splits.hf_split(set_name) if set_name else mailroom.matter_split(matter)
        if {r["split"] for r in rows} != {want}:
            findings.append(f"{matter}: the claim file's documents are not all in the matter's split "
                            f"{want!r}, so a claim would leak across splits")
        for row in rows:
            siblings = {r["document_id"] for r in rows} - {row["document_id"]}
            if set(row["related_document_ids"]) != siblings or not siblings <= ids:
                findings.append(f"{row['filename']}: related_document_ids do not match matter {matter}")

    if manifest.get("config", {}).get("splits"):
        findings += audit_experiment_sets(root, manifest, truth, extended)
    if (root / "other_bin.jsonl").exists() or manifest.get("config", {}).get("other_mail"):
        findings += audit_other_bin(root, truth)
    if (root / "dfe.jsonl").exists() or (root / "packages.jsonl").exists():
        findings += audit_dfe(root, default, truth, extended, by_matter)

    # A scanned grade's PDF states the clean text; its doc_text is what OCR read from the scan.
    clean: dict[str, str] = {}
    if (root / "renditions.jsonl").exists():
        clean = {r["filename"]: r["clean_text"] for r in _read(root / "renditions.jsonl") if "clean_text" in r}
    if (root / "bundles.jsonl").exists():
        findings += audit_bundles(root, default, {r["document_id"]: r for r in truth}, clean)
    elif manifest.get("config", {}).get("bundles"):
        findings.append("bundles.jsonl is missing although the config asks for claim packages")

    wants_pdf = "pdf" in manifest.get("config", {}).get("renditions", [])
    if (root / "renditions.jsonl").exists():
        findings += audit_renditions(root, default, clean)
    elif wants_pdf or (root / "pdf").exists() or (root / "pages").exists():
        # Rendered files that nothing indexes cannot be checked against their text or hashes.
        findings.append("renditions.jsonl is missing: the rendered PDFs and page images cannot be audited")

    determinations: dict[str, str] = {}
    for line in _read(root / "claims.jsonl"):
        again = rederive(line["claim"])
        decision = line["decision"]
        determinations[line["claim"]["claim_id"]] = again["determination"]
        if (again["determination"], again["reasons"], again["payable_cents"]) != (
                decision["determination"], sorted(decision["reasons"]), decision["payable_cents"]):
            findings.append(f"{line['claim']['claim_id']}: stored decision does not match re-derivation")
    findings += _audit_determinations(truth, default, determinations)
    return findings


#: The labels of a correspondence document that carry printed evidence (``label_evidence``).
EVIDENCED_FIELDS = ("content_topic", "sentiment_label")


def _evidence_findings(row: dict[str, Any], ext: dict[str, Any], text: str) -> list[str]:
    """A correspondence row's topic and tone against the evidence it printed: both fields are
    populated, the topic's cue is in ``text``, a non-neutral tone has its sentence in ``text`` and a
    neutral one has none. ``text`` is the text the evidence was printed in (``doc_text`` at T0/Q1, a
    scan's clean text at Q2-Q5)."""
    from ..export.mail import decode_fields
    from ..mail import topics

    if row["expected"] != "correspondence":
        return []
    where = f"{row['filename']}: "
    try:
        presence = json.loads(row["gt_fields"]["gt_presence"])
        value = decode_fields(row["gt_fields"], {f: "label" for f in EVIDENCED_FIELDS})
    except (KeyError, TypeError, ValueError):
        return []  # reported by the row checks
    findings = [where + f"{f} is not populated" for f in EVIDENCED_FIELDS if presence.get(f) != "populated"]
    evidence = ext.get("label_evidence")
    if not isinstance(evidence, dict):
        return findings + [where + "has no label_evidence for content_topic and sentiment_label"]
    cue = (evidence.get("content_topic") or {}).get("cue")
    if not isinstance(cue, str) or cue not in text:
        findings.append(where + "content_topic cue is not in the text")
    elif not topics.cue_supports(value["content_topic"], cue):
        findings.append(where + f"content_topic {value['content_topic']!r} cannot state the cue {cue!r}: "
                        "it is not a phrase the generator prints for that topic")
    sentence = (evidence.get("sentiment_label") or {}).get("sentence")
    if (sentence is None) != (value["sentiment_label"] == "neutral"):
        findings.append(where + f"sentiment_label {value['sentiment_label']!r} disagrees with its evidence "
                        f"(tone sentence {sentence!r})")
    elif sentence is not None and sentence not in text:
        findings.append(where + "sentiment_label sentence is not in the text")
    elif sentence is not None and sentence not in topics.sentences_for(value["sentiment_label"]):
        findings.append(where + f"sentiment_label {value['sentiment_label']!r} is not one of the tones of its "
                        f"sentence {sentence!r}")
    return findings


def _audit_determinations(truth: list[dict[str, Any]], default: dict[str, dict[str, Any]],
                          determinations: dict[str, str]) -> list[str]:
    """A letter's determination label is its claim's re-derived determination, not just a valid word."""
    findings: list[str] = []
    for row in truth:
        try:
            label = mailroom.decode_gt_fields(row["gt_fields"]).get("coverage_determination")
        except (KeyError, TypeError, ValueError):
            continue  # reported by the row checks
        if label is None:
            continue
        metadata = default.get(row["filename"], {}).get("metadata")
        claim_id = metadata.get("icm_claim_id") if isinstance(metadata, dict) else None
        if not isinstance(claim_id, str) or claim_id not in determinations:
            findings.append(f"{row['filename']}: coverage_determination has no claim to check against "
                            f"(metadata.icm_claim_id {claim_id!r})")
            continue
        if determinations[claim_id] != label:
            findings.append(f"{row['filename']}: coverage_determination {label!r} is not the claim's "
                            f"re-derived determination {determinations[claim_id]!r}")
    return findings


#: Extractability statuses (spec section 9) under which a field is left unscored.
UNSCORED_STATUSES = ("unreadable", "ambiguous")


def _audit_rows(truth: list[dict[str, Any]], default: dict[str, dict[str, Any]],
                findings: list[str], labels: dict[str, dict[str, Any]] | None = None,
                written: dict[str, dict[str, Any]] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Row checks shared by documents and bundles: identity, routing, schema, labels verbatim.

    ``labels`` are each row's field labels (the sidecar or composition record), whose
    extractability status says which fields text noise left degraded or unreadable.
    """
    labels = labels or {}
    written = written or {}
    by_matter: dict[str, list[dict[str, Any]]] = {}
    for row in truth:
        name = row["filename"]
        where = f"{name}: "
        text = default.get(name, {}).get("doc_text", "")
        if not text and row.get("review_reason") != EMPTY_CAUSE:
            findings.append(where + "no document text")
            continue
        if row["expected"] != contract.DOC_TYPE:
            _audit_class_row(row, text, findings, labels.get(name, {}))
            by_matter.setdefault(row["matter_id"], []).append(row)
            continue
        gt = row["gt_fields"]
        try:
            presence = json.loads(gt["gt_presence"])
            native = mailroom.decode_gt_fields(gt)
        except (KeyError, TypeError, ValueError) as err:
            findings.append(where + f"gt_fields do not decode: {err}")
            continue
        if not isinstance(presence, dict):
            findings.append(where + "gt_presence is not a mapping of field to code")
            continue
        status = {f: l.get("status", "clear") for f, l in labels.get(name, {}).items()}
        unreadable = [f for f in contract.FIELD_TYPES if status.get(f) in UNSCORED_STATUSES]
        # Content noise: a field the claimant did not know is absent, on purpose.
        unknown = [f for f, c in written.get(name, {}).items() if c["kind"] == "unknown"]
        for f, c in written.get(name, {}).items():
            if c["kind"] == "misstate" and status.get(f) not in ("misstated", "degraded", "unreadable"):
                findings.append(where + f"{f} was misstated on the page but is not labelled misstated")

        if row["document_id"] != mailroom.document_id(name):
            findings.append(where + "document_id does not follow the mailroom rule")
        if row["split"] != mailroom.split_of(name):
            findings.append(where + "split does not follow the md5(filename) rule")
        if row["content_sha256"] != mailroom.content_sha256(text):
            findings.append(where + "content_sha256 does not match the text")
        if row["normalized_text_sha256"] != mailroom.normalized_text_sha256(text):
            findings.append(where + "normalized_text_sha256 does not match the text")
        if row["expected"] != contract.DOC_TYPE:
            findings.append(where + f"expected class is {row['expected']!r}")
        elif row["expected_specialist"] != REGISTRY[row["expected"]].specialist:
            findings.append(where + f"routed to {row['expected_specialist']!r}, not the class's specialist")
        if row["expected_subclass"] not in (*contract.KNOWN_SUBCLASSES, *contract.NEW_SUBCLASSES):
            findings.append(where + f"unknown subclass {row['expected_subclass']!r}")
        degraded = {f for f, s in status.items() if s == "degraded"}
        findings += [where + f for f in cms_findings(row, native, presence, text, degraded)]
        # insurance_claim/core@v4: a document that speaks for the claim states all seven core fields.
        # Under text noise a core field may be unreadable instead; the document then goes to review.
        if row["group_role"] in contract.CLAIM_LEVEL_ROLES:
            missing = [f for f in contract.CORE_FIELDS
                       if presence.get(f) != "populated" and f not in unreadable and f not in unknown]
            if missing:
                findings.append(where + f"claim-level document lacks core v4 fields: {missing}")
        lost_core = [f for f in contract.CORE_FIELDS if f in unreadable or f in unknown]
        if lost_core and (row.get("review_expected"), row.get("expected_stage")) != ("true", "review"):
            findings.append(where + f"core fields {lost_core} are unreadable but the document is not routed to review")
        if row.get("review_expected") == "true" and not row.get("review_reason"):
            findings.append(where + "routed to review without a review_reason")

        try:
            ClaimExtraction.model_validate(native, context={"unscored": unreadable})
        except ValidationError as err:
            findings.append(where + f"labels break the extraction schema: {err.errors()[0]['msg']}")

        # Label completeness: every scored field carries a decided label and every routing
        # column is filled, so no generated document ever enters an annotation queue.
        # The one exception: a field text noise made unreadable is left unscored on purpose.
        undecided = [f for f in contract.FIELD_TYPES if presence.get(f) not in contract.DECIDED_PRESENCE_CODES
                     and not (presence.get(f) == "pending_annotation" and f in unreadable)]
        if undecided:
            findings.append(where + f"fields without a decided label: {undecided}")
        scored_unreadable = [f for f in unreadable if presence.get(f) != "pending_annotation"]
        if scored_unreadable:
            findings.append(where + f"unreadable fields are still scored: {scored_unreadable}")
        unrouted = [c for c in contract.ROUTING_COLUMNS if row.get(c) in (None, "")]
        if unrouted:
            findings.append(where + f"routing columns left empty: {unrouted}")

        for field, kind in contract.FIELD_TYPES.items():
            value, code = native[field], presence.get(field)
            empty = value in (None, [])
            if code not in contract.PRESENCE_CODES:
                findings.append(where + f"{field} has no valid presence code")
            elif empty != (code != "populated"):
                findings.append(where + f"{field} value and presence code {code!r} disagree")
            if empty:
                continue
            if status.get(field) == "degraded":
                # Degraded: the page prints a damaged form; its spans are checked against what it prints.
                continue
            if kind in VERBATIM_TYPES and str(value) not in text:
                findings.append(where + f"{field} value {value!r} is not in the text verbatim")
            if kind == "money":
                try:
                    amount = float(value)
                except (TypeError, ValueError):
                    findings.append(where + f"{field} value {value!r} is not an amount")
                else:
                    if mailroom_money(amount) not in text:
                        findings.append(where + f"{field} amount {value} is not printed in the text")
            if field in ("damages_description", "denial_reasons", "supporting_documents"):
                for piece in value if isinstance(value, list) else [value]:
                    if not isinstance(piece, str):
                        findings.append(where + f"{field} entry {piece!r} is not text")
                    elif piece not in text:
                        findings.append(where + f"{field} entry {piece[:40]!r} is not in the text verbatim")
        by_matter.setdefault(row["matter_id"], []).append(row)
    return by_matter


#: The shapes of a CMS supporting-document item (``cms_doc_ref``): what the scorer parses.
DOC_REF = re.compile(r"provider NPI \d{10}|NDC \d{11}|facility provider \d{2}\d{2}[A-Z]{2}|HCPCS detail \(\d+ codes\)")


def cms_findings(row: dict[str, Any], native: dict[str, Any], presence: dict[str, Any], text: str,
                 degraded: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """The ``cms_desynpuf`` rules (dojo's variant) for a CMS Medicare record, and the reverse: a
    document that is not one may not wear a CMS label. ``degraded`` names fields whose printed
    form text noise damaged, which are not checked against the text."""
    from ..world import medical

    is_cms_label = row["expected_subclass"] in contract.CMS_SOURCE_TABLES
    is_record = row["group_role"] == "claim_record"
    if not is_cms_label and not is_record:
        out = []
        if native.get("insurer") == contract.CMS_INSURER:
            out.append(f"insurer is {contract.CMS_INSURER!r} but the document is not a CMS record")
        if native.get("intent") == "claim_data_record":
            out.append("intent is 'claim_data_record' but the document is not a CMS record")
        return out
    if is_cms_label != is_record:
        return [(f"subclass {row['expected_subclass']!r} and group role {row['group_role']!r} disagree: "
                 "a CMS subclass labels a claim_record, and the document is not a CMS record otherwise")]
    out = []
    if native.get("claim_type") != "health":
        out.append(f"cms_desynpuf: claim_type is {native.get('claim_type')!r}, not 'health'")
    if presence.get("insurer") == "populated" and native.get("insurer") != contract.CMS_INSURER:
        out.append(f"cms_desynpuf: insurer is {native.get('insurer')!r}, not {contract.CMS_INSURER!r}")
    if native.get("intent") != "claim_data_record":
        out.append(f"cms_desynpuf: intent is {native.get('intent')!r}, not 'claim_data_record'")
    for field in ("adjuster", "denial_reasons"):
        if presence.get(field) != "schema_documented_absence":
            out.append(f"cms_desynpuf: {field} must be schema_documented_absence, is {presence.get(field)!r}")
    items = native.get("supporting_documents") or []
    for item in items:
        if not isinstance(item, str) or not DOC_REF.fullmatch(item):
            out.append(f"cms_desynpuf: supporting_documents item {item!r} has no cms_doc_ref shape")
            continue
        if item not in text and "supporting_documents" not in degraded:
            out.append(f"cms_desynpuf: supporting_documents item {item!r} is not in the text verbatim")
        if item.startswith("provider NPI") and medical.npi_is_valid(item.split()[-1]):
            out.append(f"cms_desynpuf: NPI {item.split()[-1]} passes the Luhn check, so it could be real")
    return out


#: List fields whose every entry is printed verbatim (``keywords`` name the document, not its text).
VERBATIM_LIST_FIELDS = ("key_facts", "action_items", "additional_recipients")


def _audit_class_row(row: dict[str, Any], text: str, findings: list[str], labels: dict[str, Any]) -> None:
    """A row of a class other than ``insurance_claim``, checked against its class spec
    (``icm.classes``): identity, routing, a decided label on every field of the spec, closed
    vocabularies, and every printed value verbatim in the text."""
    from ..export.mail import decode_fields

    name = row["filename"]
    where = f"{name}: "
    if row["document_id"] != mailroom.document_id(name):
        findings.append(where + "document_id does not follow the mailroom rule")
    if row["split"] != mailroom.split_of(name):
        findings.append(where + "split does not follow the md5(filename) rule")
    if row["content_sha256"] != mailroom.content_sha256(text):
        findings.append(where + "content_sha256 does not match the text")
    if row["normalized_text_sha256"] != mailroom.normalized_text_sha256(text):
        findings.append(where + "normalized_text_sha256 does not match the text")
    spec = REGISTRY.get(row["expected"])
    if spec is None:
        findings.append(where + f"expected class {row['expected']!r} has no class spec")
        return
    if row["expected_specialist"] != spec.specialist:
        findings.append(where + f"routed to {row['expected_specialist']!r}, not the class's specialist")
    if row["expected_subclass"] not in spec.subclasses:
        findings.append(where + f"unknown subclass {row['expected_subclass']!r} for {spec.key}")
    unrouted = [c for c in contract.ROUTING_COLUMNS if row.get(c) in (None, "")]
    if unrouted:
        findings.append(where + f"routing columns left empty: {unrouted}")
    if row.get("review_expected") == "true" and not row.get("review_reason"):
        findings.append(where + "routed to review without a review_reason")
    gt = row["gt_fields"]
    try:
        presence = json.loads(gt["gt_presence"])
        native = decode_fields(gt, dict(spec.field_types))
    except (KeyError, TypeError, ValueError) as err:
        findings.append(where + f"gt_fields do not decode: {err}")
        return
    if not isinstance(presence, dict):
        findings.append(where + "gt_presence is not a mapping of field to code")
        return
    if set(presence) != set(spec.field_types):
        findings.append(where + f"gt_presence does not name exactly the fields of {spec.key}")
    status = {f: l.get("status", "clear") for f, l in labels.items()}
    # A class's core fields, as for claims: one that noise left unreadable sends the document to review.
    lost_core = [f for f in spec.core_fields if status.get(f) in UNSCORED_STATUSES]
    if lost_core and (row.get("review_expected"), row.get("expected_stage")) != ("true", "review"):
        findings.append(where + f"core fields {lost_core} are unreadable but the document is not routed to review")
    for field, kind in spec.field_types.items():
        value, code = native[field], presence.get(field)
        unscored = status.get(field) in UNSCORED_STATUSES
        if code not in contract.DECIDED_PRESENCE_CODES and not (code == "pending_annotation" and unscored):
            findings.append(where + f"{field} has no decided label")
            continue
        empty = value in (None, [])
        if empty != (code != "populated"):
            findings.append(where + f"{field} value and presence code {code!r} disagree")
        if empty or status.get(field) == "degraded":
            continue
        if field in spec.vocabularies and value not in spec.vocabularies[field]:
            findings.append(where + f"{field} value {value!r} is outside its vocabulary")
        if kind in VERBATIM_TYPES and str(value) not in text:
            findings.append(where + f"{field} value {value!r} is not in the text verbatim")
        if kind == "money" and not _is_number(value):
            findings.append(where + f"{field} amount {value!r} is not a number")
        elif kind == "money" and mailroom_money(float(value)) not in text:
            findings.append(where + f"{field} amount {value} is not printed in the text")
        if field in VERBATIM_LIST_FIELDS:
            missing = [v for v in value if v not in text]
            if missing:
                findings.append(where + f"{field} entry {missing[0][:40]!r} is not in the text verbatim")
    if row["expected_subclass"] != native.get("other_kind", row["expected_subclass"]):
        findings.append(where + "the subclass of an other document must be its other_kind")


def _is_number(value: Any) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


#: Hosts reserved for documentation and testing (RFC 2606, RFC 6761): the only ones a document may name.
RESERVED_HOSTS = ("example.com", "example.org", "example.net")
RESERVED_SUFFIXES = (".example", ".test", ".invalid", ".example.com", ".example.org", ".example.net")
PHONE = re.compile(r"\(\d{3}\) \d{3}-\d{4}|\b\d{3}[-.]\d{3}[-.]\d{4}\b")
MAIL_HOST = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
URL_HOST = re.compile(r"\b(?:https?://|www\.)([\w-]+(?:\.[\w-]+)+)")


def _reserved(host: str) -> bool:
    host = host.lower().rstrip(".")
    return host in RESERVED_HOSTS or host.endswith(RESERVED_SUFFIXES)


def audit_fiction(rows: list[dict[str, Any]]) -> list[str]:
    """Nothing a document prints reaches a real person or place on the network: every phone
    number is in the range reserved for fiction (555-0100 to 555-0199) and every mail address and
    link names a reserved domain."""
    findings: list[str] = []
    for row in rows:
        text, where = row["doc_text"], f"{row['filename']}: "
        for phone in PHONE.findall(text):
            if not re.search(r"555[-.]01\d\d$", phone):
                findings.append(where + f"phone number {phone} is not in the 555-0100 to 555-0199 range")
        for host in (*MAIL_HOST.findall(text), *URL_HOST.findall(text)):
            if not _reserved(host):
                findings.append(where + f"{host} is not a reserved domain")
    return findings


def mailroom_money(amount: float) -> str:
    return f"${amount:,.2f}"


def audit_renditions(root: Path, default: dict[str, dict[str, Any]], clean: dict[str, str] | None = None) -> list[str]:
    """PDF and page-image checks: files match their hashes, the PDF states exactly the words of
    ``doc_text`` in the same order, uses only the vendored fonts, carries the marking band and
    provenance."""
    from pypdf import PdfReader

    from ..render.to_pdf import PROVENANCE_SUBJECT, VENDORED_FONT_NAMES, pdf_text

    findings: list[str] = []
    records = _read(root / "renditions.jsonl")
    unrendered = sorted(set(default) - {r["filename"] for r in records})
    if unrendered:
        findings.append(f"renditions.jsonl has no record for {len(unrendered)} document(s), e.g. {unrendered[0]}")
    for record in records:
        where = f"{record['filename']}: "
        pdf_path = root / record["pdf"]["path"]
        if not pdf_path.is_file():
            findings.append(where + "pdf is missing")
            continue
        data = pdf_path.read_bytes()
        if hashlib.sha256(data).hexdigest() != record["pdf"]["sha256"]:
            findings.append(where + "pdf sha256 differs from renditions.jsonl")
        missing_page = False
        for page in record["pages"]:
            page_path = root / page["path"]
            if not page_path.is_file():
                findings.append(where + f"{page['path']} is missing")
                missing_page = True
                continue
            if hashlib.sha256(page_path.read_bytes()).hexdigest() != page["sha256"]:
                findings.append(where + f"{page['path']} sha256 differs from renditions.jsonl")
        if missing_page:
            continue
        text = (clean or {}).get(record["filename"]) or default.get(record["filename"], {}).get("doc_text", "")
        if "clean_text" in record and not record["pages"]:
            findings.append(where + "a scanned grade without its page images")
        # Compared as a sequence, not a bag of words: a PDF whose sentences or fields are
        # rearranged says something else, even though every word is still there.
        printed, expected = " ".join(pdf_text(data)).split(), text.split()
        if printed != expected:
            at = next((i for i, (p, e) in enumerate(zip(printed, expected)) if p != e), min(len(printed), len(expected)))
            findings.append(where + f"pdf text does not state exactly the words of doc_text in order (first difference at word {at})")
        reader = PdfReader(io.BytesIO(data))
        if (reader.metadata or {}).get("/Subject") != PROVENANCE_SUBJECT:
            findings.append(where + "pdf lacks the synthetic provenance subject")
        if record["pages"] and len(record["pages"]) != len(reader.pages):
            findings.append(where + "page image count differs from the pdf")
        for number, page in enumerate(reader.pages, start=1):
            fonts = page.get("/Resources", {}).get("/Font", {})
            for ref in fonts.values():
                font = ref.get_object()
                name = str(font.get("/BaseFont", font.get("/Subtype", ""))).lstrip("/").split("+")[-1]
                if name not in VENDORED_FONT_NAMES:
                    findings.append(where + f"page {number} uses a font that is not vendored: {name}")
            if not page.get("/Resources", {}).get("/XObject"):
                findings.append(where + f"page {number} has no image (the synthetic marking band)")
    return findings


def audit_bundles(root: Path, default: dict[str, dict[str, Any]], documents: dict[str, dict[str, Any]],
                  clean: dict[str, str] | None = None) -> list[str]:
    """Claim packages: rows that pass the same checks as documents, text that is exactly their
    documents' text in order, the same matter and split, and a PDF that is their PDFs."""
    from ..export.bundles import SEPARATOR

    findings: list[str] = []
    bundle_default_rows = _read(root / "bundles_default.jsonl")
    bundle_default = {r["filename"]: r for r in bundle_default_rows}
    bundle_truth = _read(root / "bundles_ground_truth.jsonl")
    if len(bundle_default) != len(bundle_default_rows) or len({r["filename"] for r in bundle_truth}) != len(bundle_truth):
        findings.append("bundle rows repeat a filename")
    if set(bundle_default) != {r["filename"] for r in bundle_truth}:
        findings.append("bundles_default.jsonl and bundles_ground_truth.jsonl do not hold the same bundles")
    if set(bundle_default) & set(default):
        findings.append("a bundle reuses a document's filename")
    records = _read(root / "bundles.jsonl")
    _audit_rows(bundle_truth, bundle_default, findings, {r["filename"]: r["fields"] for r in records})

    truth = {r["filename"]: r for r in bundle_truth}
    composed = {r["filename"] for r in records}
    findings += [f"{name}: bundle row without a composition record in bundles.jsonl"
                 for name in sorted(set(truth) - composed)]
    for record in records:
        name = record["filename"]
        where = f"{name}: "
        row, text = truth.get(name), bundle_default.get(name, {}).get("doc_text", "")
        if row is None:
            findings.append(where + "composition record without a bundle row")
            continue
        parts = [documents.get(d["document_id"]) for d in record["documents"]]
        if None in parts:
            findings.append(where + "names a document that is not in the dataset")
            continue
        texts = [default[p["filename"]]["doc_text"] for p in parts]
        if text != SEPARATOR.join(texts):
            findings.append(where + "bundle text is not its documents' text in order")
        for entry, part_text in zip(record["documents"], texts):
            if text[entry["start"]:entry["end"]] != part_text:
                findings.append(where + f"offsets of {entry['filename']} do not frame its text")
        if row["related_document_ids"] != [d["document_id"] for d in record["documents"]]:
            findings.append(where + "related_document_ids are not its documents in order")
        if {p["matter_id"] for p in parts} != {row["matter_id"]} or {p["split"] for p in parts} != {row["split"]}:
            findings.append(where + "documents from another matter or split")
        if row["group_role"] == "claim_file" and len(parts) != sum(
                1 for d in documents.values() if d["matter_id"] == row["matter_id"]):
            findings.append(where + "a claim file leaves out one of its matter's documents")
        for field, label in record["fields"].items():
            if len(label["spans"]) != len(label["as_printed"]):
                findings.append(where + f"{field} has {len(label['spans'])} spans for "
                                f"{len(label['as_printed'])} printed values")
            for (start, end), printed in zip(label["spans"], label["as_printed"]):
                if text[start:end] != printed:
                    findings.append(where + f"{field} span does not hold its printed value")
        if "pdf" in record and not (root / record["pdf"]["path"]).is_file():
            findings.append(where + "bundle pdf is missing")
        elif "pdf" in record:
            data = (root / record["pdf"]["path"]).read_bytes()
            if hashlib.sha256(data).hexdigest() != record["pdf"]["sha256"]:
                findings.append(where + "bundle pdf sha256 differs from bundles.jsonl")
            from ..render.to_pdf import pdf_text

            # A scanned package's PDF states its documents' clean texts; a born-digital one, its own text.
            scanned = clean and all(p["filename"] in clean for p in parts)
            stated = SEPARATOR.join(clean[p["filename"]] for p in parts) if scanned else text
            if " ".join(pdf_text(data)).split() != stated.split():
                findings.append(where + "bundle pdf does not state exactly the words of its text in order")
    return findings


def audit_experiment_sets(root: Path, manifest: dict[str, Any], truth: list[dict[str, Any]],
                          extended: dict[str, dict[str, Any]]) -> list[str]:
    """``splits/<split_id>/``: one row per document and package, every set named in the config,
    sizes as the source manifest states, a matter never in two sets, the sealed set ``test``."""
    findings: list[str] = []
    config = manifest["config"]["splits"]
    directory = root / "splits" / config["split_id"]
    if not (directory / "assignments.jsonl").is_file() or not (directory / "manifest.json").is_file():
        return [f"splits/{config['split_id']}: assignments.jsonl or manifest.json is missing"]
    rows = _read(directory / "assignments.jsonl")
    source = json.loads((directory / "manifest.json").read_text())
    by_id = {r["id"]: r for r in rows}
    if len(by_id) != len(rows):
        findings.append("split assignments repeat a document id")
    expected_ids = {r["document_id"] for r in truth}
    if (root / "bundles_ground_truth.jsonl").exists():
        expected_ids |= {r["document_id"] for r in _read(root / "bundles_ground_truth.jsonl")}
    if set(by_id) != expected_ids:
        findings.append(f"split assignments cover {len(by_id)} ids, the dataset holds {len(expected_ids)}")
    if hashlib.sha256((directory / "assignments.jsonl").read_bytes()).hexdigest() != source["files"]["assignments.jsonl"]:
        findings.append("split assignments.jsonl does not hash to its source manifest")
    counted: dict[str, int] = {}
    matters: dict[str, set[str]] = {}
    for row in rows:
        if row["set"] not in config["sets"]:
            findings.append(f"{row['id']}: set {row['set']!r} is not configured")
        if row["hf_split"] != splits.hf_split(row["set"]):
            findings.append(f"{row['id']}: hf_split {row['hf_split']!r} does not follow set {row['set']!r}")
        counted[row["set"]] = counted.get(row["set"], 0) + 1
        matters.setdefault(row["component"], set()).add(row["set"])
    if {k: v for k, v in counted.items() if v} != {k: v for k, v in source["sizes"].items() if v}:
        findings.append(f"split set sizes {counted} differ from the source manifest {source['sizes']}")
    findings += [f"{m}: split across experiment sets {sorted(s)}" for m, s in sorted(matters.items()) if len(s) > 1]
    # The sets hold the matters the config drew, stream by stream: none lost, none added. A
    # foreign document is a matter of its own inside a claim's envelope, drawn with the claim.
    by_stream = source.get("matters_by_stream") or {"claims": source["matters"]}
    for stream, prefix in (("claims", "ICM-MATTER-"), ("correspondence", "ICM-CORR-"), ("other", "ICM-OTHER-")):
        want = {name: n for name, n in by_stream.get(stream, {}).items() if n}
        have = dict(Counter(next(iter(s)) for m, s in matters.items() if m.startswith(prefix) and len(s) == 1))
        if have != want:
            findings.append(f"split sets hold {have} {stream} matters; the config drew {want}")
    for row in truth:
        assigned = by_id.get(row["document_id"], {}).get("set")
        if assigned != extended.get(row["filename"], {}).get("set"):
            findings.append(f"{row['filename']}: extended.jsonl set disagrees with the split assignments")
        if assigned and row["split"] != splits.hf_split(assigned):
            findings.append(f"{row['filename']}: Hub split {row['split']!r} does not follow set {assigned!r}")
    return findings


def audit_dfe(root: Path, default: dict[str, dict[str, Any]], truth: list[dict[str, Any]],
              extended: dict[str, dict[str, Any]], by_matter: dict[str, list[dict[str, Any]]]) -> list[str]:
    """``dfe.jsonl`` and ``packages.jsonl``: one DFE row per attachment, every key fact verbatim at
    its spans, closed vocabularies, flags that follow the file defect, and one package per claim
    file that places each of its documents exactly once (the same documents as its
    ``claim_file`` bundle)."""
    findings: list[str] = []
    rows = _read(root / "dfe.jsonl") if (root / "dfe.jsonl").exists() else []
    packages = _read(root / "packages.jsonl") if (root / "packages.jsonl").exists() else []
    if not (root / "dfe.jsonl").exists() or not (root / "packages.jsonl").exists():
        return ["dfe.jsonl and packages.jsonl must be written together"]
    by_name = {r["filename"]: r for r in rows}
    if len(by_name) != len(rows):
        findings.append("dfe.jsonl repeats a document")
    attachments = {r["filename"] for r in truth if r["group_role"] in dfe_spec.ATTACHMENT_KINDS}
    if set(by_name) != attachments:
        findings.append(f"dfe.jsonl covers {len(by_name)} documents, the dataset holds {len(attachments)} attachments")
    for name, row in by_name.items():
        where = f"{name}: dfe "
        text = default.get(name, {}).get("doc_text", "")
        if row["attachment_kind"] not in dfe_spec.ATTACHMENT_KINDS:
            findings.append(where + f"unknown attachment_kind {row['attachment_kind']!r}")
        if not set(row["flags"]) <= set(dfe_spec.FLAGS) or row["disposition"] not in dfe_spec.DISPOSITIONS:
            findings.append(where + "flag or disposition outside its vocabulary")
        for fact in row["key_facts"]:
            if fact["importance"] not in dfe_spec.IMPORTANCE or (
                    fact["supports"] is not None and fact["supports"] not in contract.FIELD_TYPES):
                findings.append(where + f"fact {fact['name']}: importance or supports outside its vocabulary")
            if not fact["spans"] or len(fact["spans"]) != len(fact["as_printed"]) or any(
                    text[s:e] != p for (s, e), p in zip(fact["spans"], fact["as_printed"])):
                findings.append(where + f"fact {fact['name']} is not verbatim at its spans")
        file_defect = extended.get(name, {}).get("file_defect", {})
        defect = file_defect.get("file_defect")
        want = {"conflict": "review", "stray": "detach", "duplicate": "drop_duplicate"}.get(defect, "keep")
        if row["disposition"] != want:
            findings.append(where + f"disposition {row['disposition']!r}, the file defect calls for {want!r}")
        flag = (dfe_spec.CONFLICT_FLAGS.get(file_defect.get("field", "")) if defect == "conflict"
                else defect if defect in ("stray", "duplicate") else None)
        if defect == "conflict" and flag is None:
            findings.append(where + f"the conflict on {file_defect.get('field')!r} has no forensic flag")
        if flag is not None and flag not in row["flags"]:
            findings.append(where + f"the {defect} file defect calls for flag {flag!r}")
    bundle_docs: dict[str, set[str]] = {}
    if (root / "bundles.jsonl").exists():
        bundle_docs = {b["document_id"]: {d["document_id"] for d in b["documents"]} for b in _read(root / "bundles.jsonl")}
    claim_files = {m: rows_ for m, rows_ in by_matter.items() if any(r["group_role"] == "claim_form" for r in rows_)}
    if {p["matter_id"] for p in packages} != set(claim_files) or len(packages) != len(claim_files):
        findings.append("packages.jsonl does not hold one package per claim file")
    roles = {r["document_id"]: r["group_role"] for r in truth}
    for package in packages:
        where = f"{package['matter_id']}: package "
        placed = [package["parent"]["document_id"]] if package["parent"] else []
        for key in ("attachments", "correspondence", "carrier_documents", "detached"):
            placed += [m["document_id"] for m in package[key]]
        members = {r["document_id"] for r in by_matter.get(package["matter_id"], [])}
        if len(placed) != len(set(placed)) or set(placed) != members:
            findings.append(where + "does not place each document of the claim file exactly once")
        if not package["parent"] or roles.get(package["parent"]["document_id"]) != "claim_form":
            findings.append(where + "has no claim form as its parent")
        bundle = package.get("claim_file_bundle")
        if bundle is not None and bundle_docs.get(bundle) != members:
            findings.append(where + "and its claim_file bundle do not hold the same documents")
        detached = {m["document_id"] for m in package["detached"]}
        if detached != {r["document_id"] for r in rows if r["matter_id"] == package["matter_id"]
                        and r["disposition"] == "detach"}:
            findings.append(where + "detached documents differ from the DFE rows")
    findings += _audit_foreign(packages, truth, extended)
    return findings


def _audit_foreign(packages: list[dict[str, Any]], truth: list[dict[str, Any]],
                   extended: dict[str, dict[str, Any]]) -> list[str]:
    """Foreign documents (``icm.mail.foreign``): each is of class ``other``, in its claim file's
    set, flagged ``foreign_document`` and detached to the bin, and listed by exactly the package
    of the claim file whose envelope it arrived in."""
    findings: list[str] = []
    listed = {m["document_id"]: (p["matter_id"], m) for p in packages for m in p.get("foreign", [])}
    # Each is listed once: a second listing, in its own package or another, is a finding.
    times = Counter(m["document_id"] for p in packages for m in p.get("foreign", []))
    findings += [f"{doc}: foreign document listed {n} times in packages" for doc, n in sorted(times.items()) if n > 1]
    sets = {r["matter_id"]: extended.get(r["filename"], {}).get("set") for r in truth if r["group_role"] == "claim_form"}
    arrived = {}
    for row in truth:
        expect = extended.get(row["filename"], {}).get("expectations", {})
        if expect.get("calibration_group") != "foreign_document":
            continue
        arrived[row["document_id"]] = expect["arrived_with"]
        where = f"{row['filename']}: foreign document "
        if row["expected"] != "other":
            findings.append(where + "is not of class other")
        if (expect.get("flags"), expect.get("disposition"), expect.get("route_to")) != (
                ["foreign_document"], "detach", "other"):
            findings.append(where + "must be flagged foreign_document and detached to the other bin")
        if extended[row["filename"]].get("set") != sets.get(expect["arrived_with"]):
            findings.append(where + "is not in the set of the claim file it arrived with")
        if row["document_id"] not in listed or listed[row["document_id"]][0] != expect["arrived_with"]:
            findings.append(where + "is not listed by the package of the claim file it arrived with")
    if set(listed) != set(arrived):
        findings.append(f"packages list {len(listed)} foreign documents, the dataset holds {len(arrived)}")
    return findings


def audit_other_bin(root: Path, truth: list[dict[str, Any]]) -> list[str]:
    """``other_bin.jsonl``: one triage row per non-claim document, consistent with its routing.
    ``other`` is the last resort: a document is expected there only when it is of class
    ``other``; anything else found in the bin is reclaimed to its own class, and a document of
    the bin is never reclaimed."""
    from ..classes.registry import TRIAGE_ACTIONS

    if not (root / "other_bin.jsonl").exists():
        return ["other_bin.jsonl is missing although the config asks for other mail"]
    findings: list[str] = []
    rows = _read(root / "other_bin.jsonl")
    by_id = {r["document_id"]: r for r in rows}
    # The bin's own stream, and every document of class other wherever it arrived (a foreign
    # document in a claim's envelope, a panning seed in a thread).
    mail = {r["document_id"]: r for r in truth if r["matter_id"].startswith("ICM-OTHER-") or r["expected"] == "other"}
    if set(by_id) != set(mail) or len(by_id) != len(rows):
        findings.append(f"other_bin.jsonl covers {len(by_id)} documents, the dataset holds {len(mail)} for the bin")
    for doc_id, row in by_id.items():
        where = f"{row['filename']}: other_bin "
        gt = mail.get(doc_id)
        if gt is None:
            continue
        if (row["expected"], row["expected_subclass"]) != (gt["expected"], gt["expected_subclass"]):
            findings.append(where + "routing differs from the ground truth")
        if row["triage_action"] not in TRIAGE_ACTIONS:
            findings.append(where + f"triage_action {row['triage_action']!r} is outside its vocabulary")
        if row["expected_other"] != (gt["expected"] == "other"):
            findings.append(where + "expected_other does not follow the class")
        if gt["expected"] == "other":
            if row["triage_action"] == "reclaim" or row["reclaim_class"] != "none":
                findings.append(where + "an other document is reclaimed")
            stated = gt["gt_fields"].get("triage_action")
            if stated != row["triage_action"]:
                findings.append(where + "triage_action differs from the document's own label")
        elif (row["triage_action"], row["reclaim_class"]) != ("reclaim", gt["expected"]):
            findings.append(where + f"a {gt['expected']} document in the bin must be reclaimed to its class")
        if row["calibration_group"] in ("must_be_other", "foreign_document", "panning_seed") \
                and gt["expected"] != "other":
            findings.append(where + f"{row['calibration_group']} but not of class other")
        if row["calibration_group"] == "must_not_be_other" and gt["expected"] == "other":
            findings.append(where + "must_not_be_other but of class other")
    return findings
