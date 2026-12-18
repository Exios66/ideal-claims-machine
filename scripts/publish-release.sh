#!/usr/bin/env bash
# Publish a committed release (releases/<name>/) as a GitHub release, from your own machine:
# cloud sessions may not create GitHub releases. Run from a clean checkout of a pushed commit that
# holds releases/<name>/ (the release's tag points at it), with `gh` signed in to the repository:
#
#   scripts/publish-release.sh ideal-claims-mailroom-v1             # data and PDF archives
#   scripts/publish-release.sh ideal-claims-mailroom-v1 --data-only # data archive only
#
# It regenerates the set from the release's own generator commit (in a temporary git worktree), proves
# the bytes are the release's (`icm release verify --data`), packs
# reproducible archives, creates the release with them and the notes, then downloads every asset
# back and checks it against SHA256SUMS. The data regenerates identically on any machine; the
# PDFs need the Chromium the release names. If only renderer-dependent files differ here, it
# stops and says so: rerun with --data-only to publish the data archive alone.
#
# SKIP_INSTALL=1 skips `pip install` and the Chromium download; GH names the gh command (tests).
set -euo pipefail

name="${1:?usage: scripts/publish-release.sh NAME [--data-only]}"
data_only=0
[ "${2:-}" = "--data-only" ] && data_only=1
gh="${GH:-gh}"
record="releases/$name"
die() { echo "publish-release: $*" >&2; exit 1; }

[ -f "$record/release.json" ] || die "no $record/release.json"
[ -f "$record/RELEASE_NOTES.md" ] || die "no $record/RELEASE_NOTES.md"
field() { python -c 'import json, sys
r = json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."):
    r = r[k] if r is not None else None
print("" if r is None else r)' "$record/release.json" "$1"; }
[ "$(field name)" = "$name" ] || die "$record/release.json names $(field name), not $name"
generator=$(field generator.commit)
tree=$(field generator.icm_tree)
licence=$(field licence)

[ -z "$(git status --porcelain -- releases scripts)" ] || die "commit or discard your changes under releases/ and scripts/ first"
git cat-file -e "$generator^{commit}" 2>/dev/null || die "the release's generator commit $generator is not here: git fetch"
target=$(git rev-parse HEAD)
[ -n "$(git branch -r --contains "$target")" ] || die "push $target first: the release's tag points at it"
if "$gh" release view "$name" >/dev/null 2>&1; then die "a release named $name already exists"; fi

if [ "${SKIP_INSTALL:-}" != 1 ]; then
  pip install -e ".[render,hub]"
  python -m playwright install chromium
fi

work="$PWD/out/publish"
out="$work/$name"
packed="$work/$name-packed"
tree_dir="$work/$name-generator"
mkdir -p "$work"
git worktree remove --force "$tree_dir" 2>/dev/null || true
rm -rf "$out" "$packed" "$work/$name-download" "$tree_dir"
echo "== regenerate $name from its generator, $generator"
git worktree add -q --detach "$tree_dir" "$generator"
trap 'git worktree remove --force "$tree_dir" 2>/dev/null || true' EXIT
[ "$(git -C "$tree_dir" rev-parse HEAD:icm)" = "$tree" ] || die "$generator's icm/ is not the tree release.json names"
# python -m from the worktree imports the worktree's icm/, not this checkout's.
(cd "$tree_dir" && python -m icm.cli release build "$OLDPWD/$record/config.yaml" --out "$out" --name "$name" \
   ${licence:+--licence "$licence"} >/dev/null)
[ "$(python -c 'import json, sys; print(json.load(open(sys.argv[1]))["generator"]["commit"])' "$out/release.json")" = "$generator" ] \
  || die "the build did not run the release's generator"

echo "== the regenerated files are the release's"
if ! icm release verify "$record/release.json" --data "$out" > "$work/$name-verify.json"; then
  only_renders=$(python -c 'import json, sys
from icm.release import is_render
r = json.load(open(sys.argv[1]))
bad = r["missing"] + r["extra"] + r["mismatched"]
print(int(bool(bad)) and int(all(is_render(p) for p in bad)))' "$work/$name-verify.json")
  [ "$only_renders" = 1 ] || die "the data does not regenerate exactly: see $work/$name-verify.json"
  [ "$data_only" = 1 ] || die "the data matches but this machine draws other PDF bytes (see $work/$name-verify.json); rerun with --data-only"
  echo "   data matches; renderer-dependent files differ here, so only the data archive is published"
fi
# The archives carry the committed record, whose hashes the files were just checked against.
cp "$record/release.json" "$record/DATASET_CARD.md" "$out/"

echo "== pack"
if [ "$data_only" = 1 ]; then
  icm release pack "$out" --dest "$packed" --data-only >/dev/null
else
  icm release pack "$out" --dest "$packed" >/dev/null
fi
cat "$packed/SHA256SUMS"
notes="$work/$name-notes.md"
python -c 'import sys
notes = open(sys.argv[1]).read()
sums = open(sys.argv[2]).read().strip()
assert "{{SHA256SUMS}}" in notes
notes = notes.replace("{{SHA256SUMS}}", sums)
if sys.argv[3] == "1":
    notes = ("**This release carries the data archive only:** the PDFs could not be redrawn byte for byte "
             "where it was published. Regenerate them with `icm release verify --renders`.\n\n") + notes
open(sys.argv[4], "w").write(notes)' "$record/RELEASE_NOTES.md" "$packed/SHA256SUMS" "$data_only" "$notes"

echo "== create the release at $target"
assets=("$packed"/*.tar.gz "$packed/SHA256SUMS")
"$gh" release create "$name" "${assets[@]}" --target "$target" --title "$name" --notes-file "$notes"

echo "== download every asset back and check it"
"$gh" release download "$name" --dir "$work/$name-download"
(cd "$work/$name-download" && sha256sum -c SHA256SUMS)
echo "published $name"
