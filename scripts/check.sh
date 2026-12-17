#!/usr/bin/env bash
# Local verification: this repository does not use GitHub Actions. Run from the repository root
# in an environment with the extras installed:
#
#   pip install -e ".[dev,hub,render]" && python -m playwright install chromium   # dev pins ruff
#   apt-get install tesseract-ocr          # scanned image grades
#   ICM_MAILROOM_DOJO_SRC=<mailroom-dojo checkout at contract.MAILROOM_DOJO_COMMIT>  # dojo checks
#
# Without a dojo checkout (ICM_MAILROOM_DOJO_SRC, or ../mailroom-dojo) the dojo tests skip, so the
# check refuses to run rather than pass without them; ICM_SKIP_DOJO=1 runs it without them anyway.
#
# Each check generates a dataset twice and diffs the outputs (determinism), then audits it.
set -euo pipefail
out="${1:-out/check}"
rm -rf "$out"
mkdir -p "$out"

twice() {  # twice <name> <icm generate args...>
  local name=$1; shift
  icm generate "$@" --out "$out/$name-a" >/dev/null
  icm generate "$@" --out "$out/$name-b" >/dev/null
  diff -r "$out/$name-a" "$out/$name-b"
  icm audit "$out/$name-a"
}

echo "== lint (ruff, pinned in pyproject.toml's dev extra)"
want=$(grep -o 'ruff==[0-9.]*' pyproject.toml | cut -d= -f3)
have=$(ruff --version | cut -d' ' -f2)
[ "$have" = "$want" ] || { echo "ruff $have is installed; this check lints with ruff $want (pip install -e '.[dev]')"; exit 1; }
ruff check icm tests scripts

echo "== tests"
dojo="${ICM_MAILROOM_DOJO_SRC:-$(dirname "$PWD")/mailroom-dojo}"
if [ ! -f "$dojo/config/clients/mailroom-dataset/profile.yaml" ]; then
  if [ "${ICM_SKIP_DOJO:-}" = 1 ]; then
    echo "ICM_SKIP_DOJO=1: no mailroom-dojo checkout, its tests will skip"
  else
    echo "no mailroom-dojo checkout at $dojo: set ICM_MAILROOM_DOJO_SRC, or ICM_SKIP_DOJO=1 to skip its tests"
    exit 1
  fi
fi
pytest -rs

echo "== smoke set: deterministic, conforms, exports to the Hub layout"
twice smoke --config configs/smoke.yaml
icm export-hub "$out/smoke-a" --out "$out/hub-a" >/dev/null
icm export-hub "$out/smoke-b" --out "$out/hub-b" >/dev/null
diff -r "$out/hub-a" "$out/hub-b"

echo "== phase 3 set: every required coverage value, deterministic"
twice p3 --config configs/phase3.yaml
icm export-hub "$out/p3-a" --bundles --out "$out/p3-hub-packages" >/dev/null

echo "== text grades: deterministic, paired on the same claims, conform"
for grade in T1 T2 T3 T4; do
  twice "$grade" --config configs/smoke.yaml --text-grade "$grade"
  cmp "$out/smoke-a/claims.jsonl" "$out/$grade-a/claims.jsonl"
done

echo "== content noise, alone and under T3: deterministic, conforms"
twice content --config configs/smoke.yaml --content-noise-rate 0.4
twice content-t3 --config configs/smoke.yaml --content-noise-rate 0.4 --text-grade T3

echo "== claim-file defects (conflicting, stray, duplicate attachments): deterministic, conform"
twice filedefects --config configs/phase3.yaml --n-claims 80 --file-defect-rate 0.6

echo "== experiment sets (dev, calibration, held-out): deterministic, conform, export with the Hub, cover every line"
twice sets --config configs/splits.yaml
icm export-hub "$out/sets-a" --bundles --out "$out/sets-hub" >/dev/null
test -s "$out/sets-hub/splits/icm-v1/assignments.jsonl"
icm coverage "$out/sets-a" --floor 1 >/dev/null

echo "== the other bin (invoices, junk mail, hard positives, boundary pairs): deterministic, conform, primer"
twice otherbin --config configs/other-bin.yaml
icm export-hub "$out/otherbin-a" --out "$out/otherbin-hub" >/dev/null
icm primer "$out/otherbin-a" --out "$out/primer" >/dev/null
twice otherbin-t3 --config configs/other-bin.yaml --text-grade T3

echo "== typed correspondence (nine subclasses, threads): deterministic, conform, every subclass in every set"
twice corr --config configs/correspondence.yaml
icm export-hub "$out/corr-a" --out "$out/corr-hub" >/dev/null
icm coverage "$out/corr-a" --floor 3 --max-dominant 0.9 >/dev/null
twice corr-t3 --config configs/correspondence.yaml --text-grade T3

