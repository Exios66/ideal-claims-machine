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

A set whose text is read back from its pages (a scanned image grade) has no data files: its
text depends on the renderer and on tesseract too, so every file is a render file. A set with
fill noise draws on its PDFs, so it cannot be regenerated text-only either.

``verify`` regenerates a release from the config it holds (text only, unless ``renders`` or the
set needs its renders) and compares every hash; or, given ``data``, checks a copy someone
already has. ``pack`` writes the release as two reproducible archives, data and renders, with a
``SHA256SUMS``. Nothing here reads the clock: two builds of one commit and config write
identical ``release.json`` files, and two packs identical archives.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import platform
import re
import shutil
import subprocess
import sys
import tarfile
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
#: What a release writes beside the dataset (and its archive carries): never part of its own hashes.
METADATA = ("release.json", "DATASET_CARD.md", "config.yaml")
REPO = Path(__file__).resolve().parents[1]
#: Licences a release may carry, by SPDX identifier: their names and where their terms are.
LICENCES = {
    "CC-BY-4.0": ("Creative Commons Attribution 4.0 International",
                  "https://creativecommons.org/licenses/by/4.0/legalcode"),
    "CC-BY-SA-4.0": ("Creative Commons Attribution-ShareAlike 4.0 International",
                     "https://creativecommons.org/licenses/by-sa/4.0/legalcode"),
    "CC0-1.0": ("Creative Commons Zero 1.0 Universal", "https://creativecommons.org/publicdomain/zero/1.0/legalcode"),
}


class ReleaseError(RuntimeError):
    """A release that must not be written, or a copy that does not match its release."""


#: A release name is a plain file name: it names the archives and their top folder, so it can
#: neither leave the directory they are written to nor hide in it.
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def check_name(name: str) -> str:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ReleaseError(f"release name {name!r} must be letters, digits, '.', '_' or '-', "
                           "starting with a letter or digit")
    return name


def is_render(path: str, cfg: GenConfig | None = None) -> bool:
    """Whether the file at ``path`` (relative to the dataset) depends on the renderer. In a
    scanned set (``cfg.image_grade`` other than Q1) every file does: its text is OCR."""
    if cfg is not None and cfg.image_grade != "Q1":
        return True
    return path.split("/", 1)[0] in RENDER_DIRS or path in RENDER_FILES


def needs_renders(cfg: GenConfig) -> bool:
    """Whether the set can only be regenerated with its PDFs: fill noise draws on them, and a
    scanned grade reads its text back from them."""
    return "pdf" in cfg.renditions and (cfg.fill_noise_rate > 0 or cfg.image_grade != "Q1")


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
    top = _git("rev-parse", "--show-toplevel", cwd=repo)
    # An installed copy inside some other repository (a virtualenv in a checkout) is not this
    # generator's checkout: its HEAD would name the wrong commit.
    if commit is None or top is None or Path(top).resolve() != Path(repo).resolve():
        return {"commit": None, "icm_tree": None, "clean": False}
    status = _git("status", "--porcelain", "--", "icm", "pyproject.toml", cwd=repo)
    return {"commit": commit, "icm_tree": _git("rev-parse", "HEAD:icm", cwd=repo), "clean": status == ""}


