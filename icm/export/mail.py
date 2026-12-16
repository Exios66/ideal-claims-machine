"""Non-claim mail (``icm.mail``) in the mailroom row format, beside the claims.

A mail document's row has the same columns as a claim document's: ``expected`` is its class
(``other`` here), ``expected_specialist`` that class's specialist, and ``gt_fields`` the
fields of the class's spec (``icm.classes``) with presence codes. Its matter, split, set,
text noise, renditions and scan are handled as a claim file's are, from streams of its own,
so adding mail never changes a claim.

``extended`` adds the expectations the row format has no column for: the calibration group
(``must_be_other``, ...), the triage the ``other`` bin must give it, and the layout variant.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

from .. import __version__, splits
from ..classes import spec_for
from ..classes.registry import CORRESPONDENCE
from ..classes.roles import CORRESPONDENCE_ROLE
from ..config import GenConfig
from ..mail import MailMatter
from ..rng import substream
from ..schema import contract
from ..schema.labels import DocumentLabel
from .mailroom import (
    MAX_SPLIT_SALT,
    content_sha256,
    document_id,
    grade_of,
    matter_split,
    normalized_text_sha256,
    split_of,
)


def _role(doc_class: str, role: str) -> str:
    """The role a row carries: the Hub's role for correspondence, else the label's own."""
    return CORRESPONDENCE_ROLE if doc_class == CORRESPONDENCE.key else role


def mail_split(cfg: GenConfig, matter: MailMatter) -> str:
    set_name = splits.set_of_stream(cfg, matter.stream, matter.index)
    return splits.hf_split(set_name) if set_name is not None else matter_split(matter.matter_id)


def mail_filename(cfg: GenConfig, matter: MailMatter, kind: str) -> str:
    """As ``filename_of``: the first salted name the mailroom rule puts in the matter's split."""
    stem = f"icm-s{cfg.seed}-{matter.stream}-{matter.index:06d}-{kind.replace('_', '-')}"
    want = mail_split(cfg, matter)
    for salt in range(MAX_SPLIT_SALT):
        name = f"{stem}.txt" if salt == 0 else f"{stem}-{salt}.txt"
        if split_of(name) == want:
            return name
    raise AssertionError(f"no filename for {stem} lands in split {want}")  # pragma: no cover


