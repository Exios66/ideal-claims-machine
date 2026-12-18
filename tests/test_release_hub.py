"""A release on the Hugging Face Hub: ``icm release hub-stage`` writes the folder from a whole,
verified release; ``icm release hub-push`` uploads it, tags it and checks every file back (here
against an in-memory Hub, never the network)."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from icm import release, release_hub
from icm.cli import main

pytest.importorskip("pyarrow")

ROOT = Path(__file__).resolve().parents[1]
CONFIG = (Path(__file__).parent / "data" / "release-smoke.yaml").read_text(encoding="utf-8")
REPO = "example-owner/icm-release-test"


@pytest.fixture(scope="module")
def unpacked(tmp_path_factory) -> tuple[Path, Path, Path]:
    """A licensed release, packed, and its two archives unpacked the way a download is: the
    unpacked release, the committed record, and the original archives."""
    root = tmp_path_factory.mktemp("hub")
    (root / "config.yaml").write_text(CONFIG, encoding="utf-8")
    release.build(root / "config.yaml", root / "built", allow_dirty=True, record=root / "record", licence="CC-BY-4.0")
    release.pack(root / "built", root / "packed")
    for archive in sorted((root / "packed").glob("*.tar.gz")):
        with tarfile.open(archive) as tar:
            tar.extractall(root / "unpacked", filter="data")
    return root / "unpacked" / "icm-release-test", root / "record" / "release.json", root / "packed"


@pytest.fixture(scope="module")
def staged(unpacked, tmp_path_factory) -> tuple[Path, dict]:
    copy, record, _ = unpacked
    out = tmp_path_factory.mktemp("stage") / "stage"
    return out, release_hub.stage(copy, out, repo_id=REPO, record=record, source_url="https://example.test/icm")


def _front_matter(card: str) -> dict:
    assert card.startswith("---\n")
    return yaml.safe_load(card.split("---\n", 2)[1])


def test_a_staged_folder_holds_the_rows_the_archives_and_the_record(staged, unpacked):
    out, summary = staged
    _, record, packed = unpacked
    assert summary["configs"] == ["default", "ground_truth", "packages", "packages_ground_truth"]
    assert (out / "release.json").read_bytes() == record.read_bytes()
    assert (out / "config.yaml").read_text(encoding="utf-8") == CONFIG
    assert (out / "manifest.txt").is_file() and (out / "packages" / "manifest.txt").is_file()
    # the archives are pack's, byte for byte: the GitHub release's assets
    for f in packed.iterdir():
        assert (out / "archives" / f.name).read_bytes() == f.read_bytes(), f.name


def test_the_card_carries_the_hubs_metadata_and_every_config_reads_files_that_exist(staged):
    out, _ = staged
    card = (out / "README.md").read_text(encoding="utf-8")
    meta = _front_matter(card)
    assert meta["license"] == "cc-by-4.0" and meta["pretty_name"] == "icm-release-test"
    assert meta["size_categories"] == ["n<1K"] and "synthetic" in meta["tags"]
    names = [c["config_name"] for c in meta["configs"]]
    assert names == ["default", "ground_truth", "packages", "packages_ground_truth"]
    for config in meta["configs"]:
        assert [d["split"] for d in config["data_files"]] == ["train", "test"]
        for d in config["data_files"]:
            assert list(out.glob(d["path"])), d["path"]
    # the body is the release's own card, then what this repository holds
    rel = json.loads((out / "release.json").read_text())
    assert release.card(rel) in card
    assert "## This repository" in card and f'load_dataset("{REPO}", "ground_truth", revision="icm-release-test")' in card
    assert "`splits/`" in card  # the release has experiment sets
    assert "Apache License 2.0" in card and "https://example.test/icm" in card


def test_staging_is_deterministic(unpacked, staged, tmp_path):
    copy, record, _ = unpacked
    out, _ = staged
    release_hub.stage(copy, tmp_path / "again", repo_id=REPO, record=record, source_url="https://example.test/icm")
    assert release_hub.all_files(tmp_path / "again") == release_hub.all_files(out)


def test_stage_refuses_a_set_without_its_renders(unpacked, tmp_path):
    copy, record, _ = unpacked
    partial = tmp_path / "partial"
    shutil.copytree(copy, partial)
    (partial / "manifest.json").unlink()  # renderer-dependent: in the renders archive
    with pytest.raises(release.ReleaseError, match="not the whole of"):
        release_hub.stage(partial, tmp_path / "out", repo_id=REPO, record=record)


def test_stage_refuses_a_changed_file_another_record_or_no_licence(unpacked, tmp_path):
    copy, record, _ = unpacked
    changed = tmp_path / "changed"
    shutil.copytree(copy, changed)
    (changed / "claims.jsonl").write_text("{}\n")
    with pytest.raises(release.ReleaseError, match="not the whole of"):
        release_hub.stage(changed, tmp_path / "out1", repo_id=REPO, record=record)
    other = tmp_path / "other.json"
    other.write_text(record.read_text().replace('"CC-BY-4.0"', '"CC0-1.0"'))
    with pytest.raises(release.ReleaseError, match="not the committed record"):
        release_hub.stage(copy, tmp_path / "out2", repo_id=REPO, record=other)
    unlicensed = tmp_path / "unlicensed"
    shutil.copytree(copy, unlicensed)
    rel = json.loads((unlicensed / "release.json").read_text())
    (unlicensed / "release.json").write_text(json.dumps({**rel, "licence": None}))
    with pytest.raises(release.ReleaseError, match="carries no licence"):
        release_hub.stage(unlicensed, tmp_path / "out3", repo_id=REPO)


def test_stage_refuses_a_folder_that_is_not_empty_and_a_malformed_repository(unpacked, tmp_path):
    copy, record, _ = unpacked
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x").write_text("x")
    with pytest.raises(release.ReleaseError, match="not empty"):
        release_hub.stage(copy, tmp_path / "busy", repo_id=REPO, record=record)
    for bad in ("no-owner", "a/b/c", "../x", "owner/", "owner/na me"):
        with pytest.raises(release.ReleaseError, match="not a Hub dataset repository"):
            release_hub.stage(copy, tmp_path / "out", repo_id=bad)


def test_the_stage_imports_through_dojos_hub_importer(staged):
    """The staged root and ``packages/`` are what dojo pins and imports from the Hub, extra files
    and all (needs a mailroom-dojo checkout: ``ICM_MAILROOM_DOJO_SRC``)."""
    src = os.environ.get("ICM_MAILROOM_DOJO_SRC")
    if not src:
        pytest.skip("mailroom-dojo checkout not available (set ICM_MAILROOM_DOJO_SRC)")
    import sys

    for package in ("labels", "common", "record", "dojo"):
        sys.path.insert(0, str(Path(src) / "packages" / package / "src"))
    from mailroom_labels.importers import hub
    from mailroom_labels.profile import load_profile

    out, _ = staged
    profile = Path(src) / "config" / "clients" / "mailroom-dataset" / "profile.yaml"
    rows = {}
    for key, layout in (("documents", out), ("packages", out / "packages")):
        pins = {"0" * 40: {p.relative_to(layout).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in layout.rglob("*") if p.is_file()}}
        source = hub.build_hub(out.parent / f"snapshot-{key}", dataset_dir=layout, default_dir=layout,
                               profile=load_profile(profile), profile_sha256=hashlib.sha256(profile.read_bytes()).hexdigest(),
                               repository="ideal-claims-machine", revision="0" * 40, pins=pins).source
        assert not source["unparseable_gt_fields"] and not source["text_unverified_documents"]
        assert source["text_check"]["verified"] == source["rows"]
        rows[key] = source["rows"]
    rel = json.loads((out / "release.json").read_text())
    assert rows["documents"] == rel["counts"]["documents"] and rows["packages"] == 2 * rel["counts"]["claims"]


class FakeHub:
    """The Hub as push uses it, in memory: repositories, commits, tags and downloads."""

    def __init__(self, *, signed_in: bool = True, corrupt: str | None = None):
        self.signed_in, self.corrupt = signed_in, corrupt
        self.repos: dict[str, dict] = {}
        self.calls: list[tuple[str, dict]] = []

    def whoami(self):
        if not self.signed_in:
            raise OSError("no token")
        return {"name": "tester"}

    def create_repo(self, repo_id, *, repo_type, visibility, exist_ok):
        self.calls.append(("create_repo", {"repo_id": repo_id, "repo_type": repo_type, "visibility": visibility}))
        self.repos.setdefault(repo_id, {"visibility": visibility, "files": {".gitattributes": b"*.parquet lfs\n"},
                                        "commits": {}, "tags": {}})

    def list_repo_refs(self, repo_id, *, repo_type):
        return SimpleNamespace(tags=[SimpleNamespace(name=t) for t in self.repos[repo_id]["tags"]])

    def upload_folder(self, *, repo_id, repo_type, folder_path, commit_message, delete_patterns):
        repo = self.repos[repo_id]
        self.calls.append(("upload_folder", {"repo_type": repo_type, "delete_patterns": delete_patterns}))
        files = {p: b for p, b in repo["files"].items()
                 if p == ".gitattributes" or not fnmatch.fnmatch(p, delete_patterns)}
        for path in Path(folder_path).rglob("*"):
            if path.is_file():
                files[path.relative_to(folder_path).as_posix()] = path.read_bytes()
        if self.corrupt:
            files[self.corrupt] = files[self.corrupt] + b"!"
        oid = hashlib.sha1(repr(sorted(files.items())).encode()).hexdigest()
        repo["files"], repo["commits"][oid] = files, dict(files)
        return SimpleNamespace(oid=oid)

    def create_tag(self, repo_id, *, repo_type, tag, revision, tag_message):
        self.repos[repo_id]["tags"][tag] = revision

    def snapshot_download(self, repo_id, *, repo_type, revision, local_dir):
        repo = self.repos[repo_id]
        for rel, data in repo["commits"][repo["tags"][revision]].items():
            target = Path(local_dir) / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (Path(local_dir) / ".cache" / "huggingface").mkdir(parents=True, exist_ok=True)
        (Path(local_dir) / ".cache" / "huggingface" / "lock").write_text("bookkeeping")


def test_push_creates_a_private_repository_uploads_tags_and_checks_every_file_back(staged):
    out, _ = staged
    hub = FakeHub()
    hub.repos[REPO] = {"visibility": "private", "files": {".gitattributes": b"", "stale.txt": b"old release"},
                       "commits": {}, "tags": {}}
    report = release_hub.push(out, REPO, api=hub)
    assert report["ok"], report
    assert report["checked"] == len(release_hub.all_files(out)) and report["tag"] == "icm-release-test"
    assert ("create_repo", {"repo_id": REPO, "repo_type": "dataset", "visibility": "private"}) in hub.calls
    # the repository's files are exactly the staged folder's: a previous release's leftovers go
    assert "stale.txt" not in hub.repos[REPO]["files"]
    assert hub.repos[REPO]["tags"] == {"icm-release-test": report["commit"]}
    with pytest.raises(release.ReleaseError, match="already has the tag"):
        release_hub.push(out, REPO, api=hub)


def test_push_public_only_when_asked(staged):
    out, _ = staged
    hub = FakeHub()
    assert release_hub.push(out, REPO, api=hub, public=True)["ok"]
    assert hub.calls[0][1]["visibility"] == "public"


def test_push_reports_a_file_the_hub_does_not_hold_as_uploaded(staged):
    out, _ = staged
    report = release_hub.push(out, REPO, api=FakeHub(corrupt="release.json"))
    assert not report["ok"] and report["mismatched"] == ["release.json"], report


def test_push_refuses_without_a_token_or_a_staged_folder(staged, unpacked):
    out, _ = staged
    copy, _, _ = unpacked
    with pytest.raises(release.ReleaseError, match="hf auth login"):
        release_hub.push(out, REPO, api=FakeHub(signed_in=False))
    with pytest.raises(release.ReleaseError, match="not a staged Hub folder"):
        release_hub.push(copy, REPO, api=FakeHub())


def test_the_cli_stages_and_refuses_a_malformed_repository(unpacked, tmp_path, capsys):
    copy, record, _ = unpacked
    assert main(["release", "hub-stage", str(copy), "--out", str(tmp_path / "s"), "--repo", REPO,
                 "--record", str(record)]) == 0
    assert json.loads(capsys.readouterr().out)["configs"][0] == "default"
    assert main(["release", "hub-push", str(tmp_path / "s"), "--repo", "not-a-repo"]) == 1
    assert "not a Hub dataset repository" in capsys.readouterr().err


@pytest.mark.parametrize(("rows", "bucket"), [(0, "n<1K"), (999, "n<1K"), (1_000, "1K<n<10K"), (4_091, "1K<n<10K"),
                                              (10_000, "10K<n<100K"), (10**8, "n>10M")])
def test_size_categories_follow_the_hubs_buckets(rows, bucket):
    assert release_hub.size_category(rows) == bucket


def test_every_release_licence_has_a_hub_identifier():
    assert set(release_hub.HF_LICENCES) == set(release.LICENCES)


def test_the_code_licence_is_the_one_the_repository_and_its_metadata_state():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.lstrip().startswith("Apache License\n                           Version 2.0, January 2004")
    assert release_hub.CODE_LICENCE == "Apache-2.0"
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^license = "Apache-2\.0 AND OFL-1\.1"$', pyproject, re.MULTILINE)


SCRIPT = ROOT / "scripts" / "publish-hub.sh"
FAKE_GH = """#!/usr/bin/env bash
# gh as publish-hub.sh uses it: release view NAME; release download NAME --dir DIR
set -euo pipefail
[ -d "$FAKE_ASSETS" ] || exit 1
case "$2" in
  view) exit 0 ;;
  download) mkdir -p "$5"; cp "$FAKE_ASSETS"/* "$5"/ ;;
esac
"""


def _checkout(tmp_path: Path, record: Path, remote: str) -> Path:
    """A clean checkout holding releases/<name>/ and an origin remote, as the owner has."""
    import subprocess

    repo = tmp_path / "checkout"
    (repo / "releases" / "icm-release-test").mkdir(parents=True)
    shutil.copy(record, repo / "releases" / "icm-release-test" / "release.json")
    git = ["git", "-C", str(repo), "-c", "user.email=t@example.test", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "record"], check=True)
    subprocess.run([*git, "remote", "add", "origin", remote], check=True)
    return repo


def _publish(repo: Path, assets: Path | None, tmp_path: Path, *args: str):
    import subprocess
    import sys

    gh = tmp_path / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    env = {**os.environ, "GH": str(gh), "SKIP_INSTALL": "1", "FAKE_ASSETS": str(assets or tmp_path / "none"),
           "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(["bash", str(SCRIPT), "icm-release-test", REPO, *args], cwd=repo, env=env,
                          capture_output=True, text=True, check=False)


def test_the_publish_script_stages_the_github_release_and_uploads_nothing_on_a_dry_run(unpacked, tmp_path):
    _, record, packed = unpacked
    repo = _checkout(tmp_path, record, "git@github.com:example-owner/ideal-claims-machine.git")
    proc = _publish(repo, packed, tmp_path, "--dry-run")
    assert proc.returncode == 0, proc.stderr
    assert "dry run: staged icm-release-test" in proc.stdout and "nothing uploaded" in proc.stdout
    stage = repo / "out" / "publish-hub" / "icm-release-test" / "stage"
    assert (stage / "archives" / "SHA256SUMS").read_bytes() == (packed / "SHA256SUMS").read_bytes()
    card = (stage / "README.md").read_text(encoding="utf-8")
    assert "([source](https://github.com/example-owner/ideal-claims-machine))" in card


def test_the_publish_script_never_puts_a_remotes_credentials_in_the_card(unpacked, tmp_path):
    _, record, packed = unpacked
    repo = _checkout(tmp_path, record, "https://someone:s3cret-token@github.com/example-owner/icm.git")
    proc = _publish(repo, packed, tmp_path, "--dry-run")
    assert proc.returncode == 0, proc.stderr
    card = (repo / "out" / "publish-hub" / "icm-release-test" / "stage" / "README.md").read_text(encoding="utf-8")
    assert "s3cret" not in card and "[source]" not in card


def test_the_publish_script_refuses_a_data_only_release_tampered_assets_or_no_release(unpacked, tmp_path):
    _, record, packed = unpacked
    repo = _checkout(tmp_path, record, "git@github.com:example-owner/icm.git")
    assert "no GitHub release" in _publish(repo, None, tmp_path, "--dry-run").stderr
    data_only = tmp_path / "data-only"
    data_only.mkdir()
    shutil.copy(packed / "icm-release-test-data.tar.gz", data_only)
    (data_only / "SHA256SUMS").write_text(
        "".join(line + "\n" for line in (packed / "SHA256SUMS").read_text().splitlines() if "-data." in line))
    proc = _publish(repo, data_only, tmp_path, "--dry-run")
    assert proc.returncode != 0 and "no renders archive" in proc.stderr
    tampered = tmp_path / "tampered"
    shutil.copytree(packed, tampered)
    with (tampered / "icm-release-test-data.tar.gz").open("ab") as f:
        f.write(b"\0")
    proc = _publish(repo, tampered, tmp_path, "--dry-run")
    assert proc.returncode != 0 and "FAILED" in proc.stdout + proc.stderr


def test_push_calls_the_real_hub_client_with_arguments_it_takes():
    """The in-memory Hub accepts what push sends; this holds push to the pinned huggingface_hub's
    own signatures (the publish extra), so a renamed argument fails here, not on the owner's upload."""
    import inspect

    hf = pytest.importorskip("huggingface_hub")
    calls = {
        "whoami": set(),
        "create_repo": {"repo_type", "visibility", "exist_ok"},
        "list_repo_refs": {"repo_type"},
        "upload_folder": {"repo_id", "repo_type", "folder_path", "commit_message", "delete_patterns"},
        "create_tag": {"repo_type", "tag", "revision", "tag_message"},
        "snapshot_download": {"repo_type", "revision", "local_dir"},
    }
    for method, kwargs in calls.items():
        params = inspect.signature(getattr(hf.HfApi, method)).parameters
        assert kwargs <= set(params), (method, kwargs - set(params))
    source = inspect.getsource(release_hub.push)
    for method in calls:
        assert f"api.{method}(" in source, method
