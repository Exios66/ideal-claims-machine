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

from .. import __version__, splits
from ..audit.coverage import Coverage
from ..classes import spec_for
from ..config import GenConfig
from ..generate import GeneratedClaim, generate
from ..mail import foreign as foreign_mail
from ..noise.text import REVIEW_CAUSE
from ..scenarios import file_defects
from ..schema import contract
from ..schema.labels import DocumentLabel
from ..world import reference as ref
from . import dfe

#: The class every claim-file document is routed as.
CLAIM = spec_for(contract.DOC_TYPE)


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalized_text_sha256(text: str) -> str:
    """Same normalisation as the mailroom: NFC, LF line ends, whitespace runs collapsed."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def document_id(filename: str) -> str:
    """The mailroom rule: ``DOC-`` + first 16 hex of sha256(source_corpus + newline + filename)."""
    return "DOC-" + hashlib.sha256(f"{contract.SOURCE_CORPUS}\n{filename}".encode()).hexdigest()[:16]


def split_of(filename: str) -> str:
    """The mailroom rule: ``md5(filename) % 10 == 0`` is test."""
    return "test" if int(hashlib.md5(filename.encode("utf-8")).hexdigest(), 16) % 10 == 0 else "train"


def matter_of(cfg: GenConfig, index: int) -> str:
    return f"ICM-MATTER-s{cfg.seed}-{index:06d}"


def matter_split(matter_id: str) -> str:
    """The split a whole claim file takes: the mailroom rule, applied to the matter id."""
    return split_of(matter_id)


def split_for(cfg: GenConfig, index: int) -> str:
    """The Hub split of claim file ``index``: its experiment set's (``icm.splits``) when sets are
    configured, else the mailroom rule applied to the matter id."""
    set_name = splits.set_of(cfg, index)
    return splits.hf_split(set_name) if set_name is not None else matter_split(matter_of(cfg, index))


#: Most suffixes tried to land a filename in its matter's split; a test name needs ~10 on average.
MAX_SPLIT_SALT = 400


def filename_of(cfg: GenConfig, index: int, doc_kind: str) -> str:
    """A stable, unique filename whose mailroom split (``md5(filename) % 10``) is its matter's.

    Every document of a claim, and every bundle of them, must sit in one split: a bundle holds
    its documents' text verbatim, so a claim split across train and test would leak. The
    mailroom rule stays the rule; the first name (``...-<kind>.txt``, then ``...-<kind>-<k>.txt``)
    that the rule puts in the matter's split is chosen. Deterministic, so names are stable.
    """
    stem = f"icm-s{cfg.seed}-{index:06d}-{doc_kind.replace('_', '-')}"
    want = split_for(cfg, index)
    for salt in range(MAX_SPLIT_SALT):
        name = f"{stem}.txt" if salt == 0 else f"{stem}-{salt}.txt"
        if split_of(name) == want:
            return name
    raise AssertionError(f"no filename for {stem} lands in split {want}")  # pragma: no cover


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


def degrade_claim(cfg: GenConfig, gen: GeneratedClaim) -> tuple[GeneratedClaim, list[dict[str, Any]]]:
    """The claim's documents at ``cfg.text_grade`` and one noise record per document. The
    noise draws from its own stream, so every grade holds the same claims and documents."""
    from dataclasses import replace

    from ..noise.text import apply_grade
    from ..rng import substream

    docs, records = [], []
    for position, doc in enumerate(gen.documents):
        rng = substream(cfg.seed, "text-noise", cfg.text_grade, gen.claim.index, position)
        noisy, record = apply_grade(doc, cfg.text_grade, rng, cfg.as_of_date.isoformat())
        docs.append(noisy)
        records.append(record)
    return replace(gen, documents=docs), records


def grade_of(cfg: GenConfig) -> str:
    """The quality grade a dataset's text carries: its image grade when scanned, else its text grade."""
    return cfg.image_grade if cfg.image_grade != "Q1" else cfg.text_grade


