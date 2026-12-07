"""Dataset releases: a generated set captured so that anyone can regenerate it and prove they got
the same bytes (design section 10a).

``build`` generates a dataset from a config, refuses it unless ``icm audit`` finds nothing, and
writes beside it

* ``release.json``: what made it (the generator's commit and the tree of ``icm/``, the config
  text and its hash, the Python, Playwright and Chromium versions that rendered it, the
  mailroom contract pins and, when checked, the mailroom-dojo commit it was validated against),
  every file with its sha256 and size, counts per class, subclass and set, and two digests;
* ``DATASET_CARD.md``: the same for a reader, and that every document in it is synthetic.

Files are of two kinds. **Data** files (the rows, labels, claims, expectations and set
assignments) depend only on the generator and the config, so a text-only regeneration on any
machine must reproduce them byte for byte: ``data_digest`` covers them. **Render** files (PDFs,
page images and the files that record their pages and hashes) also depend on the Chromium build
that drew them: ``render_digest`` covers them, and they are compared only when asked.

``verify`` regenerates a release from the config it holds (text only, unless ``renders``) and
compares every hash; or, given ``data``, checks a copy someone already has. Nothing here reads
the clock: two builds of one commit and config write identical ``release.json`` files.
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import yaml

from . import __version__
from .config import GenConfig
from .schema import contract

SCHEMA = "icm.release/v1"
#: Directories and files whose bytes depend on the renderer as well as the config.
RENDER_DIRS = ("pdf", "pages", "claim_files")
RENDER_FILES = ("renditions.jsonl", "bundles.jsonl", "manifest.json")
#: What a release writes beside the dataset: never part of its own hashes.
METADATA = ("release.json", "DATASET_CARD.md")
REPO = Path(__file__).resolve().parents[1]


class ReleaseError(RuntimeError):
    """A release that must not be written, or a copy that does not match its release."""


def is_render(path: str) -> bool:
    """Whether the file at ``path`` (relative to the dataset) depends on the renderer."""
    return path.split("/", 1)[0] in RENDER_DIRS or path in RENDER_FILES


def hash_tree(root: str | Path) -> dict[str, dict[str, Any]]:
    """Every file under ``root`` but the release's own metadata: sha256 and size, by path."""
    root = Path(root)
    files = {}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        if rel in METADATA:
            continue
        data = path.read_bytes()
        files[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    return files


def digest(files: dict[str, dict[str, Any]]) -> str:
    """sha256 over ``sha256sum``-style lines, one per file in path order: the files' identity."""
    lines = "".join(f"{files[p]['sha256']}  {p}\n" for p in sorted(files))
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


def _git(*args: str, cwd: Path = REPO) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def git_state(repo: Path = REPO) -> dict[str, Any]:
    """The generator as committed: HEAD, the tree of ``icm/`` (what generates; docs and tests may
    move without changing a byte), and whether ``icm/`` or ``pyproject.toml`` has uncommitted
    changes, in which case the commit does not say what generated the data."""
    commit = _git("rev-parse", "HEAD", cwd=repo)
    if commit is None:
        return {"commit": None, "icm_tree": None, "clean": False}
    status = _git("status", "--porcelain", "--", "icm", "pyproject.toml", cwd=repo)
    return {"commit": commit, "icm_tree": _git("rev-parse", "HEAD:icm", cwd=repo), "clean": status == ""}


def environment(cfg: GenConfig) -> dict[str, str]:
    """The tools whose versions the bytes depend on: Python always; Playwright and Chromium when
    PDFs are drawn; pypdfium2 when pages are rasterized; tesseract when scans are read."""
    env = {"python": platform.python_version()}
    if "pdf" in cfg.renditions:
        from importlib.metadata import version

        from playwright.sync_api import sync_playwright

        env["playwright"] = version("playwright")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            env["chromium"] = browser.version
            browser.close()
    if "png" in cfg.renditions:
        from importlib.metadata import version

        env["pypdfium2"] = version("pypdfium2")
    if cfg.image_grade != "Q1":
        from .noise.image import tesseract_version

        env["tesseract"] = tesseract_version()
    return env


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def counts(data: str | Path) -> dict[str, Any]:
    """Documents per class, subclass and set; claims; matters."""
    data = Path(data)
    truth = _read(data / "ground_truth.jsonl")
    sets = {r["document_id"]: r.get("set", "") for r in _read(data / "extended.jsonl")}
    cells: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    for row in truth:
        cells[row["expected"]][row["expected_subclass"]][sets.get(row["document_id"], "") or "unassigned"] += 1
    return {
        "documents": len(truth),
        "claims": len((data / "claims.jsonl").read_text(encoding="utf-8").splitlines()),
        "matters": len({r["matter_id"] for r in truth}),
        "by_class": {c: {s: dict(sorted(n.items())) for s, n in sorted(subs.items())}
                     for c, subs in sorted(cells.items())},
    }


def _config_from_text(text: str) -> GenConfig:
    return GenConfig.model_validate(yaml.safe_load(text) or {})


def build(config: str | Path, out: str | Path, *, name: str | None = None, allow_dirty: bool = False,
          dojo: str | Path | None = None, record: str | Path | None = None) -> dict[str, Any]:
    """Generate the release ``config`` describes into ``out`` (which must be empty or absent);
    return its ``release.json``. ``dojo``: a mailroom-dojo checkout to validate the set against
    (``validated_against``). ``record``: a directory to copy ``release.json``, the config and the
    card to, such as ``releases/<name>/`` in this repository."""
    from .audit.contract import audit
    from .export.mailroom import config_record, write_dataset

    text = Path(config).read_text(encoding="utf-8")
    cfg = _config_from_text(text)
    git = git_state()
    if not git["clean"] and not allow_dirty:
        raise ReleaseError("the generator has uncommitted changes in icm/ or pyproject.toml (or is not a git "
                           "checkout): commit them, so the release names what generated it")
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise ReleaseError(f"{out} is not empty: a release is written into a fresh directory")
    write_dataset(cfg, out)
    findings = audit(out)
    if findings:
        raise ReleaseError(f"icm audit found {len(findings)} problem(s); first: {findings[0]}")
    files = hash_tree(out)
    data = {p: f for p, f in files.items() if not is_render(p)}
    render = {p: f for p, f in files.items() if is_render(p)}
    release = {
        "schema": SCHEMA,
        "name": name or cfg.dataset_name,
        "generator": {"version": __version__, **git},
        "config": {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "text": text,
                   "record": config_record(cfg)},
        "environment": environment(cfg),
        "contract": {"mailroom_dojo_commit": contract.MAILROOM_DOJO_COMMIT, "pins": contract.CONTRACT_PINS},
        "validated_against": validate_with_dojo(out, Path(dojo)) if dojo else None,
        "counts": counts(out),
        "data_digest": digest(data),
        "render_digest": digest(render),
        "bytes": {"data": sum(f["bytes"] for f in data.values()), "render": sum(f["bytes"] for f in render.values())},
        "files": {p: {**f, "kind": "render" if is_render(p) else "data"} for p, f in files.items()},
    }
    _write_metadata(out, release, text)
    if record is not None:
        _write_metadata(Path(record), release, text, with_config=True)
    return release


def _write_metadata(directory: Path, release: dict[str, Any], config_text: str, with_config: bool = False) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "release.json").write_text(json.dumps(release, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (directory / "DATASET_CARD.md").write_text(card(release), encoding="utf-8")
    if with_config:
        (directory / "config.yaml").write_text(config_text, encoding="utf-8")


def card(release: dict[str, Any]) -> str:
    """The dataset card: what the set is, that it is synthetic, what made it and how to check it."""
    gen, c, env = release["generator"], release["counts"], release["environment"]
    name = release["name"]
    lines = [
        f"# {name}",
        "",
        "## Synthetic data",
        "",
        ("Every document in this set is synthetic, generated by ideal-claims-machine. Every person, "
         "organization, address, policy, claim and amount is invented; mail domains are reserved "
         "`.example` and `.test` names; no real claim, customer or correspondence was used. The labels "
         "are true by construction: each document was printed from the facts its labels state."),
        "",
        "## Contents",
        "",
        f"- {c['documents']} documents in {c['matters']} matters, {c['claims']} of them claim files.",
        f"- Data: {release['bytes']['data']:,} bytes (rows, labels, claims, expectations, set assignments).",
    ]
    lines.append(f"- Renderer-dependent: {release['bytes']['render']:,} bytes (the manifest, the claim packages' "
                 "page ranges and, when drawn, the PDFs and claim files).")
    lines += ["", "| class | subclass | " + " | ".join(_sets(c)) + " |",
              "|---|---|" + "---:|" * len(_sets(c))]
    for cls, subs in c["by_class"].items():
        for sub, by_set in subs.items():
            lines.append(f"| {cls} | {sub} | " + " | ".join(str(by_set.get(s, 0)) for s in _sets(c)) + " |")
    validated = release["validated_against"]
    lines += [
        "",
        "## Provenance",
        "",
        (f"- Generator: ideal-claims-machine {gen['version']}, commit `{gen['commit']}`, `icm/` tree "
         f"`{gen['icm_tree']}`" + ("" if gen["clean"] else " (**uncommitted changes: not reproducible**)") + "."),
        (f"- Config: sha256 `{release['config']['sha256']}` (held in full in `release.json` and `config.yaml`), "
         f"seed {release['config']['record']['seed']}."),
        "- Tools: " + ", ".join(f"{k} {v}" for k, v in env.items()) + ".",
        f"- Mailroom contract: mailroom-dojo `{release['contract']['mailroom_dojo_commit']}`.",
        "- Validated against mailroom-dojo: "
        + (f"`{validated['commit']}` ({validated['summary']})." if validated else "not checked for this release."),
        "",
        "## Digests",
        "",
        f"- Data: `{release['data_digest']}`",
        f"- Renderer-dependent: `{release['render_digest']}`",
        "",
        "Each digest is the sha256 of `sha256sum`-style lines (`<sha256>  <path>`, in path order) over its files;",
        "`release.json` lists every file.",
        "",
        "## Regenerate and verify",
        "",
        "```bash",
        f"git checkout {gen['commit']}",
        'pip install -e ".[render]" && python -m playwright install chromium',
        f"icm release verify releases/{name}/release.json            # data: text-only, any machine",
        f"icm release verify releases/{name}/release.json --renders  # and PDFs: needs the same Chromium",
        f"icm release verify releases/{name}/release.json --data DIR # a copy you already have",
        "```",
        "",
        "## Licence",
        "",
        "Not yet chosen: the owner decides (design section 14). Until then, no licence is granted.",
        "",
    ]
    return "\n".join(lines)


def _sets(c: dict[str, Any]) -> list[str]:
    seen = {s for subs in c["by_class"].values() for by_set in subs.values() for s in by_set}
    order = ["dev", "calibration", "heldout"]
    return [s for s in order if s in seen] + sorted(seen - set(order))


def compare(release: dict[str, Any], files: dict[str, dict[str, Any]], *, renders: bool) -> dict[str, Any]:
    """Every file of ``release`` (data only, unless ``renders``) against ``files``."""
    want = {p: f for p, f in release["files"].items() if renders or f["kind"] == "data"}
    have = {p: f for p, f in files.items() if renders or not is_render(p)}
    return {
        "checked": len(want),
        "missing": sorted(set(want) - set(have)),
        "extra": sorted(set(have) - set(want)),
        "mismatched": sorted(p for p in set(want) & set(have) if want[p]["sha256"] != have[p]["sha256"]),
    }


def verify(release_path: str | Path, *, data: str | Path | None = None, renders: bool = False,
           work: str | Path | None = None) -> dict[str, Any]:
    """Check a release: regenerate it from the config it holds (into ``work``, or a temporary
    directory) and compare every hash, or, given ``data``, compare a copy already on disk. Data
    files must match exactly; with ``renders``, so must the PDFs. Returns a report whose ``ok``
    says whether everything checked matched."""
    from .export.mailroom import write_dataset

    release = json.loads(Path(release_path).read_text(encoding="utf-8"))
    if release.get("schema") != SCHEMA:
        raise ReleaseError(f"{release_path}: not an {SCHEMA} release")
    if hashlib.sha256(release["config"]["text"].encode("utf-8")).hexdigest() != release["config"]["sha256"]:
        raise ReleaseError(f"{release_path}: the config text does not match its sha256")
    cfg = _config_from_text(release["config"]["text"])
    # Without PDFs nothing depends on a renderer: every file is compared.
    renders = renders or "pdf" not in cfg.renditions
    report: dict[str, Any] = {"release": release["name"], "renders": renders}
    git = git_state()
    report["generator"] = {"release": release["generator"]["commit"], "here": git["commit"],
                           "same_icm_tree": git["icm_tree"] == release["generator"]["icm_tree"] and git["clean"]}
    if data is not None:
        files = hash_tree(data)
        report["source"] = str(data)
    else:
        if not renders:
            cfg = GenConfig.model_validate({**cfg.model_dump(), "renditions": ["text"]})
        if renders and cfg.image_grade == "Q1" and "pdf" in cfg.renditions:
            env = environment(cfg)
            report["environment"] = {"release": release["environment"], "here": env}
        tmp = None
        if work is None:
            tmp = tempfile.mkdtemp(prefix="icm-release-")
            work = tmp
        try:
            target = Path(work)
            if target.exists() and any(target.iterdir()):
                raise ReleaseError(f"{target} is not empty: regeneration needs a fresh directory")
            write_dataset(cfg, target)
            files = hash_tree(target)
        finally:
            if tmp is not None:
                shutil.rmtree(tmp, ignore_errors=True)
        report["source"] = "regenerated"
    report.update(compare(release, files, renders=renders))
    data_files = {p: f for p, f in files.items() if not is_render(p)}
    report["data_digest"] = {"release": release["data_digest"], "here": digest(data_files)}
    report["ok"] = not (report["missing"] or report["extra"] or report["mismatched"])
    return report


def validate_with_dojo(data: Path, dojo_src: Path) -> dict[str, Any]:
    """Import ``data`` with a mailroom-dojo checkout the way dojo itself will: export the Hub
    layout (single documents and claim packages), build a snapshot with dojo's importer and its
    client profile, and require every ground-truth field to parse and every document's text to
    verify; when the checkout has document roles (dojo #105), require each written role to be
    placed by dojo's parser. Returns what ``validated_against`` records; raises on any failure."""
    from .classes import roles
    from .export.hub import export_hub

    for package in ("labels", "common", "record", "dojo"):
        src = dojo_src / "packages" / package / "src"
        if src.is_dir() and str(src) not in sys.path:
            sys.path.insert(0, str(src))
    try:
        from mailroom_labels.importers import hub
        from mailroom_labels.profile import load_profile
    except ImportError as exc:
        raise ReleaseError(f"cannot import mailroom-labels from {dojo_src} (and pyarrow): {exc}") from exc
    commit = _git("rev-parse", "HEAD", cwd=dojo_src)
    profile_path = dojo_src / "config" / "clients" / "mailroom-dataset" / "profile.yaml"
    result: dict[str, Any] = {"commit": commit, "pinned": commit == contract.MAILROOM_DOJO_COMMIT}
    with tempfile.TemporaryDirectory(prefix="icm-dojo-") as tmp:
        for bundles in (False, True):
            layout = Path(tmp) / f"layout-{bundles}"
            export_hub(data, layout, bundles=bundles)
            pins = {"0" * 40: {p.relative_to(layout).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in layout.rglob("*") if p.is_file()}}
            manifest = hub.build_hub(
                Path(tmp) / f"snapshot-{bundles}", dataset_dir=layout, default_dir=layout,
                profile=load_profile(profile_path),
                profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
                repository=contract.SOURCE_CORPUS, revision="0" * 40, pins=pins)
            source = manifest.source
            key = "packages" if bundles else "documents"
            if source["unparseable_gt_fields"]:
                raise ReleaseError(f"dojo could not parse {key} fields: {source['unparseable_gt_fields'][:5]}")
            if source["text_check"]["verified"] != source["rows"] or source["text_unverified_documents"]:
                raise ReleaseError(f"dojo could not verify the text of {key}: {source['text_unverified_documents'][:5]}")
            result[key] = source["rows"]
    try:
        from mailroom_labels import document_roles
    except ImportError:
        result["document_roles"] = "not in this checkout"
    else:
        parsed = document_roles.parse_document_roles(
            {"schema": document_roles.DOCUMENT_ROLES_SCHEMA,
             "classes": {c: {g: list(t) for g, t in groups.items()} for c, groups in roles.ROLES.items()}})
        unplaced = sorted({(r["expected"], r["group_role"]) for r in _read(data / "ground_truth.jsonl")
                           if parsed.group_of(r["expected"], r["group_role"]) is None})
        if unplaced:
            raise ReleaseError(f"dojo's role parser places no group for {unplaced[:5]}")
        result["document_roles"] = "every written role placed (with ICM's additions)"
    result["summary"] = (f"{result['documents']} documents and {result['packages']} packages imported with every "
                         f"field parsed and every text verified; document roles: {result['document_roles']}")
    return result
