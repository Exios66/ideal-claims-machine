"""Audit a written dataset against the mailroom contract.

Reads only the files on disk, so it checks what a consumer will actually load.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..export import mailroom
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

    by_matter: dict[str, list[dict[str, Any]]] = {}
    labelled: dict[str, dict[str, Any]] = {}
    for row in truth:
        name = row["filename"]
        where = f"{name}: "
        text = default.get(name, {}).get("doc_text", "")
        if not text:
            findings.append(where + "no document text")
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
        if row["expected_subclass"] in contract.CMS_SOURCE_TABLES:
            findings.append(where + f"subclass {row['expected_subclass']!r} is a CMS source table, "
                            "which dojo scores with the cms_desynpuf variant")
        elif row["expected_subclass"] not in (*contract.KNOWN_SUBCLASSES, *contract.NEW_SUBCLASSES):
            findings.append(where + f"unknown subclass {row['expected_subclass']!r}")
        # insurance_claim/core@v4: a document that speaks for the claim states all seven core fields.
        if row["group_role"] in contract.CLAIM_LEVEL_ROLES:
            missing = [f for f in contract.CORE_FIELDS if presence.get(f) != "populated"]
            if missing:
                findings.append(where + f"claim-level document lacks core v4 fields: {missing}")

        try:
            ClaimExtraction.model_validate(native)
        except ValidationError as err:
            findings.append(where + f"labels break the extraction schema: {err.errors()[0]['msg']}")

        # Label completeness: every scored field carries a decided label and every routing
        # column is filled, so no generated document ever enters an annotation queue.
        undecided = [f for f in contract.FIELD_TYPES if presence.get(f) not in contract.DECIDED_PRESENCE_CODES]
        if undecided:
            findings.append(where + f"fields without a decided label: {undecided}")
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
        labelled[name] = native
        by_matter.setdefault(row["matter_id"], []).append(row)

    ids = {r["document_id"] for r in truth}
    for matter, rows in by_matter.items():
        for row in rows:
            siblings = {r["document_id"] for r in rows} - {row["document_id"]}
            if set(row["related_document_ids"]) != siblings or not siblings <= ids:
                findings.append(f"{row['filename']}: related_document_ids do not match matter {matter}")

    wants_pdf = "pdf" in manifest.get("config", {}).get("renditions", [])
    if (root / "renditions.jsonl").exists():
        findings += audit_renditions(root, default)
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

    # A letter's determination label is the claim's re-derived determination, not just a valid word.
    for row in truth:
        label = labelled.get(row["filename"], {}).get("coverage_determination")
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


def mailroom_money(amount: float) -> str:
    return f"${amount:,.2f}"


def audit_renditions(root: Path, default: dict[str, dict[str, Any]]) -> list[str]:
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
        text = default.get(record["filename"], {}).get("doc_text", "")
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