def scan_claim(gen: GeneratedClaim, records: list[dict[str, Any]]) -> tuple[GeneratedClaim, list[dict[str, Any]]]:
    """The claim's documents as OCR read their scanned pages (``icm.noise.image``)."""
    from dataclasses import replace

    from ..noise.image import align
    from ..noise.text import relabel

    docs, notes = [], []
    for doc, record in zip(gen.documents, records):
        scanned, note = relabel(doc, align(doc.doc_text, record.pop("_ocr"), record["image_noise"]))
        docs.append(scanned)
        notes.append(note)
    return replace(gen, documents=docs), notes


def rows_for(cfg: GenConfig, gen: GeneratedClaim,
             noise: list[dict[str, Any]] | None = None) -> list[dict[str, dict[str, Any]]]:
    claim, decision = gen.claim, gen.decision
    noise = noise or [None] * len(gen.documents)
    matter = matter_of(cfg, claim.index)
    flags = gen.file or [{} for _ in gen.documents]
    names = [filename_of(cfg, claim.index, f.get("name_kind", d.doc_kind)) for d, f in zip(gen.documents, flags)]
    ids = [document_id(n) for n in names]
    rows = []
    content = gen.content or [{}] * len(gen.documents)
    for position, (doc, filename, doc_id, record, written) in enumerate(
            zip(gen.documents, names, ids, noise, content), start=1):
        # Review if what the claimant wrote, or what the text or scan lost, leaves it short.
        reasons = [r["review_reason"] for r in (written, record) if r and r.get("review_expected")]
        flag = flags[position - 1]
        if file_defects.routes_to_review(flag):  # it contradicts the rest of the file
            reasons.insert(0, file_defects.REVIEW_CAUSE)
        review = bool(reasons)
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
            "icm_quality_grade": grade_of(cfg),
        }
        # The outcome, its reasons and the defect are answers: they go in the sidecar, never in
        # the metadata a pipeline is given.
        default = {"filename": filename, "doc_text": doc.doc_text, "prompt": "", "metadata": metadata}
        ground_truth = {
            "filename": filename,
            "prompt": "",
            "split": split_of(filename),
            "expected": CLAIM.key,
            "expected_subclass": contract.subclass_for(claim.lob),
            "gt_fields": encode_gt_fields(doc),
            "document_id": doc_id,
            "content_sha256": content_sha256(doc.doc_text),
            "normalized_text_sha256": normalized_text_sha256(doc.doc_text),
            "source_corpus": contract.SOURCE_CORPUS,
            "source_document_id": metadata["record_id"],
            "source_filename": filename,
            "source_revision": __version__,
            "expected_specialist": CLAIM.specialist,
            "expected_stage": "review" if review else "archived",
            "review_expected": "true" if review else "false",
            "review_reason": reasons[0] if review else "",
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
            "quality_grade": grade_of(cfg),
            "determination": decision.determination,
            "reasons": list(decision.reasons),
            "defect": gen.defect.kind if gen.defect else "",
            "fields": {n: l.model_dump(mode="json") for n, l in doc.fields.items()},
        }
        set_name = splits.set_of(cfg, claim.index)
        if set_name is not None:
            extended["set"] = set_name
        layout = gen.layouts[position - 1] if gen.layouts else None
        if layout is not None and layout.entities:
            extended["attachment_entities"] = layout.entities
        if flag:
            extended["file_defect"] = {k: v for k, v in flag.items() if k != "name_kind"}
        if written and written.get("fields"):
            extended["content_noise"] = written
        if record is not None and cfg.image_grade != "Q1":
            extended["scan_noise"] = record
        elif record is not None and cfg.text_grade != "T0":
            extended["text_noise"] = record
        rows.append({"default": default, "ground_truth": ground_truth, "extended": extended})
    return rows