echo "== handwritten correspondence (lined paper, notecards, memo pads), born-digital and scanned: deterministic, conform"
twice hand --config configs/handwritten.yaml
twice hand-q3 --config configs/handwritten.yaml --correspondence 8 --image-grade Q3

echo "== the balance set (correspondence 30/40/40 per subclass, the other bin, defective claim files): deterministic, conform, floors met"
twice balance --config configs/mailroom-balance.yaml
icm coverage "$out/balance-a" --floor correspondence/dev=30 --floor correspondence/calibration=40 \
    --floor correspondence/heldout=40 --floor other=1 --max-dominant correspondence=0.9 >/dev/null
icm export-hub "$out/balance-a" --out "$out/balance-hub" >/dev/null

echo "== foreign documents in claim envelopes and panning seeds in threads, rendered: deterministic, conform"
twice foreign --config configs/foreign-panning.yaml
icm export-hub "$out/foreign-a" --out "$out/foreign-hub" >/dev/null
icm gallery "$out/foreign-a" --out "$out/foreign-gallery" >/dev/null

echo "== rendered samples: deterministic, conform, gallery builds"
twice samples --config configs/samples.yaml
icm gallery "$out/samples-a" --out "$out/gallery" --pdfs >/dev/null

echo "== paper submissions (fill noise), born-digital and scanned: deterministic, conform"
twice paper --config configs/smoke.yaml --n-claims 6 --renditions text,pdf,png --fill-noise-rate 0.8
twice paper-q3 --config configs/smoke.yaml --n-claims 3 --renditions text,pdf,png --fill-noise-rate 0.8 --image-grade Q3

echo "== scanned grades: deterministic, conform"
for grade in Q3 Q5; do
  twice "$grade" --config configs/smoke.yaml --n-claims 4 --renditions text,pdf,png --image-grade "$grade"
done

echo "== every subclass (six lines, two health forms, four CMS tables): deterministic, conform, covered, rendered"
twice subclasses --config configs/subclasses.yaml --n-claims 240
python - "$out/subclasses-pdf.yaml" <<'PY'  # the same lines, small: every line must still appear, no other axis is required
import sys, yaml
raw = yaml.safe_load(open("configs/subclasses.yaml"))
raw["require_coverage"] = {"subclass": raw["require_coverage"]["subclass"]}
open(sys.argv[1], "w").write(yaml.safe_dump(raw))
PY
twice subclasses-pdf --config "$out/subclasses-pdf.yaml" --n-claims 36 --renditions text,pdf

echo "== existing configs still write the base branch's bytes (phase 3, 120 claims; every file but manifest.json)"
python - "$out" <<'PY'
import hashlib, sys, tempfile, yaml
from pathlib import Path
from icm.config import GenConfig
from icm.export.mailroom import write_dataset
raw = yaml.safe_load(Path("configs/phase3.yaml").read_text())
raw.update(n_claims=120, renditions=["text"])
raw.pop("require_coverage", None)
seen = {}
with tempfile.TemporaryDirectory() as d:
    write_dataset(GenConfig.model_validate(raw), d)
    for p in sorted(Path(d).rglob("*")):
        if p.is_file() and p.name != "manifest.json":
            seen[f"phase3/{p.relative_to(d)}"] = hashlib.sha256(p.read_bytes()).hexdigest()
recorded = dict(line.split("  ", 1)[::-1] for line in Path("tests/data/phase3-120.sha256").read_text().splitlines())
if seen != recorded:
    sys.exit("phase3.yaml output differs from tests/data/phase3-120.sha256: " + ", ".join(sorted(k for k in seen.keys() | recorded.keys() if seen.get(k) != recorded.get(k))))
PY

echo "== releases: a small one builds and regenerates exactly; does this generator still reproduce each committed release?"
icm release build tests/data/release-smoke.yaml --out "$out/release-smoke" --allow-dirty >/dev/null
icm release verify "$out/release-smoke/release.json" >/dev/null
icm release verify "$out/release-smoke/release.json" --data "$out/release-smoke" >/dev/null
for rel in releases/*/release.json; do
  [ -e "$rel" ] || continue
  if icm release verify "$rel" >"$out/$(basename "$(dirname "$rel")").verify.json"; then
    echo "   $rel: the data regenerates exactly"
  else  # not a failure: a release is regenerated from its own commit, named in release.json
    echo "   $rel: this generator no longer reproduces its data (regenerate it from its commit; see the report in $out)"
  fi
done

echo "all checks passed"
