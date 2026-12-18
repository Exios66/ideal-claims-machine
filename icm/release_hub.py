"""A release on the Hugging Face Hub: ``icm release hub-stage`` and ``icm release hub-push``.

The Hub copy of a release holds the same bytes as its GitHub release, checked against the
committed ``release.json`` before anything is written:

- ``stage`` turns a whole release (data and renders, as ``build`` wrote it or as its two archives
  unpack) into the folder a Hub dataset repository holds:

  ::

      README.md                        the dataset card, with the Hub's YAML metadata
      release.json, config.yaml        the release record and its config
      manifest.txt, parquet/           one row per document: the layout mailroom-dojo's Hub importer reads
      splits/<split_id>/               the experiment sets, when the release has them
      packages/                        one row per claim package, the same layout
      archives/                        <name>-data.tar.gz, <name>-renders.tar.gz, SHA256SUMS: every file

  It refuses a set that does not match its ``release.json`` (renders included: the Hub rows
  are exported from the manifest, which is renderer-dependent), a release without a licence,
  and a record that differs from the one the set carries. Staging is deterministic: the
  archives are ``pack``'s, byte for byte the GitHub release's.

- ``push`` uploads a staged folder to a dataset repository (private unless asked otherwise),
  makes the repository's files exactly the folder's, tags the commit with the release's name,
  then downloads the tag back and compares every file. It needs the ``publish`` extra and a
  Hugging Face token (``hf auth login`` or ``HF_TOKEN``); the token is never read or stored here.

``scripts/publish-hub.sh`` runs both from the owner's machine, from the GitHub release's assets.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import yaml

from .release import ReleaseError, card, check_name, compare, hash_tree, pack

#: The licence of this repository's code (``LICENSE``), which no data licence covers.
CODE_LICENCE = "Apache-2.0"
#: The Hub's identifier for each licence a release may carry (``release.LICENCES``).
HF_LICENCES = {"CC-BY-4.0": "cc-by-4.0", "CC-BY-SA-4.0": "cc-by-sa-4.0", "CC0-1.0": "cc0-1.0"}
#: A dataset repository: ``owner/name``.
REPO_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*")
#: The Hub's size buckets, by number of rows (documents).
SIZES = ((1_000, "n<1K"), (10_000, "1K<n<10K"), (100_000, "10K<n<100K"), (1_000_000, "100K<n<1M"),
         (10_000_000, "1M<n<10M"))
#: Hub configs: name, folder, shard. ``default`` is the one the Hub's viewer opens.
CONFIGS = (("default", "parquet", "default"), ("ground_truth", "parquet", "ground_truth"),
           ("packages", "packages/parquet", "default"), ("packages_ground_truth", "packages/parquet", "ground_truth"))
SPLIT_ORDER = ("train", "test")


def check_repo_id(repo_id: str) -> str:
    if not isinstance(repo_id, str) or not REPO_ID.fullmatch(repo_id):
        raise ReleaseError(f"{repo_id!r} is not a Hub dataset repository: give owner/name")
    return repo_id


def size_category(rows: int) -> str:
    for limit, label in SIZES:
        if rows < limit:
            return label
    return "n>10M"


def configs(stage: str | Path) -> list[dict[str, Any]]:
    """The Hub configs for the parquet shards under ``stage``: each config's splits, in order."""
    stage = Path(stage)
    out = []
    for name, folder, shard in CONFIGS:
        base = stage / folder / shard
        if not base.is_dir():
            continue
        found = {p.name for p in base.iterdir() if p.is_dir() and any(p.glob("*.parquet"))}
        splits = [s for s in SPLIT_ORDER if s in found] + sorted(found - set(SPLIT_ORDER))
        if splits:
            out.append({"config_name": name,
                        "data_files": [{"split": s, "path": f"{folder}/{shard}/{s}/*.parquet"} for s in splits]})
    return out