def bundle_rows_for(cfg: GenConfig, gen: GeneratedClaim, rows: list[dict[str, dict[str, Any]]],
                    records: list[dict[str, Any]] | None, out: Path) -> list[dict[str, Any]]:
    """The claim's packages (``icm.export.bundles``) as mailroom rows plus a composition record.

    ``records`` are the documents' rendition records when PDFs were rendered: the bundle PDF is
    then written to ``claim_files/`` and its pages are the documents' page images.
    """
    from . import bundles

    claim, decision = gen.claim, gen.decision
    matter = matter_of(cfg, claim.index)
    out_rows = []
    if ref.LINES[claim.lob].cms_table:  # a Medicare matter is one record: it ships in no package
        return out_rows
    for kind in cfg.bundles:
        picked = bundles.members(kind, gen.documents)
        docs = [gen.documents[i] for i in picked]
        text, ranges = bundles.bundle_text(docs)
        flags = gen.file or [{} for _ in gen.documents]
        conflicted = any(file_defects.routes_to_review(flags[i]) for i in picked)
        line_title = claim.lob.replace("_", " ")
        subject = (f"{'Claim submission' if kind == 'claim_submission' else 'Claim file'} for {line_title} claim "
                   f"{claim.claim_number}: {len(docs)} documents, " + ", ".join(d.doc_kind.replace('_', ' ') for d in docs) + ".")
        # A stray document is in the package's text, but it is no evidence for this claim.
        voters = [bundles.silent(d) if flags[i].get("file_defect") == "stray" else d for i, d in zip(picked, docs)]
        fields = bundles.merge_labels(kind, voters, ranges, subject, text)
        lost_core = [n for n in contract.CORE_FIELDS if fields[n].presence == "pending_annotation"]
        label = DocumentLabel(claim_id=claim.claim_id, doc_kind=kind, group_role=kind, doc_text=text, fields=fields)
        filename = filename_of(cfg, claim.index, kind)
        doc_id = document_id(filename)
        members = [rows[i]["ground_truth"] for i in picked]
        metadata = {
            "category": claim.lob,
            "peril": claim.loss.peril,
            "claim_amount": f"{claim.claimed_cents / 100:.2f}",
            "insurance_company": claim.policy.carrier,
            "intake_channel": "document_bundle",
            "has_attachments": "true" if len(docs) > 1 else "false",
            "record_id": f"{claim.claim_id}:{kind}",
            "source_dataset": contract.SOURCE_CORPUS,
            "icm_claim_id": claim.claim_id,
            "icm_doc_kind": kind,
            "icm_quality_grade": grade_of(cfg),
            "icm_bundle_documents": str(len(docs)),
        }
        default = {"filename": filename, "doc_text": text, "prompt": "", "metadata": metadata}
        ground_truth = {
            **{k: v for k, v in members[0].items() if k not in ("gt_fields",)},
            "filename": filename,
            "source_filename": filename,
            "source_document_id": metadata["record_id"],
            "gt_fields": encode_gt_fields(label),
            "document_id": doc_id,
            "content_sha256": content_sha256(text),
            "normalized_text_sha256": normalized_text_sha256(text),
            "split": split_of(filename),
            "matter_id": matter,
            "group_id": matter,
            "group_role": kind,
            "thread_position": "0",
            "thread_size": str(len(docs)),
            # A package is complete if any of its documents still states each core field.
            # A package whose documents contradict each other goes to review too.
            "expected_stage": "review" if lost_core or conflicted else "archived",
            "review_expected": "true" if lost_core or conflicted else "false",
            "review_reason": file_defects.REVIEW_CAUSE if conflicted else REVIEW_CAUSE if lost_core else "",
            "related_document_ids": [m["document_id"] for m in members],
        }
        composition: dict[str, Any] = {
            **({"set": splits.set_of(cfg, claim.index)} if cfg.splits else {}),
            "document_id": doc_id, "filename": filename, "claim_id": claim.claim_id, "matter_id": matter,
            "kind": kind, "separator": bundles.SEPARATOR,
            "determination": decision.determination, "reasons": list(decision.reasons),
            "defect": gen.defect.kind if gen.defect else "",
            "documents": [{"document_id": m["document_id"], "filename": m["filename"], "doc_kind": d.doc_kind,
                           "group_role": d.group_role, "start": s, "end": e}
                          for m, d, (s, e) in zip(members, docs, ranges)],
            "fields": {n: f.model_dump(mode="json") for n, f in fields.items()},
        }
        if records is not None:
            parts = [records[i] for i in picked]
            pdf, counts = bundles.merge_pdfs([(out / r["pdf"]["path"]).read_bytes() for r in parts])
            from ..render.to_pdf import normalize_pdf

            pdf = normalize_pdf(pdf, title=f"{kind.replace('_', ' ').title()} {claim.claim_number}",
                                document_id=doc_id, fixed_date=cfg.as_of_date.isoformat(), config_hash=config_hash(cfg))
            path = Path("claim_files") / f"{filename.removesuffix('.txt')}.pdf"
            (out / path).parent.mkdir(parents=True, exist_ok=True)
            (out / path).write_bytes(pdf)
            composition["pdf"] = {"path": path.as_posix(), "sha256": _sha(pdf)}
            first = 1
            for entry, count, r in zip(composition["documents"], counts, parts):
                entry["pages"] = [first, first + count - 1]
                first += count
            composition["pages"] = [page for r in parts for page in r["pages"]]
        out_rows.append({"default": default, "ground_truth": ground_truth, "composition": composition})
    return out_rows


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def config_record(cfg: GenConfig) -> dict[str, Any]:
    """The config as the manifest and the config hash record it. An optional block left unset
    (``splits``, ``other_mail``, ``correspondence_mail``) is omitted, so adding one never changes the
    record of a config without it."""
    record = cfg.model_dump(mode="json")
    for key in ("splits", "other_mail", "correspondence_mail"):
        if record.get(key) is None:
            record.pop(key, None)
    # Rates added after datasets were published: left out at 0, so those datasets keep their record.
    if not record.get("foreign_document_rate"):
        record.pop("foreign_document_rate", None)
    if "correspondence_mail" in record and not record["correspondence_mail"]["panning_seed_rate"]:
        del record["correspondence_mail"]["panning_seed_rate"]
    return record