def encode_fields(doc: DocumentLabel, field_types: dict[str, str]) -> dict[str, Any]:
    """``gt_fields`` of any class, as ``encode_gt_fields`` writes the claim schema's: lists as
    JSON, an empty value as ``""``, money as a number, everything else as text."""
    out: dict[str, Any] = {}
    for name, kind in field_types.items():
        label = doc.fields[name]
        if kind.startswith("entity_list"):
            out[name] = json.dumps(label.value if label.value is not None else [], ensure_ascii=False)
        elif label.value is None:
            out[name] = ""
        elif kind == "money":
            out[name] = float(label.value)
        else:
            out[name] = str(label.value)
    out["gt_presence"] = json.dumps({n: doc.fields[n].presence for n in field_types}, sort_keys=True)
    tokens = max(1, len(doc.doc_text) // 4)
    out["token_estimate"] = str(tokens)
    out["context_window_band"] = "<=4k" if tokens <= 4000 else "<=16k"
    return out


def decode_fields(gt_fields: dict[str, Any], field_types: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, kind in field_types.items():
        value = gt_fields.get(name)
        if kind.startswith("entity_list"):
            out[name] = json.loads(value) if value else []
        elif value in ("", None):
            out[name] = None
        else:
            out[name] = value
    return out


def degrade_mail(cfg: GenConfig, matter: MailMatter) -> tuple[MailMatter, list[dict[str, Any]]]:
    """The matter's documents at ``cfg.text_grade``, from the stream's own noise draws."""
    from ..noise.text import apply_grade

    docs, records = [], []
    for position, doc in enumerate(matter.documents):
        rng = substream(cfg.seed, "text-noise", cfg.text_grade, matter.stream, matter.index, position)
        noisy, record = apply_grade(doc.label, cfg.text_grade, rng, cfg.as_of_date.isoformat(),
                                    spec_for(doc.doc_class).core_fields)
        docs.append(replace(doc, label=noisy))
        records.append(record)
    return replace(matter, documents=docs), records


def scan_mail(matter: MailMatter, records: list[dict[str, Any]]) -> tuple[MailMatter, list[dict[str, Any]]]:
    from ..noise.image import align
    from ..noise.text import relabel

    docs, notes = [], []
    for doc, record in zip(matter.documents, records):
        scanned, note = relabel(doc.label, align(doc.label.doc_text, record.pop("_ocr"), record["image_noise"]),
                                spec_for(doc.doc_class).core_fields)
        docs.append(replace(doc, label=scanned))
        notes.append(note)
    return replace(matter, documents=docs), notes


def mail_rows(cfg: GenConfig, matter: MailMatter, noise: list[dict[str, Any]] | None = None) -> list[dict[str, dict[str, Any]]]:
    noise = noise or [None] * len(matter.documents)
    names = [mail_filename(cfg, matter, d.label.doc_kind) for d in matter.documents]
    ids = [document_id(n) for n in names]
    set_name = splits.set_of_stream(cfg, matter.stream, matter.index)
    rows = []
    for position, (doc, filename, doc_id, record) in enumerate(zip(matter.documents, names, ids, noise), start=1):
        spec = spec_for(doc.doc_class)
        label = doc.label
        reasons = [record["review_reason"]] if record and record.get("review_expected") else []
        review = bool(reasons)
        default = {"filename": filename, "doc_text": label.doc_text, "prompt": "", "metadata": {
            "category": doc.doc_class, "intake_channel": "document", "relationships": [],
            "related_document_ids": [i for i in ids if i != doc_id]}}
        ground_truth = {
            "filename": filename, "prompt": "", "split": split_of(filename),
            "expected": spec.key, "expected_subclass": doc.subclass,
            "gt_fields": encode_fields(label, dict(spec.field_types)),
            "document_id": doc_id, "content_sha256": content_sha256(label.doc_text),
            "normalized_text_sha256": normalized_text_sha256(label.doc_text),
            "source_corpus": contract.SOURCE_CORPUS, "source_document_id": f"{matter.matter_id}:{position}",
            "source_filename": filename, "source_revision": __version__,
            "expected_specialist": spec.specialist,
            "expected_stage": "review" if review else "archived",
            "review_expected": "true" if review else "false", "review_reason": reasons[0] if review else "",
            "retry_expected": "false", "expected_post_retry_state": "",
            "annotation_source": contract.SOURCE_CORPUS, "annotation_method": "synthetic", "annotation_model": "",
            "annotation_prompt_version": "", "annotation_confidence": "1.0", "annotation_reviewer": "",
            "annotation_timestamp": "", "matter_id": matter.matter_id, "matter_construction": "synthetic_constructed",
            "group_id": matter.matter_id, "group_role": _role(spec.key, label.group_role), "thread_position": str(position),
            "thread_size": str(len(matter.documents)), "thread_evidence": "", "relationships": [],
            "related_document_ids": [i for i in ids if i != doc_id],
        }
        extended = {
            "document_id": doc_id, "filename": filename, "claim_id": "", "doc_kind": label.doc_kind,
            "doc_class": spec.key, "quality_grade": grade_of(cfg), "stream": matter.stream,
            "expectations": dict(doc.expect),
            "fields": {n: l.model_dump(mode="json") for n, l in label.fields.items()},
        }
        if doc.evidence:
            extended["label_evidence"] = doc.evidence
        if set_name is not None:
            extended["set"] = set_name
        if record is not None and cfg.image_grade != "Q1":
            extended["scan_noise"] = record
        elif record is not None and cfg.text_grade != "T0":
            extended["text_noise"] = record
        rows.append({"default": default, "ground_truth": ground_truth, "extended": extended})
    return rows


def write_mail_renditions(cfg: GenConfig, matter: MailMatter, rows: list[dict[str, dict[str, Any]]],
                          renderer: Any, out: Any) -> list[dict[str, Any]]:
    from ..render.skins import pick_skin
    from .mailroom import render_document

    heldout = splits.set_of_stream(cfg, matter.stream, matter.index) == splits.HELDOUT
    records = []
    for position, (doc, row) in enumerate(zip(matter.documents, rows)):
        layout = doc.layout
        skin = pick_skin(cfg.seed, layout.issuer or matter.matter_id, f"{matter.stream}-{matter.index}",
                         layout.doc_kind, heldout=heldout)
        records.append(render_document(cfg, out, renderer, layout, doc.label, row["ground_truth"], skin, doc.fill,
                                       (matter.stream, matter.index, position)))
    return records


def triage_row(row: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """One ``other_bin.jsonl`` row: what routing and triage of the ``other`` bin must do with
    the document. ``other`` is the last resort: ``expected_other`` is true only for documents
    that fail every named class. Anything else found in the bin is reclaimed to its class."""
    gt, ext = row["ground_truth"], row["extended"]
    expect = ext["expectations"]
    return {
        "document_id": gt["document_id"], "filename": gt["filename"], "matter_id": gt["matter_id"],
        "expected": gt["expected"], "expected_subclass": gt["expected_subclass"],
        "expected_other": gt["expected"] == "other",
        "calibration_group": expect["calibration_group"], "other_risk": expect.get("other_risk", "none"),
        "triage_action": expect["triage_action"], "reclaim_class": expect["reclaim_class"],
        **({"set": ext["set"]} if "set" in ext else {}),
    }
