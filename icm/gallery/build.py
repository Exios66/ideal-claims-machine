"""``icm gallery``: a static, browsable view of a rendered dataset.

Writes ``index.html``, ``data.js`` (one record per document: routing, labels, pages) and page
images as JPEG (full size and thumbnail). With ``include_pdfs`` it also copies each PDF and
writes ``contact_sheet.pdf``; leave it off when the gallery is published somewhere that cannot
serve PDFs.
"""

from __future__ import annotations

import io
import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

ASSETS = Path(__file__).parent / "assets"
FULL_WIDTH, THUMB_WIDTH = 1100, 340


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _jpeg(png: bytes, width: int) -> bytes:
    from PIL import Image

    image = Image.open(io.BytesIO(png)).convert("RGB")
    height = round(image.height * width / image.width)
    image = image.resize((width, height), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=84, optimize=True, progressive=False)
    return out.getvalue()


def collect(dataset: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """One record per document, of any class: its routing, set, labels (the fields of its class's
    spec), how it was written (typed or by hand) and what the DFE must say of it."""
    from ..classes import spec_for

    manifest = json.loads((dataset / "manifest.json").read_text())
    if not (dataset / "renditions.jsonl").exists():
        raise SystemExit(f"{dataset}: no renditions.jsonl; generate with renditions [text, pdf, png]")
    default = {r["filename"]: r for r in _read(dataset / "default.jsonl")}
    extended = {r["filename"]: r for r in _read(dataset / "extended.jsonl")}
    renditions = {r["filename"]: r for r in _read(dataset / "renditions.jsonl")}
    if not all(r.get("pages") for r in renditions.values()):
        # The gallery shows page images; a set rendered [text, pdf] has none to show.
        raise SystemExit(f"{dataset}: no page images; generate with renditions [text, pdf, png]")
    dfe = {r["filename"]: r for r in _read(dataset / "dfe.jsonl")} if (dataset / "dfe.jsonl").exists() else {}
    docs = []
    for gt in _read(dataset / "ground_truth.jsonl"):
        name = gt["filename"]
        ext, meta, rend = extended[name], default[name]["metadata"], renditions[name]
        expect = ext.get("expectations", {})
        presence = json.loads(gt["gt_fields"]["gt_presence"])
        fields = []
        for field, kind in spec_for(gt["expected"]).field_types.items():
            label = ext["fields"][field]
            fields.append({"name": field, "type": kind, "value": label["value"], "presence": presence[field]})
        triage = dfe.get(name, {})
        stream = ext.get("stream", "claims")
        docs.append({
            "id": gt["document_id"], "filename": name, "stem": name.removesuffix(".txt"),
            "matter": gt["matter_id"], "position": int(gt["thread_position"]), "size": int(gt["thread_size"]),
            "doc_kind": ext["doc_kind"], "group_role": gt["group_role"], "title": rend.get("title", ""),
            "class": gt["expected"], "subclass": gt["expected_subclass"], "split": gt["split"],
            "set": ext.get("set", ""), "stream": stream,
            "specialist": gt["expected_specialist"], "stage": gt["expected_stage"],
            "review": gt["review_expected"], "line": meta.get("category", "") if stream == "claims" else "",
            "peril": meta.get("peril", ""), "carrier": meta.get("insurance_company", ""),
            "determination": ext.get("determination", ""), "reasons": ext.get("reasons", []),
            "defect": ext.get("defect", ""), "intent": (ext["fields"].get("intent") or {}).get("value") or "",
            "handwritten": "handwritten" if expect.get("handwritten") or "fill_noise" in rend else "typed",
            "hand": expect.get("hand", ""), "paper": expect.get("paper", ""), "variant": expect.get("variant", ""),
            "calibration_group": expect.get("calibration_group", ""),
            "flags": triage.get("flags", []), "disposition": triage.get("disposition", ""),
            "attachment_kind": triage.get("attachment_kind", ""),
            "fields": fields, "pages": [p["path"] for p in rend["pages"]], "pdf": rend["pdf"]["path"],
        })
    docs.sort(key=lambda d: (d["matter"], d["position"]))
    return docs, manifest


def nested_packages(dataset: Path) -> dict[str, dict[str, Any]]:
    """The DFE's archive package per claim file (``packages.jsonl``): the claim form as the
    parent, its attachments as nested relations, then the carrier's documents, the detached and any
    foreign mail that arrived in the envelope."""
    if not (dataset / "packages.jsonl").exists():
        return {}
    keep = ("document_id", "filename", "position", "attachment_kind", "group_role", "flags", "disposition",
            "other_kind", "after_position", "route_to")
    out = {}
    for package in _read(dataset / "packages.jsonl"):
        out[package["matter_id"]] = {
            "claim_number": package.get("claim_number", ""),
            "parent": {k: v for k, v in (package["parent"] or {}).items() if k in keep},
            **{key: [{k: v for k, v in m.items() if k in keep} for m in package[key]]
               for key in ("attachments", "correspondence", "carrier_documents", "detached")},
            # Unrelated mail that arrived in the envelope, out of the package and to the bin.
            "foreign": [{k: v for k, v in m.items() if k in keep} for m in package.get("foreign", [])],
        }
    return out


def build_gallery(dataset: str | Path, out_dir: str | Path, include_pdfs: bool = False) -> dict[str, Any]:
    dataset, out = Path(dataset), Path(out_dir)
    docs, manifest = collect(dataset)
    (out / "img").mkdir(parents=True, exist_ok=True)
    thumbs: list[bytes] = []
    for doc in docs:
        images = []
        for number, rel in enumerate(doc["pages"], start=1):
            png = (dataset / rel).read_bytes()
            full, thumb = f"img/{doc['stem']}-p{number}.jpg", f"img/{doc['stem']}-p{number}-t.jpg"
            (out / full).write_bytes(_jpeg(png, FULL_WIDTH))
            (out / thumb).write_bytes(small := _jpeg(png, THUMB_WIDTH))
            images.append({"full": full, "thumb": thumb})
            if number == 1:
                thumbs.append(small)
        doc["images"] = images
        if include_pdfs:
            (out / "pdf").mkdir(exist_ok=True)
            shutil.copyfile(dataset / doc["pdf"], out / "pdf" / Path(doc["pdf"]).name)
            doc["pdf"] = f"pdf/{Path(doc['pdf']).name}"
        else:
            doc["pdf"] = ""
        del doc["pages"]

    # Claim packages: every document of a claim file in one input (icm.export.bundles).
    packages: dict[str, list[dict[str, Any]]] = {}
    if (dataset / "bundles.jsonl").exists():
        for record in _read(dataset / "bundles.jsonl"):
            pdf = ""
            if include_pdfs and "pdf" in record:
                (out / "claim_files").mkdir(exist_ok=True)
                pdf = f"claim_files/{Path(record['pdf']['path']).name}"
                shutil.copyfile(dataset / record["pdf"]["path"], out / pdf)
            packages.setdefault(record["matter_id"], []).append(
                {"kind": record["kind"], "size": len(record["documents"]), "pdf": pdf,
                 "documents": [d["doc_kind"] for d in record["documents"]]})

    # Claim files only: a terse claim note in the other bin is an insurance claim but no claim file.
    claims = [d for d in docs if d["stream"] == "claims"]
    summary = {
        "dataset": manifest["dataset_name"], "generator": manifest["generator_version"],
        "seed": manifest["config"]["seed"], "documents": len(docs),
        "matters": len({d["matter"] for d in docs}),
        "claim_files": len({d["matter"] for d in claims}),
        "labels": manifest.get("label_completeness", {}),
        "by_class": dict(Counter(d["class"] for d in docs)),
        "by_line": dict(Counter(d["line"] for d in claims if d["position"] == 1)),
        "by_determination": dict(Counter(d["determination"] for d in claims if d["position"] == 1)),
    }
    summary["packages"] = sum(len(v) for v in packages.values())
    payload = json.dumps({"summary": summary, "docs": docs, "packages": packages,
                          "archive": nested_packages(dataset)}, ensure_ascii=False, sort_keys=True)
    # Neutralise "</" so no value can close the script element it is embedded in.
    (out / "data.js").write_text("window.ICM_DATA=" + payload.replace("</", "<\\/") + ";\n", encoding="utf-8")
    shutil.copyfile(ASSETS / "index.html", out / "index.html")
    if include_pdfs:
        contact_sheet(thumbs, out / "contact_sheet.pdf")
    return summary


def contact_sheet(thumbs: list[bytes], path: Path, columns: int = 4, rows: int = 3) -> None:
    """First pages, twelve to a sheet, for a quick realism review (design section 11)."""
    from PIL import Image

    images = [Image.open(io.BytesIO(t)).convert("RGB") for t in thumbs]
    if not images:
        return
    w, h = images[0].size
    pad = 24
    sheets = []
    for start in range(0, len(images), columns * rows):
        sheet = Image.new("RGB", (columns * (w + pad) + pad, rows * (h + pad) + pad), "white")
        for i, image in enumerate(images[start:start + columns * rows]):
            sheet.paste(image, (pad + (i % columns) * (w + pad), pad + (i // columns) * (h + pad)))
        sheets.append(sheet)
    sheets[0].save(path, format="PDF", save_all=True, append_images=sheets[1:], resolution=96)