def config_hash(cfg: GenConfig) -> str:
    return hashlib.sha256(_dump(config_record(cfg)).encode("utf-8")).hexdigest()[:16]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_renditions(cfg: GenConfig, gen: GeneratedClaim, rows: list[dict[str, dict[str, Any]]],
                     renderer: Any, out: Path) -> list[dict[str, Any]]:
    """PDF and page images of each document; returns one ``renditions.jsonl`` record per document."""
    from ..render.skins import pick_skin

    records = []
    for position, (doc, label, row) in enumerate(zip(gen.layouts, gen.documents, rows)):
        skin = pick_skin(cfg.seed, doc.issuer or gen.claim.policy.carrier, gen.claim.index, doc.doc_kind,
                         heldout=splits.set_of(cfg, gen.claim.index) == splits.HELDOUT)
        fill = None
        if cfg.fill_noise_rate:
            from ..export.bundles import SUBMISSION_ROLES
            from ..noise import fill as fill_noise
            from ..rng import substream

            draw = substream(cfg.seed, "fill-noise", gen.claim.index, position)
            if label.group_role in SUBMISSION_ROLES and draw.random() < cfg.fill_noise_rate:
                fill = fill_noise.plan(label.group_role, gen.claim.date_filed, draw,
                                       heldout=splits.set_of(cfg, gen.claim.index) == splits.HELDOUT)
        records.append(render_document(cfg, out, renderer, doc, label, row["ground_truth"], skin, fill,
                                       (gen.claim.index, position)))
    return records