def environment(cfg: GenConfig) -> dict[str, str]:
    """The tools whose versions the bytes depend on: Python always; when PDFs are drawn,
    Playwright and Chromium, pypdfium2 (every page's text layer is read back), pypdf (claim files)
    and Pillow (marks, scans and page images); tesseract when scans are read."""
    env = {"python": platform.python_version()}
    if "pdf" in cfg.renditions:
        from importlib.metadata import PackageNotFoundError, version

        from playwright.sync_api import sync_playwright

        env["playwright"] = version("playwright")
        for package in ("pypdfium2", "pypdf", "Pillow"):
            try:
                env[package.lower()] = version(package)
            except PackageNotFoundError:
                env[package.lower()] = "not installed"
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            env["chromium"] = browser.version
            browser.close()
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
          dojo: str | Path | None = None, record: str | Path | None = None,
          licence: str | None = None) -> dict[str, Any]:
    """Generate the release ``config`` describes into ``out`` (which must be empty or absent);
    return its ``release.json``. ``dojo``: a mailroom-dojo checkout to validate the set against
    (``validated_against``). ``record``: a directory to copy ``release.json``, the config and the
    card to, such as ``releases/<name>/`` in this repository. ``licence``: the SPDX identifier
    of the licence the data is offered under (``LICENCES``); none means none is granted."""
    from .audit.contract import audit
    from .export.mailroom import config_record, write_dataset

    if licence is not None and licence not in LICENCES:
        raise ReleaseError(f"unknown licence {licence!r}; one of {sorted(LICENCES)} (SPDX identifiers)")
    text = Path(config).read_text(encoding="utf-8")
    cfg = _config_from_text(text)
    name = check_name(cfg.dataset_name if name is None else name)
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
    data = {p: f for p, f in files.items() if not is_render(p, cfg)}
    render = {p: f for p, f in files.items() if is_render(p, cfg)}
    release = {
        "schema": SCHEMA,
        "name": name,
        "generator": {"version": __version__, **git},
        "config": {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "text": text,
                   "record": config_record(cfg)},
        "environment": environment(cfg),
        "licence": licence,
        "contract": {"mailroom_dojo_commit": contract.MAILROOM_DOJO_COMMIT, "pins": contract.CONTRACT_PINS},
        "validated_against": validate_with_dojo(out, Path(dojo)) if dojo else None,
        "counts": counts(out),
        "data_digest": digest(data),
        "render_digest": digest(render),
        "bytes": {"data": sum(f["bytes"] for f in data.values()), "render": sum(f["bytes"] for f in render.values())},
        "files": {p: {**f, "kind": "render" if is_render(p, cfg) else "data"} for p, f in files.items()},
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
    ]
    folded = (validated or {}).get("folded_subclasses") or {}
    if folded:
        lines += ["## Known limits", ""]
        for cls, subs in folded.items():
            lines.append(f"- dojo's `{cls}` class does not list the subclasses {', '.join(f'`{s}`' for s in subs)} "
                         "yet: until it does, dojo folds them to its unknown subclass. The labels here keep them.")
        lines.append("")
    lines += [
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
        (f"`{name}-data.tar.gz` holds the data files with `release.json`, this card and `config.yaml`; "
         f"`{name}-renders.tar.gz` the renderer-dependent files. Unpack both into one directory for the whole set."),
        "",
        "## Licence",
        "",
    ]
    licence = release.get("licence")
    if licence:
        title, terms = LICENCES[licence]
        lines += [(f"The data is licensed under {title} (`{licence}`): {terms}. Attribute it as "
                   f"\"{name}, generated by ideal-claims-machine\". The generator's code is not covered by "
                   "this licence."), ""]
    else:
        lines += ["Not yet chosen: the owner decides (design section 14). Until then, no licence is granted.", ""]
    return "\n".join(lines)


def _sets(c: dict[str, Any]) -> list[str]:
    seen = {s for subs in c["by_class"].values() for by_set in subs.values() for s in by_set}
    order = ["dev", "calibration", "heldout"]
    return [s for s in order if s in seen] + sorted(seen - set(order))


