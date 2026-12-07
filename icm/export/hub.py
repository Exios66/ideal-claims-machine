"""``icm export-hub``: a generated dataset in the layout mailroom-dojo's Hub importer reads.

Dojo imports the mailroom dataset from its Hub layout
(``packages/labels/src/mailroom_labels/importers/hub.py``): a ``manifest.txt`` whose ``sha256 :``
block lists every parquet shard, the ``ground_truth`` shards it maps to labels, and the
``default`` shards whose ``doc_text`` it hashes against each row's ``content_sha256``. This
module writes exactly that, from a dataset ``icm generate`` wrote and ``icm audit`` passed:

    manifest.txt
    parquet/default/{train,test}/{split}-00000-of-00001.parquet
    parquet/ground_truth/{train,test}/{split}-00000-of-00001.parquet
    splits/<split_id>/{assignments.jsonl,manifest.json}    (when the dataset has experiment sets)

``gt_fields`` is stored as a JSON string (the importer decodes it), because its values are not
one parquet type across rows: ``claimed_amount`` is a number when stated and empty when not.
Rows are in dataset order and the shards carry no timestamps, so the same dataset always
exports to the same bytes under the same pyarrow.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

SPLITS = ("train", "test")
CONFIGS = ("default", "ground_truth")


def shard_path(config: str, split: str) -> str:
    """Same rule as dojo's ``hub.shard_path``."""
    return f"parquet/{config}/{split}/{split}-00000-of-00001.parquet"


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _schema(rows: list[dict[str, Any]], config: str):
    """One explicit schema per config, so an empty split still gets typed columns."""
    import pyarrow as pa

    def kind(values: list[Any]):
        present = [v for v in values if v is not None]
        if any(isinstance(v, dict) for v in present):
            # The union of every row's keys: claim and mail rows carry different metadata, and a
            # key only some rows have is null in the others, never dropped from the ones that do.
            keys = list(dict.fromkeys(k for v in present if isinstance(v, dict) for k in v))
            return pa.struct([(k, kind([v.get(k) for v in present if isinstance(v, dict)])) for k in keys])
        if any(isinstance(v, list) for v in present):
            return pa.list_(pa.string())
        return pa.string()

    names = list(dict.fromkeys(name for row in rows for name in row))
    fields = [(name, pa.string() if name == "gt_fields" else kind([row.get(name) for row in rows])) for name in names]
    return pa.schema(fields, metadata={"icm_config": config})


def _row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    if "gt_fields" in out:
        out["gt_fields"] = json.dumps(out["gt_fields"], ensure_ascii=False, sort_keys=True)
    return out


def export_hub(dataset: str | Path, out_dir: str | Path, *, bundles: bool = False) -> dict[str, Any]:
    """Write the Hub layout of ``dataset`` to ``out_dir``; return a summary. Refuses a dataset
    that does not pass ``icm audit``: dojo would import its rows as labels.

    With ``bundles``, the rows are the claim packages (``bundles_default.jsonl`` and
    ``bundles_ground_truth.jsonl``) instead of the single documents: the same layout, so dojo's
    importer reads a packaged set as its own dataset revision, never mixed with the documents
    it repeats."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from ..audit.contract import audit

    dataset, out = Path(dataset), Path(out_dir)
    findings = audit(dataset)
    if findings:
        raise SystemExit(f"{dataset}: {len(findings)} audit finding(s); first: {findings[0]}")
    manifest = json.loads((dataset / "manifest.json").read_text())
    prefix = "bundles_" if bundles else ""
    if bundles and not (dataset / "bundles_ground_truth.jsonl").exists():
        raise SystemExit(f"{dataset}: no claim packages (the config's bundles is empty)")
    truth = [_row(r) for r in _read(dataset / f"{prefix}ground_truth.jsonl")]
    split_of = {r["filename"]: r["split"] for r in truth}
    rows = {"default": [_row(r) for r in _read(dataset / f"{prefix}default.jsonl")], "ground_truth": truth}

    hashes: dict[str, str] = {}
    counts: dict[str, int] = {}
    for config in CONFIGS:
        schema = _schema(rows[config], config)
        for split in SPLITS:
            part = [r for r in rows[config] if split_of[r["filename"]] == split]
            rel = shard_path(config, split)
            path = out / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.Table.from_pylist(part, schema=schema), path, compression="zstd")
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
            counts[rel] = len(part)

    width = max(len(k) for k in ("name", "generator", "config", "rows", "sha256", "built_from"))
    lines = [
        f"{'name'.ljust(width)} : {manifest['dataset_name']}{' (claim packages)' if bundles else ''}",
        f"{'generator'.ljust(width)} : ideal-claims-machine {manifest['generator_version']}",
        f"{'config'.ljust(width)} : seed {manifest['config']['seed']}, as of {manifest['config']['as_of_date']}",
        f"{'rows'.ljust(width)} : {len(truth)}",
        f"{'sha256'.ljust(width)} :",
        *(f"  {rel}  {digest}" for rel, digest in sorted(hashes.items())),
        f"{'built_from'.ljust(width)} : manifest.json sha256 "
        + hashlib.sha256((dataset / "manifest.json").read_bytes()).hexdigest(),
    ]
    (out / "manifest.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    summary: dict[str, Any] = {"out": str(out), "rows": len(truth), "shards": counts}
    if manifest.get("experiment_sets"):
        summary["split"] = _export_split(dataset, out, manifest["experiment_sets"], {r["document_id"] for r in truth})
    return summary


def _export_split(dataset: Path, out: Path, sets: dict[str, Any], ids: set[str]) -> dict[str, Any]:
    """The dataset's experiment sets, cut to the rows this export holds, in the source shape
    ``mailroom-labels import-splits`` reads. dojo checks a split against the index of the Hub
    revision it is imported with, and a Hub export holds the documents or the packages, not
    both: so the export carries its own split, every row of it in the export and every row of
    the export in it. ``dataset.revision`` names the export (sha1 of its ``manifest.txt``)."""
    directory = dataset / sets["path"]
    source = json.loads((directory / "manifest.json").read_text())
    kept = [line for line in (directory / "assignments.jsonl").read_text().splitlines()
            if json.loads(line)["id"] in ids]
    data = "".join(line + "\n" for line in kept).encode("utf-8")
    counted: dict[str, int] = {name: 0 for name in source["sizes"]}
    for line in kept:
        counted[json.loads(line)["set"]] += 1
    split = {
        **source,
        "sizes": counted,
        "dataset": {"name": source["dataset"]["name"],
                    "revision": hashlib.sha1((out / "manifest.txt").read_bytes()).hexdigest(),
                    "revision_note": "sha1 of the Hub export's manifest.txt"},
        "files": {"assignments.jsonl": hashlib.sha256(data).hexdigest()},
    }
    target = out / "splits" / sets["split_id"]
    target.mkdir(parents=True, exist_ok=True)
    (target / "assignments.jsonl").write_bytes(data)
    (target / "manifest.json").write_text(json.dumps(split, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"path": target.relative_to(out).as_posix(), "rows": len(kept), "sizes": counted}