def render_document(cfg: GenConfig, out: Path, renderer: Any, doc: Any, label: DocumentLabel,
                    gt: dict[str, Any], skin: Any, fill: dict[str, Any] | None,
                    image_key: tuple[Any, ...]) -> dict[str, Any]:
    """One document's PDF and page images (scanned and read by OCR at a scanned grade), and its
    ``renditions.jsonl`` record. ``image_key`` names the document's scan-noise stream."""
    from ..render.to_pdf import PNG_DPI, draw_legibly, normalize_pdf, pdf_pages_png

    grade = cfg.image_grade
    stem = gt["filename"].removesuffix(".txt")
    pdf, skin = draw_legibly(
        lambda s: normalize_pdf(renderer.render(doc, s, fill), title=doc.title or doc.doc_kind,
                                document_id=gt["document_id"], fixed_date=cfg.as_of_date.isoformat(),
                                config_hash=config_hash(cfg)),
        skin, label.doc_text)
    pdf_path = Path("pdf") / f"{stem}.pdf"
    (out / pdf_path).parent.mkdir(parents=True, exist_ok=True)
    (out / pdf_path).write_bytes(pdf)
    record: dict[str, Any] = {
        "document_id": gt["document_id"], "filename": gt["filename"], "matter_id": gt["matter_id"],
        "doc_kind": doc.doc_kind, "group_role": gt["group_role"], "title": doc.title or doc.doc_kind,
        "skin": {k: getattr(skin, k) for k in skin.__dataclass_fields__},
        "pdf": {"path": pdf_path.as_posix(), "sha256": _sha(pdf)}, "pages": [],
    }
    if fill is not None:
        record["fill_noise"] = fill
    if "png" in cfg.renditions and grade == "Q1":
        for number, png in enumerate(pdf_pages_png(pdf, dpi=PNG_DPI), start=1):
            path = Path("pages") / stem / grade / f"page-{number:03d}.png"
            (out / path).parent.mkdir(parents=True, exist_ok=True)
            (out / path).write_bytes(png)
            record["pages"].append({"path": path.as_posix(), "grade": grade, "sha256": _sha(png)})
    elif "png" in cfg.renditions:
        # A scanned grade: degraded pages are shipped, and OCR of each (its band blanked) is the text.
        from ..noise import image
        from ..rng import substream

        params = image.params_for(grade, substream(cfg.seed, "image-noise", grade, *image_key))
        read = []
        for number, png in enumerate(pdf_pages_png(pdf, dpi=image.SCAN_DPI), start=1):
            scan = image.degrade_page(png, params, number)
            path = Path("pages") / stem / grade / f"page-{number:03d}.png"
            (out / path).parent.mkdir(parents=True, exist_ok=True)
            (out / path).write_bytes(scan)
            record["pages"].append({"path": path.as_posix(), "grade": grade, "sha256": _sha(scan)})
            read.append(image.ocr(image.degrade_page(png, params, number, blank_band=True)))
        record["image_noise"] = params
        # The PDF states the clean text; doc_text is what OCR read from the scan.
        record["clean_text"] = label.doc_text
        record["_ocr"] = "\n\n".join(read)
    return record


def write_dataset(cfg: GenConfig, out_dir: str | Path) -> dict[str, Any]:
    """Generate and write a dataset. Output bytes depend only on the config (and, for PDFs and
    page images, the pinned Chromium and pdfium builds)."""
    from contextlib import nullcontext

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    keys = ["default", "ground_truth", "extended", "claims", "defects", "dfe", "packages"]
    if cfg.file_defect_rate:
        keys.append("file_defects")
    if cfg.bundles:
        keys += ["bundles_default", "bundles_ground_truth", "bundles"]
    if "pdf" in cfg.renditions:
        from ..render.to_pdf import PdfRenderer

        keys.append("renditions")
    lines: dict[str, list[str]] = {k: [] for k in keys}
    coverage: Counter[str] = Counter()
    axes = Coverage()
    if cfg.splits:
        lines["split_assignments"] = []
    if cfg.other_mail is not None and cfg.other_mail.n_matters:
        lines["other_bin"] = []
    hub_splits: Counter[str] = Counter()
    with (PdfRenderer() if "pdf" in cfg.renditions else nullcontext()) as renderer:
        _generate_into(cfg, out, renderer, lines, coverage, axes, hub_splits)
    manifest = _finish(cfg, out, lines, coverage, axes, hub_splits)
    if manifest["coverage"]["missing"]:
        raise SystemExit(f"coverage: required values no document reached: {manifest['coverage']['missing']} "
                         "(raise n_claims or the weights of the lines and defects that produce them)")
    return manifest


def _generate_into(cfg: GenConfig, out: Path, renderer: Any, lines: dict[str, list[str]],
                   coverage: Counter[str], axes: Coverage, hub_splits: Counter[str]) -> None:
    for gen in generate(cfg):
        lines["claims"].append(_dump({"claim": gen.claim.model_dump(mode="json"),
                                      "decision": gen.decision.model_dump(mode="json")}))
        if gen.defect:
            lines["defects"].append(_dump(gen.defect.model_dump(mode="json")))
        if gen.file_defect is not None:
            lines["file_defects"].append(_dump({"claim_id": gen.claim.claim_id,
                                                "matter_id": matter_of(cfg, gen.claim.index), **gen.file_defect}))
        axes.add_claim(gen.claim.lob, gen.decision.determination, gen.defect.kind if gen.defect else "clean")
        gen, noise = degrade_claim(cfg, gen)
        rows = rows_for(cfg, gen, noise)
        records = write_renditions(cfg, gen, rows, renderer, out) if renderer is not None else None
        if cfg.image_grade != "Q1":
            gen, noise = scan_claim(gen, records)
            rows = rows_for(cfg, gen, noise)
        if records is not None:
            lines["renditions"].extend(_dump(r) for r in records)
        bundles = bundle_rows_for(cfg, gen, rows, records, out)
        claim_file = [b["ground_truth"]["document_id"] for b in bundles if b["ground_truth"]["group_role"] == "claim_file"]
        # A Medicare matter is one record with no claim form to be a package's parent: no DFE or package rows.
        package_at = package = None
        if not ref.LINES[gen.claim.lob].cms_table:
            attachments, package = dfe.expectations(
                gen.claim, gen.documents, gen.layouts or [None] * len(gen.documents),
                gen.file or [{} for _ in gen.documents], rows, claim_file[0] if claim_file else None)
            lines["dfe"].extend(_dump(r) for r in attachments)
            package_at = len(lines["packages"])
            lines["packages"].append(_dump(package))
        for bundle in bundles:
            lines["bundles_default"].append(_dump(bundle["default"]))
            lines["bundles_ground_truth"].append(_dump(bundle["ground_truth"]))
            lines["bundles"].append(_dump(bundle["composition"]))
            if cfg.splits:
                gt = bundle["ground_truth"]
                lines["split_assignments"].append(_dump(splits.assignment_row(
                    document_id=gt["document_id"], doc_class=gt["expected"], subclass=gt["expected_subclass"],
                    set_name=bundle["composition"]["set"], matter_id=gt["matter_id"],
                    doc_text=bundle["default"]["doc_text"])))
        for row in rows:
            for key in ("default", "ground_truth", "extended"):
                lines[key].append(_dump(row[key]))
            gt = row["ground_truth"]
            hub_splits[gt["split"]] += 1
            if cfg.splits:
                lines["split_assignments"].append(_dump(splits.assignment_row(
                    document_id=gt["document_id"], doc_class=gt["expected"], subclass=gt["expected_subclass"],
                    set_name=row["extended"]["set"], matter_id=gt["matter_id"], doc_text=row["default"]["doc_text"])))
            axes.add_document(gt["gt_fields"]["claim_type"], gt["expected_subclass"], gt["gt_fields"]["intent"],
                              gt["group_role"], row["extended"]["doc_kind"])
            coverage["|".join((gen.claim.lob, gen.decision.determination, gt["gt_fields"]["intent"],
                               gen.defect.kind if gen.defect else "clean"))] += 1
        # Unrelated mail in the envelope: written after the claim file's own rows, listed by its package.
        foreign = None if package is None else foreign_mail.foreign_for(
            cfg, gen.claim.index, package["matter_id"], [d.group_role for d in gen.documents], gen.claim.lob)
        if foreign is not None:
            package["foreign"] = [foreign_mail.package_entry(r)
                                  for r in _mail_into(cfg, out, renderer, lines, hub_splits, [foreign])]
            lines["packages"][package_at] = _dump(package)
    if cfg.other_mail is not None and cfg.other_mail.n_matters:
        from ..mail.other import generate_other

        _mail_into(cfg, out, renderer, lines, hub_splits, generate_other(cfg))
    if cfg.correspondence_mail is not None and cfg.correspondence_mail.n_matters:
        from ..mail.correspondence import generate_correspondence

        _mail_into(cfg, out, renderer, lines, hub_splits, generate_correspondence(cfg))


