"""Export in the mailroom-dataset row format (mailroom-dataset v9.3).

Two row sets, as on the Hub: ``default`` (what a pipeline is given) and
``ground_truth`` (labels, identity, evaluation contract, grouping). Value
encodings mirror the published rows: scalars as strings, lists and
``gt_presence`` as JSON strings inside ``gt_fields``, the amount as a number.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import GenConfig
from ..generate import GeneratedClaim, generate
from ..schema import contract
from ..schema.labels import DocumentLabel

QUALITY_GRADE = "T0"  # clean text; degraded grades arrive with the noise phase


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalized_text_sha256(text: str) -> str:
    """Same normalisation as the mailroom: NFC, LF line ends, whitespace runs collapsed."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def document_id(filename: str) -> str:
    """The mailroom rule: ``DOC-`` + first 16 hex of sha256(source_corpus + newline + filename)."""
    return "DOC-" + hashlib.sha256(f"{contract.SOURCE_CORPUS}\n{filename}".encode("utf-8")).hexdigest()[:16]


def split_of(filename: str) -> str:
    """The mailroom rule: ``md5(filename) % 10 == 0`` is test."""
    return "test" if int(hashlib.md5(filename.encode("utf-8")).hexdigest(), 16) % 10 == 0 else "train"


def filename_of(cfg: GenConfig, index: int, doc_kind: str) -> str:
    return f"icm-s{cfg.seed}-{index:06d}-{doc_kind.replace('_', '-')}.txt"


def encode_gt_fields(doc: DocumentLabel) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, label in doc.fields.items():
        if name in contract.LIST_FIELDS:
            out[name] = json.dumps(label.value, ensure_ascii=False)
        elif label.value is None:
            out[name] = ""
        elif name == "claimed_amount":
            out[name] = float(label.value)
        else:
            out[name] = str(label.value)
    out["gt_presence"] = json.dumps({n: l.presence for n, l in doc.fields.items()}, sort_keys=True)
    tokens = max(1, len(doc.doc_text) // 4)
    out["token_estimate"] = str(tokens)
    out["context_window_band"] = "<=4k" if tokens <= 4000 else "<=16k"
    return out


def decode_gt_fields(gt_fields: dict[str, Any]) -> dict[str, Any]:
    """Back to native values under the empty-field contract (``None`` / ``[]``)."""
    out: dict[str, Any] = {}
    for name in contract.FIELD_TYPES:
        value = gt_fields.get(name)
        if name in contract.LIST_FIELDS:
            out[name] = json.loads(value) if value else []
        elif value in ("", None):
            out[name] = None
        else:
            out[name] = value
    return out


def rows_for(cfg: GenConfig, gen: GeneratedClaim) -> list[dict[str, dict[str, Any]]]:
    claim, decision = gen.claim, gen.decision
    matter = f"ICM-MATTER-s{cfg.seed}-{claim.index:06d}"
    names = [filename_of(cfg, claim.index, d.doc_kind) for d in gen.documents]
    ids = [document_id(n) for n in names]
    rows = []
    for position, (doc, filename, doc_id) in enumerate(zip(gen.documents, names, ids), start=1):
        metadata = {
            "category": claim.lob,
            "peril": claim.loss.peril,
            "claim_amount": f"{claim.claimed_cents / 100:.2f}",
            "insurance_company": claim.policy.carrier,
            "intake_channel": "document",
            "has_attachments": "true" if doc.fields["supporting_documents"].value else "false",
            "record_id": f"{claim.claim_id}:{doc.doc_kind}",
            "source_dataset": contract.SOURCE_CORPUS,
            "icm_claim_id": claim.claim_id,
            "icm_doc_kind": doc.doc_kind,
            "icm_determination": decision.determination,
            "icm_reasons": ",".join(decision.reasons),
            "icm_defect": gen.defect.kind if gen.defect else "",
            "icm_quality_grade": QUALITY_GRADE,
        }
        default = {"filename": filename, "doc_text": doc.doc_text, "prompt": "", "metadata": metadata}
        ground_truth = {
            "filename": filename,
            "prompt": "",
            "split": split_of(filename),
            "expected": contract.DOC_TYPE,
            "expected_subclass": claim.lob,
            "gt_fields": encode_gt_fields(doc),
            "document_id": doc_id,
            "content_sha256": content_sha256(doc.doc_text),
            "normalized_text_sha256": normalized_text_sha256(doc.doc_text),
            "source_corpus": contract.SOURCE_CORPUS,
            "source_document_id": metadata["record_id"],
            "source_filename": filename,
            "source_revision": __version__,
            "expected_specialist": contract.SPECIALIST,
            "expected_stage": "archived",
            "review_expected": "false",
            "review_reason": "",
            "retry_expected": "false",
            "expected_post_retry_state": "",
            "annotation_source": contract.SOURCE_CORPUS,
            "annotation_method": "synthetic",
            "annotation_model": "",
            "annotation_prompt_version": "",
            "annotation_confidence": "1.0",
            "annotation_reviewer": "",
            "annotation_timestamp": "",
            "matter_id": matter,
            "matter_construction": "synthetic_constructed",
            "group_id": matter,
            "group_role": doc.group_role,
            "thread_position": str(position),
            "thread_size": str(len(gen.documents)),
            "thread_evidence": "",
            "relationships": [],
            "related_document_ids": [i for i in ids if i != doc_id],
        }
        extended = {
            "document_id": doc_id,
            "filename": filename,
            "claim_id": claim.claim_id,
            "doc_kind": doc.doc_kind,
            "quality_grade": QUALITY_GRADE,
            "fields": {n: l.model_dump(mode="json") for n, l in doc.fields.items()},
        }
        rows.append({"default": default, "ground_truth": ground_truth, "extended": extended})
    return rows


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def write_dataset(cfg: GenConfig, out_dir: str | Path) -> dict[str, Any]:
    """Generate and write a dataset. Output bytes depend only on the config."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    lines: dict[str, list[str]] = {k: [] for k in ("default", "ground_truth", "extended", "claims", "defects")}
    coverage: Counter[str] = Counter()
    splits: Counter[str] = Counter()
    for gen in generate(cfg):
        lines["claims"].append(_dump({"claim": gen.claim.model_dump(mode="json"),
                                      "decision": gen.decision.model_dump(mode="json")}))
        if gen.defect:
            lines["defects"].append(_dump(gen.defect.model_dump(mode="json")))
        for row in rows_for(cfg, gen):
            for key in ("default", "ground_truth", "extended"):
                lines[key].append(_dump(row[key]))
            gt = row["ground_truth"]
            splits[gt["split"]] += 1
            coverage["|".join((gen.claim.lob, gen.decision.determination, gt["gt_fields"]["intent"],
                               gen.defect.kind if gen.defect else "clean"))] += 1

    files = {}
    for key, rows in lines.items():
        path = out / f"{key}.jsonl"
        path.write_text("".join(r + "\n" for r in rows), encoding="utf-8")
        files[path.name] = {"rows": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    manifest = {
        "dataset_name": cfg.dataset_name,
        "generator_version": __version__,
        "contract": contract.CONTRACT_PINS,
        "config": cfg.model_dump(mode="json"),
        "files": files,
        "splits": dict(sorted(splits.items())),
        "coverage": {"axes": ["claim_type", "coverage_determination", "intent", "defect"],
                     "cells": dict(sorted(coverage.items()))},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest
