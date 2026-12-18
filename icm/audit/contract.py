"""Audit a written dataset against the mailroom contract.

Reads only the files on disk, so it checks what a consumer will actually load.
"""

from __future__ import annotations

import hashlib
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
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != info["sha256"]:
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
        if row["expected_subclass"] not in (*contract.KNOWN_SUBCLASSES, *contract.NEW_SUBCLASSES):
            findings.append(where + f"unknown subclass {row['expected_subclass']!r}")

        try:
            ClaimExtraction.model_validate(native)
        except ValidationError as err:
            findings.append(where + f"labels break the extraction schema: {err.errors()[0]['msg']}")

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