def compare(release: dict[str, Any], files: dict[str, dict[str, Any]], *, renders: bool,
            present: bool = False) -> dict[str, Any]:
    """Every file of ``release`` (data only, unless ``renders``) against ``files``. With
    ``present``, the render files that ``files`` holds are compared too (a copy with renders)."""
    def kind(path: str) -> str:
        return release["files"].get(path, {}).get("kind") or ("render" if is_render(path) else "data")

    want = {p: f for p, f in release["files"].items() if renders or f["kind"] == "data" or (present and p in files)}
    have = {p: f for p, f in files.items() if renders or kind(p) == "data" or present}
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
    files must match exactly; with ``renders``, so must the PDFs. A copy is compared file for
    file, render files included where it has them (all of them with ``renders``). A set that
    needs its renders to regenerate (``needs_renders``) is regenerated with them. Returns a
    report whose ``ok`` says whether everything checked matched."""
    from .export.mailroom import write_dataset

    release = json.loads(Path(release_path).read_text(encoding="utf-8"))
    if release.get("schema") != SCHEMA:
        raise ReleaseError(f"{release_path}: not an {SCHEMA} release")
    if hashlib.sha256(release["config"]["text"].encode("utf-8")).hexdigest() != release["config"]["sha256"]:
        raise ReleaseError(f"{release_path}: the config text does not match its sha256")
    cfg = _config_from_text(release["config"]["text"])
    report: dict[str, Any] = {"release": release["name"]}
    if data is None:
        if not renders and needs_renders(cfg):
            report["note"] = ("this set draws on its PDFs (fill noise or a scanned grade), so it cannot be "
                              "regenerated text-only: regenerated with its renders")
            renders = True
        # Without PDFs nothing depends on a renderer: every file is compared.
        renders = renders or "pdf" not in cfg.renditions
    report["renders"] = renders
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
    report.update(compare(release, files, renders=renders, present=data is not None))
    if data is not None:
        report["renders"] = renders or not any(f["kind"] == "render" and p not in files
                                               for p, f in release["files"].items())
    data_files = {p: f for p, f in files.items() if release["files"].get(p, {}).get("kind", "data") == "data"}
    report["data_digest"] = {"release": release["data_digest"], "here": digest(data_files)}
    report["ok"] = not (report["missing"] or report["extra"] or report["mismatched"])
    return report


def validate_with_dojo(data: Path, dojo_src: Path) -> dict[str, Any]:
    """Import ``data`` with a mailroom-dojo checkout the way dojo itself will: export the Hub
    layout (single documents and claim packages), build a snapshot with dojo's importer and its
    client profile, and require every ground-truth field to parse and every document's text to
    verify; when the checkout has document roles (dojo #105), require each written role to be
    placed by dojo's parser; and score every document's and package's ground truth, fed back as the
    answer, with dojo's scorer (``score_perfect``). Returns what ``validated_against`` records;
    raises on any failure."""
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
        for key, bundles in (("documents", False), ("packages", True)):
            layout = Path(tmp) / f"layout-{key}"
            export_hub(data, layout, bundles=bundles)
            pins = {"0" * 40: {p.relative_to(layout).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in layout.rglob("*") if p.is_file()}}
            manifest = hub.build_hub(
                Path(tmp) / f"snapshot-{key}", dataset_dir=layout, default_dir=layout,
                profile=load_profile(profile_path),
                profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
                repository=contract.SOURCE_CORPUS, revision="0" * 40, pins=pins)
            source = manifest.source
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
    result.update(score_perfect(data, dojo_src))
    scored = result["scored"]
    result["summary"] = (f"{result['documents']} documents and {result['packages']} packages imported with every "
                         f"field parsed and every text verified; document roles: {result['document_roles']}; "
                         f"perfect answers score 1.0 with every value verified for all {scored['rows']} rows, "
                         f"{scored['core']} of them on their class's core schema too")
    return result


def _profile_with_other(scoring_path: Path) -> Any:
    """dojo's scoring profile, with the proposed ``other`` class (``other/core.v1``, the handoff's
    request) added in memory unless dojo has registered it."""
    from mailroom_dojo.profile import load_scoring_profile

    from .classes.registry import OTHER

    scoring = yaml.safe_load(scoring_path.read_text(encoding="utf-8"))
    if OTHER.key not in {c["key"] for c in scoring["classes"]}:
        fields: dict[str, Any] = {}
        for name, kind in OTHER.field_types.items():
            vocab = OTHER.vocabularies.get(name)
            fields[name] = {"type": kind, "vocabulary": {"tokens": list(vocab), "fold": "exact"}} if vocab else kind
        scoring["classes"].append({"key": OTHER.key, "status": "live",
                                   "subclasses": {"tokens": list(OTHER.subclasses), "fold": "allowed_set"},
                                   "fields": fields})
    return load_scoring_profile(scoring)


def score_perfect(data: Path, dojo_src: Path) -> dict[str, Any]:
    """Every document and claim package of ``data``, its ground truth fed back as the answer,
    scored by dojo's scorer on the full profile and, where dojo has one for the class, on the
    subclass's core schema: each must score 1.0 with verified precision 1.0. A row with no core
    field to score (a liability receipt, paid by the claimant) scores none there, which is right.
    Also lists the subclasses written that dojo's profile does not list for their class, which
    dojo folds to its unknown subclass."""
    from mailroom_dojo.field_scoring import score_extraction
    from mailroom_labels.extraction_schema import load_lineages

    from .classes import spec_for
    from .export.mail import decode_fields

    client = dojo_src / "config" / "clients" / "mailroom-dataset"
    profile = _profile_with_other(client / "scoring.yaml")
    lineages = load_lineages(client / "extraction-schema")
    counts = Counter()
    failures: list[str] = []
    folded: dict[str, set[str]] = defaultdict(set)
    for default, truth_file in (("default.jsonl", "ground_truth.jsonl"),
                                ("bundles_default.jsonl", "bundles_ground_truth.jsonl")):
        if not (data / truth_file).exists():
            continue
        text = {r["filename"]: r["doc_text"] for r in _read(data / default)}
        for row in _read(data / truth_file):
            cls, sub, name = row["expected"], row["expected_subclass"], row["filename"]
            truth = decode_fields(row["gt_fields"], dict(spec_for(cls).field_types))
            full = score_extraction(profile, cls, truth, truth, doc_text=text[name], subclass=sub)
            counts["rows"] += 1
            if full.overall_score != 1.0 or full.audit_support["verified_precision"] != 1.0:
                failures.append(f"{name}: {full.overall_score} / {full.audit_support['verified_precision']}")
            if sub not in profile.require_class(cls).subclasses.tokens:
                folded[cls].add(sub)
            try:
                schema = lineages.effective_schema(cls, sub)
            except KeyError:
                continue  # no core schema lineage for the class yet (other)
            core = score_extraction(profile, cls, truth, truth, doc_text=text[name], schema=schema, subclass=sub)
            if core.overall_score is None and not core.field_scores:
                counts["no_core_field"] += 1
            elif core.overall_score != 1.0:
                failures.append(f"{name}: core {core.overall_score}")
            else:
                counts["core"] += 1
    if failures:
        raise ReleaseError(f"{len(failures)} perfect answer(s) do not score 1.0 under dojo; first: {failures[:3]}")
    return {"scored": dict(sorted(counts.items())),
            "folded_subclasses": {c: sorted(s) for c, s in sorted(folded.items())}}


def _add(tar: tarfile.TarFile, arcname: str, data: bytes) -> None:
    info = tarfile.TarInfo(arcname)
    info.size, info.mtime, info.mode = len(data), 0, 0o644
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    tar.addfile(info, io.BytesIO(data))


def _archive(path: Path, members: list[tuple[str, Path | bytes]]) -> None:
    """A tar.gz that depends only on its members: sorted, every time and owner zero, and a gzip
    header with no name or time."""
    with path.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz, \
            tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for arcname, source in sorted(members, key=lambda m: m[0]):
            _add(tar, arcname, source if isinstance(source, bytes) else source.read_bytes())


def pack(release_dir: str | Path, dest: str | Path, *, renders: bool = True) -> dict[str, Any]:
    """Write a built release (``release_dir``, as ``build`` wrote it) as two archives in ``dest``:
    ``<name>-data.tar.gz`` (the data files, ``release.json``, the card and ``config.yaml``) and
    ``<name>-renders.tar.gz`` (the renderer-dependent files), each under a ``<name>/`` folder, and
    ``SHA256SUMS`` for both. Refuses a directory whose files do not match its ``release.json``.
    With ``renders`` false, writes and checks the data archive only (a machine whose renderer
    draws other bytes can still publish the data, which is the same everywhere)."""
    root, dest = Path(release_dir), Path(dest)
    release = json.loads((root / "release.json").read_text(encoding="utf-8"))
    check_name(release.get("name"))
    report = compare(release, hash_tree(root), renders=renders)
    if report["missing"] or report["extra"] or report["mismatched"]:
        raise ReleaseError(f"{root} does not match its release.json: {report}")
    name = release["name"]  # checked above: a plain file name
    dest.mkdir(parents=True, exist_ok=True)
    meta = [(f"{name}/release.json", root / "release.json"), (f"{name}/DATASET_CARD.md", root / "DATASET_CARD.md"),
            (f"{name}/config.yaml", release["config"]["text"].encode("utf-8"))]
    parts: dict[str, list[tuple[str, Path | bytes]]] = {"data": meta, **({"renders": []} if renders else {})}
    for rel, f in release["files"].items():
        if f["kind"] == "data" or renders:
            parts["data" if f["kind"] == "data" else "renders"].append((f"{name}/{rel}", root / rel))
    sums, written = [], {}
    for part, members in parts.items():
        path = dest / f"{name}-{part}.tar.gz"
        _archive(path, members)
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        sums.append(f"{sha}  {path.name}\n")
        written[path.name] = {"sha256": sha, "bytes": path.stat().st_size, "files": len(members)}
    (dest / "SHA256SUMS").write_text("".join(sums), encoding="utf-8")
    return written