def hub_card(release: dict[str, Any], hub_configs: list[dict[str, Any]], *, repo_id: str,
             source_url: str | None = None, has_splits: bool = False) -> str:
    """The release's card (``release.card``) as the Hub reads it: YAML metadata first, then a
    section on what this repository holds and how to load it."""
    name, licence = release["name"], release.get("licence")
    if licence not in HF_LICENCES:
        raise ReleaseError(f"{name} carries no licence the Hub knows ({licence!r}): a release is published "
                           f"under one of {sorted(HF_LICENCES)}")
    front = {
        "license": HF_LICENCES[licence],
        "pretty_name": name,
        "language": ["en"],
        "tags": ["synthetic", "insurance", "document-understanding", "information-extraction", "mailroom"],
        "annotations_creators": ["machine-generated"],
        "language_creators": ["machine-generated"],
        "multilinguality": ["monolingual"],
        "source_datasets": ["original"],
        "size_categories": [size_category(release["counts"]["documents"])],
        "task_categories": ["text-classification", "token-classification"],
        "configs": hub_configs,
    }
    names = {c["config_name"] for c in hub_configs}
    rows = [
        "| Path | Contents |",
        "|---|---|",
        ("| `parquet/`, `manifest.txt` | one row per document, in the layout mailroom-dojo's Hub importer reads: "
         "configs `default` (what a pipeline is given) and `ground_truth` (its labels) |"),
    ]
    if "packages" in names:
        rows.append("| `packages/` | one row per claim package (all of a claim's documents as one input), the same "
                    "layout: configs `packages` and `packages_ground_truth` |")
    if has_splits:
        rows.append("| `splits/` | which experiment set (dev, calibration, held-out) each document is in, in dojo's "
                    "split format |")
    rows += [
        (f"| `archives/` | `{name}-data.tar.gz`, `{name}-renders.tar.gz` and `SHA256SUMS`: every file of the "
         "release, PDFs and page images included, byte for byte the GitHub release's |"),
        "| `release.json`, `config.yaml` | the release record (every file's sha256) and the config that generated it |",
    ]
    source = f" ([source]({source_url}))" if source_url else ""
    section = [
        "## This repository",
        "",
        (f"The Hub copy of `{name}`, at the tag `{name}`. Before upload, every file was checked against the "
         "release's `release.json`, and after upload every file was downloaded back and checked again."),
        "",
        *rows,
        "",
        ("Held-out matters are the `test` split, every other set `train`. A claim's documents and packages "
         "always share a split."),
        "",
        "```python",
        "from datasets import load_dataset",
        "",
        f'documents = load_dataset("{repo_id}", "default", revision="{name}")',
        f'labels = load_dataset("{repo_id}", "ground_truth", revision="{name}")',
        "```",
        "",
        ("For the full set with its PDFs, unpack both archives into one directory (`sha256sum -c SHA256SUMS` "
         "first)."),
        "",
        "### The generator's code",
        "",
        (f"ideal-claims-machine{source} is licensed under the Apache License 2.0 (`{CODE_LICENCE}`); the data "
         "licence above does not cover it, and the code licence does not cover the data."),
        "",
    ]
    meta = yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=1000)
    return f"---\n{meta}---\n\n{card(release)}\n" + "\n".join(section)


def stage(release_dir: str | Path, out: str | Path, *, repo_id: str, record: str | Path | None = None,
          source_url: str | None = None) -> dict[str, Any]:
    """Write the Hub folder for the whole release in ``release_dir`` into ``out`` (empty or
    absent). ``record``: the committed ``release.json`` the set must carry, byte for byte."""
    from .export.hub import export_hub

    root, out = Path(release_dir), Path(out)
    check_repo_id(repo_id)
    record_bytes = (root / "release.json").read_bytes()
    if record is not None and Path(record).read_bytes() != record_bytes:
        raise ReleaseError(f"{root}/release.json is not the committed record {record}")
    release = json.loads(record_bytes)
    name = check_name(release.get("name"))
    if release.get("licence") not in HF_LICENCES:
        raise ReleaseError(f"{name} carries no licence ({release.get('licence')!r}): build it with --licence")
    report = compare(release, hash_tree(root), renders=True)
    if report["missing"] or report["extra"] or report["mismatched"]:
        raise ReleaseError(f"{root} is not the whole of {name} (data and renders, matching release.json): "
                           f"{report['missing'][:3]} missing, {report['extra'][:3]} extra, "
                           f"{report['mismatched'][:3]} mismatched")
    if out.exists() and any(out.iterdir()):
        raise ReleaseError(f"{out} is not empty: a Hub folder is staged into a fresh directory")
    out.mkdir(parents=True, exist_ok=True)
    export_hub(root, out)
    if (root / "bundles_ground_truth.jsonl").exists():
        export_hub(root, out / "packages", bundles=True)
    archives = pack(root, out / "archives")
    (out / "release.json").write_bytes(record_bytes)
    (out / "config.yaml").write_text(release["config"]["text"], encoding="utf-8")
    hub_configs = configs(out)
    card_text = hub_card(release, hub_configs, repo_id=repo_id, source_url=source_url,
                         has_splits=(out / "splits").is_dir())
    (out / "README.md").write_text(card_text, encoding="utf-8")
    files = all_files(out)
    return {"name": name, "repo_id": repo_id, "stage": str(out), "configs": [c["config_name"] for c in hub_configs],
            "archives": archives, "files": len(files), "bytes": sum(f["bytes"] for f in files.values())}


