# ideal-claims-machine

Generates synthetic insurance claim documents whose labels are correct by construction, in
the mailroom-dataset row format, so they can be scored by the mailroom's own scorer without
any annotation.

Each claim starts as a *world* (policy, parties, loss, line items, attachments). Rules
decide its outcome. Documents are rendered as views of that world, and each label is
recorded by the same call that writes the value onto the page.

The full design and build plan is in
[`docs/superpowers/specs/2026-12-03-claims-generation-suite-design.md`](docs/superpowers/specs/2026-12-03-claims-generation-suite-design.md).

## Status

Phases 0–2 of the plan are built, and phase 3 is built except the health lines:

| Built | Not yet built |
|---|---|
| Seeded, reproducible generation and a CLI | Health lines and their standard forms (phase 6) |
| The mailroom's 17-field claim schema, checked against mailroom-dojo | Noise and quality grades, OCR text (phase 4) |
| Claim worlds for auto, property, liability, workers' comp, life and travel | The full attachment library and cross-document defects (phase 5) |
| Rule engine with reason codes, checked by an independent re-derivation | The Hugging Face release and the mailroom-dojo module |
| 11 registered defect kinds, each producing a known outcome | |
| Claim files: claim form, attachments, adjuster's report, letters | |
| Every document as text, PDF and page images, labelled by construction | |
| Coverage per axis, with required values that fail a run when empty | |
| Export in the mailroom row format and the Hub layout, plus an audit | |

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/icm generate --config configs/smoke.yaml --out out/smoke
.venv/bin/icm audit out/smoke
.venv/bin/python -m pytest
```

`icm generate` takes `--n-claims` and `--seed` to override the config. The same config
always produces the same bytes, and claim number 17 is the same claim in a run of 20 or
20,000.

## What a dataset contains

| File | Contents |
|---|---|
| `default.jsonl` | `filename`, `doc_text`, `prompt`, `metadata`: what a pipeline is given |
| `ground_truth.jsonl` | Class, subclass, `gt_fields` with presence codes, identity hashes, evaluation contract, claim-file grouping |
| `extended.jsonl` | Per field: value, extractability status and the character spans where it is printed |
| `claims.jsonl` | The full claim world and the rule decision with its check trace |
| `defects.jsonl` | Every injected defect and the outcome it must produce |
| `manifest.json` | Config, versions, file hashes, split counts, label completeness, coverage per axis |
| `renditions.jsonl`, `pdf/`, `pages/` | With `renditions: [text, pdf, png]`: each document's PDF and page images, with hashes |
| `bundles_default.jsonl`, `bundles_ground_truth.jsonl`, `bundles.jsonl`, `claim_files/` | Claim packages: all of a claim's documents as one input (below) |

## Claim files

Each claim is a file of related documents sharing a `matter_id`, in the order they arrive:

| Document | `group_role` | `intent` |
|---|---|---|
| Cover letter from the claimant (half of claims) | `cover_letter` | `claim_filing` |
| Notice of loss; employer's first report of injury (workers' comp); claimant's statement (life) | `claim_form` | `claim_filing` |
| Police report, itemised medical bill, repair or contractor estimate, receipts, when the claim calls for them and they were received | the attachment kind | `other` |
| Adjuster's report, on most claims that reached the amount review | `adjuster_report` | `loss_report` |
| Reservation of rights, on claims held for investigation | `reservation_of_rights` | `coverage_determination` |
| Determination letter | `determination_letter` | `coverage_determination` |

Every document is labelled with only what it prints. An attachment never labels the policy
number or an amount claimed (an estimate states costs, not a claim); only letters label a
determination. Documents that speak for the claim value all seven core v4 fields.

### Claim packages

A claim also arrives as a package: several forms in one envelope, upload or PDF. Each claim is
written twice more, as packages a pipeline reads at once:

| Package | Holds | `intent` |
|---|---|---|
| `claim_submission` | what the claimant sends: cover letter, claim form, attachments received | `claim_filing` |
| `claim_file` | the whole file, carrier documents included | `coverage_determination` |

- **Text:** a package's `doc_text` is the full text of every document in it, in arrival order,
  separated by a page break (`\f`).
- **Labels:** its 17 labels are the claim's fields as the package states them, merged from its
  documents. The claim's fields come from the first document that states them; the determination
  and reasons are the latest; lists are unioned. Every value is printed verbatim in the package
  text, at the span its label records.
- **Files:** `bundles_default.jsonl` and `bundles_ground_truth.jsonl` hold the packages in the
  mailroom row format. `bundles.jsonl` records each document's offsets and pages. With PDFs,
  `claim_files/<package>.pdf` is the documents' PDFs in order.
- **Hub:** `icm export-hub --bundles` writes the packages as their own Hub layout for dojo.
- **Config:** `bundles: [claim_submission, claim_file]` is the default; `[]` turns packages off.

A claim's documents and packages all sit in one split. The mailroom rule
(`md5(filename) % 10`) still decides each file's split, and filenames carry a short suffix where
needed so that every file of a matter lands in the matter's split. A package repeats its
documents' text, so a claim split across train and test would leak.

## Renditions and the gallery

With the `render` extra (`pip install -e ".[render]"`, then `playwright install chromium`),
`renditions: [text, pdf, png]` renders each document from the same layout as its text: the PDF
states exactly the words of `doc_text`, in order, and every page carries a "synthetic test
document" margin band drawn as an image, never as text. `icm gallery <dataset> --out <dir>`
builds a browsable view of the claim files beside their routing and labels (`--pdfs` adds the
PDFs and a contact sheet).

## Config

```yaml
dataset_name: ideal-claims-smoke
seed: 20261203
as_of_date: 2026-12-01
n_claims: 60
lob_weights: {auto: 1, property: 1, liability: 1}
defect_rate: 0.6          # share of claims given one defect
defect_weights: {}        # e.g. {late_notice: 3, over_limit: 1}; empty = all kinds equally
renditions: [text]        # add pdf and png for rendered documents
require_coverage: {}      # e.g. {intent: [loss_report], line: [life]}; the run fails if one is missing
```

Lines: `auto`, `property`, `liability`, `workers_comp`, `life`, `travel` (`claim_type` `other`).
Coverage axes for `require_coverage`: `line`, `claim_type`, `subclass`,
`coverage_determination`, `intent`, `group_role`, `doc_kind`, `defect`. `configs/phase3.yaml`
requires every line, determination, intent and document role.

Defect kinds: `loss_before_inception`, `loss_after_expiration`,
`policy_cancelled_before_loss`, `duplicate_claim`, `excluded_peril`, `late_notice`,
`below_deductible` (denied); `over_limit`, `item_not_covered` (partial);
`missing_required_document`, `fraud_indicators` (pending).

## Tests

`pytest` covers world invariants and each defect breaking exactly its rule on every line,
agreement of the two derivations over 10,000 claims, byte-for-byte determinism, the export
contract, the packet planner's rules and the labels on every document kind, coverage, and (with
the `render` extra) the PDF and page-image renditions.

### Checked against mailroom-dojo

`Exios66/mailroom-dojo` is the source of truth for the schema and the scoring (its ADR-0009);
`llm-dojo-scoring` is superseded and no longer used here. `icm/schema/contract.py` pins the
dojo commit the contract was read from, and `tests/test_mailroom_dojo.py` checks it:

- field types, label vocabularies, subclass tokens and the CMS source tables equal the
  `insurance_claim` class of dojo's mailroom-dataset scoring profile;
- the seven `insurance_claim/core@v4` fields are the ones every claim form and letter must
  value (`icm audit` enforces it on every row);
- the ground truth fed back as a prediction scores 1.0 under dojo's own scorer, on the
  profile and on the core v4 schema, with every value found in the text;
- `icm export-hub` output imports through dojo's Hub importer with no row refused, no label
  left unlabelled and every text verified.

To run it, clone mailroom-dojo at the pinned commit, install its packages, and point
`ICM_MAILROOM_DOJO_SRC` at the checkout (the tests skip otherwise):

```bash
pip install -e ".[dev,hub]" -e "$DOJO/packages/common" -e "$DOJO/packages/dojo" -e "$DOJO/packages/record" -e "$DOJO/packages/labels"
```

```bash
ICM_MAILROOM_DOJO_SRC="$DOJO" pytest -rs tests/test_mailroom_dojo.py
```

### Hub layout for dojo

`icm export-hub <dataset> --out <dir>` writes a dataset that passes `icm audit` in the
layout dojo's Hub importer reads: `manifest.txt` with a `sha256 :` block and
`parquet/{default,ground_truth}/{train,test}/` shards (needs the `hub` extra). What dojo
must still add before it scores these rows by subclass is listed in
`docs/handoff/mailroom-dojo-requirements.md`.

## Synthetic data

Every person, company, policy and identifier is invented. Phone numbers use the reserved
`555-01xx` range and e-mail addresses use `example.com`.
