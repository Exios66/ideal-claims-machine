---
name: run-ideal-claims-machine
description: Run, build, test and screenshot ideal-claims-machine, the synthetic insurance claims generator. Use to generate a claim dataset, render claims as PDFs and page images (born-digital or scanned grades), export the Hugging Face Hub layout, build and screenshot the gallery, or check that a change keeps generation deterministic and audit-clean.
---

# Run ideal-claims-machine

A CLI (`icm`) that generates synthetic insurance claim files whose labels are correct by
construction. It writes text, PDFs and page images, exports the Hub layout that mailroom-dojo
imports, and builds a static HTML gallery. Everything here is driven headless by
`.claude/skills/run-ideal-claims-machine/driver.py`, which runs the real CLI, checks the
results and prints a JSON digest. Paths are relative to the repository root.

## Prerequisites

```bash
apt-get install -y tesseract-ocr        # only for scanned image grades Q2-Q5
```

Chromium for PDF and page rendering. This container already has it (`PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers`
is set, and the pinned `playwright==1.63.0` finds it there). On a machine without it, run
`.venv/bin/python -m playwright install chromium` (not run here).

## Setup

```bash
python3 -m venv .venv && .venv/bin/pip install -q -e ".[dev,hub,render]"
```

This takes about 13 seconds. The `hub` extra provides `export-hub` (pyarrow); `render` provides PDFs and page images.

## Run (agent path): the driver

```bash
.venv/bin/python .claude/skills/run-ideal-claims-machine/driver.py smoke
.venv/bin/python .claude/skills/run-ideal-claims-machine/driver.py render --grade Q3
.venv/bin/python .claude/skills/run-ideal-claims-machine/driver.py gallery --search CR26
```

| Command | What it does | Time here |
|:--|:--|:--|
| `smoke [--n-claims N]` | Generates `configs/smoke.yaml` twice and compares the trees byte for byte (`"deterministic": true`), audits it (`"0 finding(s)"`), and exports the Hub layout for documents and for packages | 2.5 s |
| `render [--grade Q1..Q5] [--n-claims N]` | 2 claims as text, PDF and PNG at that grade; prints `look_at`, the page images to open with the Read tool | Q1 3 s, Q3 34 s |
| `gallery [--search TEXT]` | Builds the gallery from the Q1 render, screenshots it, types into its search box (`#fQ`) and screenshots again; prints `#count` before and after (`2 of 2 matters` then `1 of 2 matters`) and any page error | 8 s (with the Q1 render it builds first when missing) |

Output goes to `out/run-skill/` (git ignores `out/`): `smoke-a/`, `hub/`, `hub-packages/`,
`render-Q3/pages/<document>/Q3/page-001.png`, `gallery/index.html`, `gallery.png`,
`gallery-search.png`. The exit code is 0 only when the digest says `"ok": true`.

## Direct invocation (for changes inside `icm/`)

```bash
.venv/bin/python - <<'EOF'
from icm.config import GenConfig, load_config
from icm.export.mailroom import write_dataset
from icm.audit.contract import audit
cfg = GenConfig.model_validate({**load_config("configs/smoke.yaml").model_dump(), "n_claims": 3})
m = write_dataset(cfg, "out/run-skill/direct")
print({k: v["rows"] for k, v in m["files"].items()}, "findings:", len(audit("out/run-skill/direct")))
EOF
```

Prints the row count of each file (17 documents, 3 packages and 6 bundle rows for 3 claims, with the claims, defects and forensic-triage files) and `findings: 0`.

## Run (human path)

```bash
.venv/bin/icm generate --config configs/smoke.yaml --out out/smoke
.venv/bin/icm audit out/smoke
```

`icm generate` takes `--n-claims`, `--seed`, `--renditions text,pdf,png`, `--text-grade T0..T4`
and `--image-grade Q1..Q5`; `icm export-hub <dataset> --out <dir> [--bundles]`; `icm gallery
<rendered dataset> --out <dir> --pdfs`. The gallery is a static page to open in a browser.
`icm coverage <dataset> [--baseline <dojo split assignments.jsonl>]` prints, as JSON, what a
dataset adds per class, subclass and set (on the smoke set: `"sets": ["unassigned:test",
"unassigned:train"]`, since no baseline split is given).

## Test

```bash
.venv/bin/python -m pytest -rs -p no:cacheprovider
```

This takes about 4 to 5 minutes. Without a mailroom-dojo checkout, 29 tests skip: the 28 contract
tests in `tests/test_mailroom_dojo.py` and one in `tests/test_scan_noise.py` (`284 passed, 29
skipped`). To run them,
check out mailroom-dojo at `icm/schema/contract.py`'s `MAILROOM_DOJO_COMMIT`, install its
packages into this venv and point the variable at it:

```bash
git -C <mailroom-dojo> worktree add --detach <dir> 159500eee3b6af0547606885411e9a5dd8a71678
.venv/bin/pip install -q -e <dir>/packages/common -e <dir>/packages/record -e <dir>/packages/labels -e <dir>/packages/dojo
ICM_MAILROOM_DOJO_SRC=<dir> .venv/bin/python -m pytest tests/test_mailroom_dojo.py -p no:cacheprovider
```

That run printed `28 passed in 18.82s`, and the whole suite with the variable set `313 passed`. The full local gate the repository uses instead of
CI is `scripts/check.sh`.

## Gotchas

- **Do not add `-q` to pytest.** `pyproject.toml` already sets `addopts = "-q"`; a second `-q`
  is `-qq`, which prints dots and no summary line, so the result is easy to misread.
- **Scanned grades fail without tesseract**, but only when OCR runs. `icm generate
  --image-grade Q3` raises `RuntimeError: scanned image grades need the tesseract binary`, and
  `| tail` in a pipeline hides the non-zero exit. The driver refuses Q2-Q5 up front when
  `tesseract` is not on the PATH.
- **The contract tests skip silently** unless `ICM_MAILROOM_DOJO_SRC` points at a mailroom-dojo
  checkout at the pinned commit with its packages installed. A checkout at another commit can
  fail on schema drift that is not a bug here.
- **Determinism is part of the contract.** The same config gives the same bytes, so `smoke`
  failing with `differing_paths` means a change made output depend on something other than
  the seed. Comparing two different outputs (smoke vs a render) reports 15 differing paths,
  so the comparison does see differences.
- **Page images are sized for print** (1700 by 2201 px at Q3). Open one with the Read tool to
  look at it rather than printing it.
- **`out/` is ignored by git**, so nothing the driver writes can be committed by accident.

## Troubleshooting

| Symptom | Fix |
|:--|:--|
| `RuntimeError: scanned image grades need the tesseract binary (apt install tesseract-ocr)` | `apt-get install -y tesseract-ocr` (installed tesseract 5.3.4 here) |
| `.venv/bin/icm: No such file or directory` | Run the setup line; the driver prints the same hint |
| pytest output is a row of dots with no `passed` line | Drop your extra `-q` (see Gotchas) |
| 28 tests skipped in `test_mailroom_dojo.py` | Set `ICM_MAILROOM_DOJO_SRC` as in Test |