def _mail_into(cfg: GenConfig, out: Path, renderer: Any, lines: dict[str, list[str]], hub_splits: Counter[str],
               matters: Any) -> None:
    """Non-claim mail (``icm.mail``): its rows, renditions, set assignments and, for the bin's
    stream and every document of class ``other`` wherever it arrived, its triage row. Returns the
    rows written."""
    from . import mail

    written = []
    for matter in matters:
        matter, noise = mail.degrade_mail(cfg, matter)
        rows = mail.mail_rows(cfg, matter, noise)
        records = mail.write_mail_renditions(cfg, matter, rows, renderer, out) if renderer is not None else None
        if cfg.image_grade != "Q1":
            matter, noise = mail.scan_mail(matter, records)
            rows = mail.mail_rows(cfg, matter, noise)
        if records is not None:
            lines["renditions"].extend(_dump(r) for r in records)
        for row in rows:
            for key in ("default", "ground_truth", "extended"):
                lines[key].append(_dump(row[key]))
            gt = row["ground_truth"]
            hub_splits[gt["split"]] += 1
            if matter.stream == "other" or gt["expected"] == "other":
                lines.setdefault("other_bin", []).append(_dump(mail.triage_row(row)))
            if cfg.splits:
                lines["split_assignments"].append(_dump(splits.assignment_row(
                    document_id=gt["document_id"], doc_class=gt["expected"], subclass=gt["expected_subclass"],
                    set_name=row["extended"]["set"], matter_id=gt["matter_id"], doc_text=row["default"]["doc_text"])))
        written += rows
    return written


