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

Phases 0–2 of the plan are built:

| Built | Not yet built |
|---|---|
| Seeded, reproducible generation and a CLI | PDF and page-image rendering (phase 3) |
| The mailroom's 17-field claim schema, validated on export | Attachments as documents of their own (phases 3 and 5) |
| Claim world for auto, property and liability | Workers' comp, life and health lines |
| Rule engine with reason codes, checked by an independent re-derivation | Noise and quality grades (phase 4) |
| 11 registered defect kinds, each producing a known outcome | Standard form layouts (phase 6) |
| Two clean-text documents per claim: notice of loss, determination letter | The Hugging Face release and the mailroom-dojo module |
| Export in the mailroom row format, plus an audit of the written files | |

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
| `manifest.json` | Config, versions, file hashes, split counts, coverage matrix |

## Config

```yaml
dataset_name: ideal-claims-smoke
seed: 20261203
as_of_date: 2026-12-01
n_claims: 60
lob_weights: {auto: 1, property: 1, liability: 1}
defect_rate: 0.6          # share of claims given one defect
defect_weights: {}        # e.g. {late_notice: 3, over_limit: 1}; empty = all kinds equally
```

Defect kinds: `loss_before_inception`, `loss_after_expiration`,
`policy_cancelled_before_loss`, `duplicate_claim`, `excluded_peril`, `late_notice`,
`below_deductible` (denied); `over_limit`, `item_not_covered` (partial);
`missing_required_document`, `fraud_indicators` (pending).

## Tests

`pytest` covers world invariants, each defect breaking exactly its rule, agreement of the
two derivations over 10,000 claims, byte-for-byte determinism, and the export contract.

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
