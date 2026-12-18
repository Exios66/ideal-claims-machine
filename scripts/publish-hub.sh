#!/usr/bin/env bash
# Publish a release to the Hugging Face Hub, from your own machine, after its GitHub release
# (scripts/publish-release.sh, with its renders). Run from a clean checkout that holds
# releases/<name>/, with `gh` signed in to this repository and a Hugging Face token
# (`hf auth login`, or HF_TOKEN):
#
#   scripts/publish-hub.sh ideal-claims-mailroom-v1 OWNER/REPO            # private repository
#   scripts/publish-hub.sh ideal-claims-mailroom-v1 OWNER/REPO --public   # public repository
#   scripts/publish-hub.sh ideal-claims-mailroom-v1 OWNER/REPO --dry-run  # stage, check, upload nothing
#
# It downloads the GitHub release's assets and checks them against its SHA256SUMS, unpacks them,
# and stages the Hub folder (`icm release hub-stage`), which refuses any file that does not match
# the committed releases/<name>/release.json. The staged archives must be the GitHub release's,
# byte for byte. Then `icm release hub-push` creates the repository (private unless --public;
# an existing repository keeps its visibility), uploads the folder as the repository's whole
# content, tags it <name>, downloads the tag back and checks every file. Nothing is regenerated
# and no PDF is drawn here, so no Chromium is needed.
#
# SKIP_INSTALL=1 skips `pip install`; GH names the gh command (tests).
set -euo pipefail

usage="usage: scripts/publish-hub.sh NAME OWNER/REPO [--public] [--dry-run]"
name="${1:?$usage}"
repo="${2:?$usage}"
shift 2
public=() dry_run=0
for arg in "$@"; do
  case "$arg" in
    --public) public=(--public) ;;
    --dry-run) dry_run=1 ;;
    *) echo "$usage" >&2; exit 2 ;;
  esac
done
gh="${GH:-gh}"
record="releases/$name"
die() { echo "publish-hub: $*" >&2; exit 1; }

[ -f "$record/release.json" ] || die "no $record/release.json"
[ -z "$(git status --porcelain -- "$record")" ] || die "commit or discard your changes under $record first"
[ "$(python -c 'import json, sys; print(json.load(open(sys.argv[1]))["name"])' "$record/release.json")" = "$name" ] \
  || die "$record/release.json does not name $name"
"$gh" release view "$name" >/dev/null 2>&1 || die "no GitHub release $name: publish it first (scripts/publish-release.sh $name)"

if [ "${SKIP_INSTALL:-}" != 1 ]; then
  pip install -e ".[hub,publish]"
fi

work="$PWD/out/publish-hub/$name"
rm -rf "$work"
mkdir -p "$work"

echo "== download the GitHub release's assets and check them"
"$gh" release download "$name" --dir "$work/download"
if command -v sha256sum >/dev/null; then sums=(sha256sum -c); else sums=(shasum -a 256 -c); fi  # macOS: shasum
(cd "$work/download" && "${sums[@]}" SHA256SUMS)
[ -f "$work/download/$name-renders.tar.gz" ] \
  || die "the GitHub release $name has no renders archive (published --data-only): the Hub rows need the whole set"

echo "== unpack"
python - "$work/download" "$work/unpacked" "$name" <<'PY'
import sys, tarfile
from pathlib import Path
src, dest, name = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
for part in ("data", "renders"):
    with tarfile.open(src / f"{name}-{part}.tar.gz") as tar:
        tar.extractall(dest, filter="data")  # refuses links and paths outside dest
PY

# The card links the generator's repository, from origin when it is a GitHub remote (never a URL
# with credentials in it).
source_url=$(python - "$(git remote get-url origin 2>/dev/null || true)" <<'PY'
import re, sys
m = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?",
                 sys.argv[1])
print(f"https://github.com/{m.group(1)}" if m else "")
PY
)

echo "== stage the Hub folder from the release's own files"
icm release hub-stage "$work/unpacked/$name" --out "$work/stage" --repo "$repo" --record "$record/release.json" \
  ${source_url:+--source-url "$source_url"}
cmp "$work/stage/archives/SHA256SUMS" "$work/download/SHA256SUMS" \
  || die "the staged archives are not the GitHub release's"

if [ "$dry_run" = 1 ]; then
  echo "dry run: staged $name for $repo in $work/stage; nothing uploaded"
  exit 0
fi

echo "== upload to $repo, tag $name, download back and check every file"
# ${a[@]+...}: an empty array under set -u, in macOS bash 3.2 as well
icm release hub-push "$work/stage" --repo "$repo" ${public[@]+"${public[@]}"}
echo "published $name to https://huggingface.co/datasets/$repo (tag $name)"