def _finish(cfg: GenConfig, out: Path, lines: dict[str, list[str]], coverage: Counter[str],
            axes: Coverage, hub_splits: Counter[str]) -> dict[str, Any]:
    files = {}
    assignments = lines.pop("split_assignments", None)
    for key, rows in lines.items():
        path = out / f"{key}.jsonl"
        path.write_text("".join(r + "\n" for r in rows), encoding="utf-8")
        files[path.name] = {"rows": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    manifest = {
        "label_completeness": _label_completeness(lines["ground_truth"]),
        "dataset_name": cfg.dataset_name,
        "generator_version": __version__,
        "contract": contract.CONTRACT_PINS,
        **({"ocr_engine": _ocr_engine()} if cfg.image_grade != "Q1" else {}),
        "config": config_record(cfg),
        "files": files,
        "splits": dict(sorted(hub_splits.items())),
        "coverage": {"axes": ["line", "coverage_determination", "intent", "defect"],
                     "cells": dict(sorted(coverage.items())),
                     **axes.report(),
                     "required": cfg.require_coverage,
                     "missing": axes.missing(cfg.require_coverage)},
    }
    if assignments is not None:
        manifest["experiment_sets"] = _write_split(cfg, out, assignments, files)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def _write_split(cfg: GenConfig, out: Path, rows: list[str], files: dict[str, Any]) -> dict[str, Any]:
    """``splits/<split_id>/``: the assignments and a source manifest in the shape mailroom-dojo's
    ``mailroom-labels import-splits`` reads (``mailroom_labels.splits.build_splits``)."""
    assert cfg.splits is not None
    directory = out / "splits" / cfg.splits.split_id
    directory.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: json.loads(r)["id"])
    data = "".join(r + "\n" for r in rows).encode("utf-8")
    (directory / "assignments.jsonl").write_bytes(data)
    counted = Counter(json.loads(r)["set"] for r in rows)
    sizes = {name: counted.get(name, 0) for name in cfg.splits.sets}
    # The dataset these sets were drawn on, named by its content: until the set is published to
    # the Hub there is no Hub revision, so the revision is sha1 over the two row files' sha256s.
    revision = hashlib.sha1((files["default.jsonl"]["sha256"] + files["ground_truth.jsonl"]["sha256"])
                            .encode("ascii")).hexdigest()
    source = {
        "split_id": cfg.splits.split_id,
        # dojo's importer copies ``schema`` into its manifest's ``row_schema``.
        "schema": splits.ROW_SCHEMA,
        "seed": cfg.seed,
        "sizes": sizes,
        "matters": splits.sizes(cfg.n_claims, cfg.splits.sets),
        **({"matters_by_stream": {stream: splits.sizes(n, cfg.splits.sets)
                                  for stream, n in splits.stream_sizes(cfg).items()}}
           if len(splits.stream_sizes(cfg)) > 1 else {}),
        "retired": {},
        "dataset": {"name": cfg.dataset_name, "revision": revision,
                    "revision_note": "sha1 of the default and ground_truth row files' sha256s"},
        "files": {"assignments.jsonl": hashlib.sha256(data).hexdigest()},
    }
    (directory / "manifest.json").write_text(json.dumps(source, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for name in ("assignments.jsonl", "manifest.json"):
        path = directory / name
        files[path.relative_to(out).as_posix()] = {"rows": len(rows) if name.endswith(".jsonl") else 1,
                                                   "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    return {"split_id": cfg.splits.split_id, "path": directory.relative_to(out).as_posix(), "documents": sizes,
            "matters": source["matters"]}


def _ocr_engine() -> dict[str, Any]:
    from ..noise.image import TESSERACT_ARGS, tesseract_version

    return {"engine": tesseract_version(), "args": list(TESSERACT_ARGS)}


def _label_completeness(truth_lines: list[str]) -> dict[str, Any]:
    """How much of the set is labelled: by construction, every field of every document."""
    from ..classes import spec_for

    rows = [json.loads(line) for line in truth_lines]
    codes: Counter[str] = Counter()
    for row in rows:
        # Every field of the row's own class: a non-claim row is labelled against its class spec.
        presence = json.loads(row["gt_fields"]["gt_presence"])
        codes.update(presence.get(f, "missing") for f in spec_for(row["expected"]).field_types)
    decided = sum(n for code, n in codes.items() if code in contract.DECIDED_PRESENCE_CODES)
    total = sum(codes.values())
    return {
        "documents": len(rows),
        "field_labels": total,
        "decided": decided,
        "needs_annotation": total - decided,
        "presence_codes": dict(sorted(codes.items())),
        "annotation_method": "synthetic",
        "note": ("Labels are assigned by the generator when each value is printed; none needs annotation. "
                 "A pending_annotation field is one text noise made unreadable: it is left unscored on purpose."),
    }