def all_files(root: str | Path) -> dict[str, dict[str, Any]]:
    """Every file under ``root``, by path, but what the Hub or its client keeps for itself:
    ``.gitattributes`` and ``.cache/`` (a download's bookkeeping)."""
    root = Path(root)
    files = {}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        if rel == ".gitattributes" or rel.startswith(".cache/"):
            continue
        data = path.read_bytes()
        files[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    return files


def _hf_api() -> Any:
    try:
        from huggingface_hub import HfApi
    except ImportError as e:
        raise ReleaseError("publishing to the Hub needs huggingface_hub: pip install -e '.[publish]'") from e
    return HfApi()


def push(stage_dir: str | Path, repo_id: str, *, public: bool = False, api: Any = None) -> dict[str, Any]:
    """Upload a staged folder to the dataset repository ``repo_id`` and tag it with the release's
    name; then download the tag back and compare every file. The repository is created private
    unless ``public``; an existing repository keeps its visibility. Refuses a release whose tag
    the repository already has. Returns a report whose ``ok`` says whether the copy matched."""
    stage_dir = Path(stage_dir)
    check_repo_id(repo_id)
    name = check_name(json.loads((stage_dir / "release.json").read_text(encoding="utf-8")).get("name"))
    if not (stage_dir / "README.md").is_file():
        raise ReleaseError(f"{stage_dir} is not a staged Hub folder: run icm release hub-stage")
    local = all_files(stage_dir)
    api = api or _hf_api()
    try:
        user = api.whoami()
    except Exception as e:  # any failure here means there is no usable token
        raise ReleaseError(f"not signed in to the Hub ({type(e).__name__}): run `hf auth login` or set HF_TOKEN") from e
    api.create_repo(repo_id, repo_type="dataset", visibility="public" if public else "private", exist_ok=True)
    tags = {t.name for t in api.list_repo_refs(repo_id, repo_type="dataset").tags}
    if name in tags:
        raise ReleaseError(f"{repo_id} already has the tag {name}: a release is published once")
    commit = api.upload_folder(repo_id=repo_id, repo_type="dataset", folder_path=str(stage_dir),
                               commit_message=f"Release {name}", delete_patterns="*")
    revision = getattr(commit, "oid", None)
    api.create_tag(repo_id, repo_type="dataset", tag=name, revision=revision, tag_message=f"Release {name}")
    tmp = tempfile.mkdtemp(prefix="icm-hub-")
    try:
        api.snapshot_download(repo_id, repo_type="dataset", revision=name, local_dir=tmp)
        remote = all_files(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    report = {
        "name": name, "repo_id": repo_id, "user": user.get("name") if isinstance(user, dict) else None,
        "commit": revision, "tag": name, "checked": len(local),
        "missing": sorted(set(local) - set(remote)),
        "extra": sorted(set(remote) - set(local)),
        "mismatched": sorted(p for p in set(local) & set(remote) if local[p]["sha256"] != remote[p]["sha256"]),
    }
    report["ok"] = not (report["missing"] or report["extra"] or report["mismatched"])
    return report
