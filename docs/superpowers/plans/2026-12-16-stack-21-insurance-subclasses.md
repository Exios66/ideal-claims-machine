# Stack 21: insurance claim subclasses — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate and label insurance claims for every subclass, so each row's `expected_subclass` names a real claim type. That means:
- the six subclasses in the mailroom dataset: `auto`, `property`, and the four CMS Medicare tables `carrier`, `inpatient`, `outpatient` and `pde`;
- the six gap-fill subclasses: the four lines already built (`liability`, `workers_comp`, `life`, `travel`) and two new health claim forms (`health_professional`, `health_institutional`).

**Architecture:** A subclass is a line of business in `icm.world.reference.LINES`, and `contract.SUBCLASS_BY_LINE` maps every line to its subclass token.
- **Health claims.** The two commercial health lines are ordinary claim files. They have invented carriers, rules, defects and packages, and each has its own claim form on our own layout.
- **Medicare records.** The four Medicare lines are a different kind of matter. Each claim is one CMS Medicare record and nothing else: a Medicare Summary Notice or a Part D pharmacy statement. It is always approved, has no defects and ships in no package. It is labelled the way the dataset's CMS rows are labelled, so that dojo scores it with its `cms_desynpuf` variant.

The audit stops refusing CMS tokens and instead checks the variant's rules.

**Tech Stack:** Python 3.11+, pydantic 2, pytest, ruff 0.16.9 (pinned); Playwright/Chromium and pypdf (render extra); pyarrow (Hub export); a mailroom-dojo checkout via `ICM_MAILROOM_DOJO_SRC`.

**Spec:** `docs/superpowers/specs/2026-12-03-claims-generation-suite-design.md`, at these places:
- section 3, the subclass list and the coverage table ("health 600 … Medicare-style EOB text rows (600)");
- section 6, the health row of the template table;
- section 7, the `claim_type` and `intent` axes;
- section 12, safety;
- section 13, phases 3 and 6.

The CMS contract is read from mailroom-dojo at the commit pinned in `icm/schema/contract.py`:
- `scoring.yaml`, class `insurance_claim`, the variant `cms_desynpuf`;
- `extraction-schema/insurance_claim/{carrier,inpatient,outpatient,pde}.v4.yaml`, family `medicare`;
- `packages/dojo/src/mailroom_dojo/field_scoring/plugins/cms_identifiers.py`, the `cms_doc_ref` scorer;
- the dataset's 600 CMS rows in `labels/hub-ccd040f6/documents.jsonl`, for value formats.

**Stack:** the branch is `claude/icm-21-insurance-subclasses`, based on `claude/icm-20-topic-sentiment` (stack 20). It is written against the stack as of PR 21 (`claude/icm-19-dataset-release`). The class registry is `icm/classes/registry.py`. `INSURANCE_CLAIM.emitted` is derived from `contract.SUBCLASS_BY_LINE`, so the new subclasses reach the registry, `icm coverage` and the floors with no registry edit. Update only the registry comment that says CMS and health are not emitted. The stack also has dev, calibration and held-out sets (`icm/splits.py`), DFE rows and archive packages (`icm/export/dfe.py`), foreign documents in claim envelopes, document roles (`icm/classes/roles.py`), and `settle(claim)` in the sampler. Each task below says how it meets these.

## Global Constraints

- No GitHub Actions. Verify locally with `scripts/check.sh`, which lints first with the pinned ruff, then the full suite with `ICM_MAILROOM_DOJO_SRC=/home/user/exios66/mailroom-dojo`, from `.venv`.
- Deterministic bytes per config: the same config writes the same files.
- An existing config writes byte-identical outputs, except `manifest.json`, whose coverage axes list the new values. That means every file in `configs/` and every test dataset built from `tests/conftest.py`'s `LOBS`. The dojo tests' `ALL_LINES` is derived from `SUBCLASS_BY_LINE`, so it widens to all 12 lines on purpose. A new line never shifts a draw for an old one. `tests/conftest.py`'s `LOBS` becomes the explicit tuple of the six lines built today, not `tuple(LINES)`, so existing test datasets keep their lines. New tests opt in to new lines by name.
- Every populated `id`/`name`/`date` label is verbatim in `doc_text`, and every `money` label is printed as `$1,234.56`.
- The ground truth fed back scores 1.0 under dojo's scorer, with verified precision 1.0, for every subclass. CMS rows are scored with their own subclass, so dojo applies `cms_desynpuf`.
- `icm audit` reports 0 findings, and dojo's Hub importer accepts every row (`unparseable_gt_fields == []`, every text verified).
- **No session links anywhere** (the repo rule in PR 18's `CLAUDE.md`): no claude.ai session, share or chat link, no `session_…` id and no `Claude-Session` trailer in commits, PR text or files. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` only. No model identifiers in the repository.
- Push after every task, as a stacked draft PR.

## Decisions (the executor cannot make these alone)

| Question | Decision |
|---|---|
| CMS identity (owner's decision, 2026-12-11) | **Match the dataset exactly.** Use insurer `CMS Medicare`; the wording "Medicare Summary Notice", "Part A", "Part B" and "Medicare Part D"; `claim_type` `health`; `intent` `claim_data_record`; `coverage_determination` `approved`. `adjuster` and `denial_reasons` are `schema_documented_absence`. This overrides spec section 12's invented-names rule for these four subclasses only. Task 5 amends section 12 to say so. |
| What stays synthetic on CMS rows | The people, identifiers and amounts stay synthetic. Names come from our name lists. NPIs are 10 digits that **fail** the NPI Luhn check, so they can never be a real provider. NDCs use labeler segment `00000`, which is never assigned. The document layout is our own: it does not reproduce the government MSN form, only the facts the dataset's rows label. PDFs and page images keep the mandatory synthetic margin band. |
| Line keys | `health_professional` and `health_institutional` are lines with their own subclass. The CMS lines are `medicare_carrier`, `medicare_inpatient`, `medicare_outpatient` and `medicare_pde`. Their line keys never equal their subclass, because "carrier" already means the insurance company in `Policy.carrier`. `Line.cms_table: str = ""` names the table, and is empty on every other line. |
| Subclass map | `SUBCLASS_BY_LINE`: the 6 lines built today map to themselves; `health_professional` and `health_institutional` map to themselves; `medicare_carrier` → `carrier`, `medicare_inpatient` → `inpatient`, `medicare_outpatient` → `outpatient`, `medicare_pde` → `pde`. `NEW_SUBCLASSES` keeps its six tokens. |
| Choosing a line | Use `lob_weights`, as today. Its keys may now name any line in `LINES`. No new config key. |
| CMS value formats (copied from the dataset rows) | `claim_number`: 15 digits, starting `887` (carrier), `196` (inpatient), `542` (outpatient) or `233` (pde). The other 12 digits are `(index * 7919) % MAX_CLAIMS`, zero-padded, so numbers never collide. `policy_number`: 16 uppercase hex digits (the beneficiary id). `insured_party`: `LAST, FIRST` in capitals, e.g. `GONZALEZ, STEVEN`. Every date, including the through-date and the discharge date, falls between 2008-01-01 and 2009-12-31, whatever `as_of_date` is. Amounts are whole tens of dollars. Per document, `claimed_amount` is the total Medicare paid. |
| CMS documents | `carrier` → Medicare Summary Notice, Part B, physician/supplier services. `outpatient` → Medicare Summary Notice, Part B, outpatient facility. `inpatient` → Medicare Summary Notice, Part A, inpatient stay. `pde` → Medicare Part D pharmacy statement. `doc_kind`: `medicare_summary_notice` (the first three) or `part_d_statement`. `group_role` is `claim_record`, which is added to `CLAIM_LEVEL_ROLES`, so the audit requires all 7 core fields. |
| CMS `damages_description` | One template per table, character for character (see Task 3). |
| CMS `supporting_documents` | The `cms_doc_ref` item shapes, in this order. `carrier`: `provider NPI {npi}`, `HCPCS detail ({n} codes)`. `outpatient`: `facility provider {id}`, `provider NPI {npi}`, `HCPCS detail ({n} codes)`. `inpatient`: `facility provider {id}`, then `provider NPI {npi}` once or twice (attending, then operating). `pde`: `NDC {ndc}`. `{id}` is 6 characters: two digits, two digits, two capital letters (e.g. `3301BB`). |
| CMS `keywords`, `subject_matter` | Fixed recipes per table (Task 3). Every keyword is printed verbatim. There are never more than 8. |
| CMS `date_of_loss` / `date_filed` | Service from-date and through-date. For inpatient, the admission and discharge dates. For pde, both are the fill date. |
| CMS `claim_checklist` | `schema_documented_absence`. The dataset's CMS rows carry no checklist. |
| CMS matter shape | One document: no cover letter, adjuster report or determination letter, and no packages (`claim_submission` or `claim_file`). No defects, file defects, content noise or fill noise. Text grades and scan grades apply as usual. |
| Medical code sets | Real public code sets, used as values only: ICD-9-CM without the dot (CMS rows), ICD-10-CM (commercial health), HCPCS/CPT code numbers, MS-DRG numbers and NDC format. The printed service descriptions are our own short wording, never CPT descriptors. |
| Commercial health | Invented carriers (`ref.CARRIERS`) on normal policy rules. `claim_type` `health`, `intent` `claim_filing` on the form. Base documents: `("claim_form", "medical_bill")` for both lines. Optional document: `physician_report` at 0.3. |

## Review Focus

1. **Existing configs must not move.** Adding lines to `LINES`, adding `cms_table` and adding details can shift draws. Every byte of the `configs/phase3.yaml` and `samples.yaml` outputs must equal the base branch's. The test goes in Task 1; the full diff is in Task 5's `check.sh` stage.
2. **Defects on a CMS line.** `defect_rate > 0` with a CMS line in `lob_weights` must neither raise "none of the selected defect kinds applies" nor skip the defect draw that keeps later indices aligned. CMS claims get no defect, and the run's other claims are unchanged. The test goes in Task 3.
3. **CMS rows under text and scan noise.** At T4 a core field may become unreadable. The row must route to review with `reporting_incomplete`, as other claims do. `adjuster` and `denial_reasons` must stay `schema_documented_absence` and never become `pending_annotation`, because dojo's variant documents them as absent. The test goes in Task 4.
4. **Packages with a CMS matter.** A claim file that is one record must produce no package rows. Packages of the other matters in the same run are unchanged. The test goes in Task 4.
5. **Commercial health defects.** Every defect kind in `defects.REGISTRY` that applies to a health claim must derive its expected outcome. This includes `excluded_peril`, which swaps in a health exclusion and keeps the optional documents that are still valid. The test goes in Task 2.

---

### Task 1: The subclass registry and the medical reference

**Files:**
- Modify: `icm/schema/contract.py` (`SUBCLASS_BY_LINE`, `CMS_INSURER`, the docstrings that say CMS is never emitted)
- Modify: `icm/world/reference.py` (`Line.cms_table`, the six new `Line`s, `LINES`, `CLAIM_FILE_LINES`, `MEDICAL_ITEMS`, `OPTIONAL_DOCUMENTS`)
- Create: `icm/world/medical.py` (code sets and identifier makers)
- Modify: `icm/config.py` (nothing to change if the `lob_weights` validator reads `LINES`; confirm)
- Modify: `icm/classes/roles.py`: `ADDITIONS["insurance_claim"]["claim_level"]` gains `claim_record`. The `test_document_roles.py` additions test then lists it.
- Modify: `icm/classes/registry.py` (only the `emitted` comment)
- Modify: `tests/conftest.py` (`LOBS` explicit, as in Global Constraints)
- Test: `tests/test_subclasses.py` (new)

**Interfaces:**
- Produces:
  - In `contract`:
    - `CMS_INSURER = "CMS Medicare"`;
    - `SUBCLASS_BY_LINE` with the 12 entries in Decisions;
    - `subclass_for(line) -> str` (unchanged signature; it now returns CMS tokens for the Medicare lines);
    - `CLAIM_LEVEL_ROLES` gains `"claim_record"`.
  - In `reference`:
    - `Line.cms_table: str = ""`;
    - the lines `HEALTH_PROFESSIONAL`, `HEALTH_INSTITUTIONAL`, `MEDICARE_CARRIER`, `MEDICARE_INPATIENT`, `MEDICARE_OUTPATIENT` and `MEDICARE_PDE`;
    - `LINES` holds all 12, with the six existing lines first and in their current order;
    - `CLAIM_FILE_LINES: tuple[str, ...]`, the keys whose `cms_table` is empty.
  - In `medical`:
    - `ICD9: tuple[str, ...]` (≥ 30 codes, dotless, e.g. `"42830"`, `"3882"`, `"E9323"`, `"V5869"`);
    - `ICD10: tuple[str, ...]` (≥ 20, dotted, e.g. `"E11.9"`, `"I10"`);
    - `HCPCS: tuple[tuple[str, str], ...]` (code, our own short description; ≥ 25, including `"99213"`, `"99214"`, `"85025"`, `"93005"` and `"J2405"`);
    - `MS_DRG: tuple[str, ...]` (≥ 15, e.g. `"261"`, `"291"`, `"871"`);
    - `DRUGS: tuple[str, ...]` (invented product names);
    - `def npi(rng: random.Random) -> str`: 10 digits that fail the Luhn check with prefix `80840`;
    - `def npi_is_valid(npi: str) -> bool`: the Luhn check;
    - `def ndc(rng: random.Random) -> str`: 11 digits, labeler `00000`;
    - `def facility_id(rng: random.Random) -> str`: matches `^\d{4}[A-Z]{2}$`;
    - `def beneficiary_id(rng: random.Random) -> str`: 16 uppercase hex digits.

The health `Line`s carry their values in `reference.py` (amounts in dollars):

- `HEALTH_PROFESSIONAL`:
  - code `HP`; title "Group Health - Professional Services";
  - coverage `GHP`, "Group Health Plan - Professional Services";
  - limits (25000, 50000, 100000); deductibles (250, 500, 1000); notice 365 days; first-party.
  - Covered perils:
    - `office_visit`: items "Office visit" 150–400, "Laboratory panel" 80–600, "Diagnostic imaging" 300–2500;
    - `specialist_procedure`: items "Specialist consultation" 250–700, "Minor procedure" 400–3000, "Laboratory panel" 80–600.
  - Excluded perils:
    - `cosmetic_procedure`;
    - `experimental_treatment`.
- `HEALTH_INSTITUTIONAL`:
  - code `HI`; title "Group Health - Hospital Services";
  - coverage `GHI`, "Group Health Plan - Hospital Services";
  - limits (250000, 500000, 1000000); deductibles (1000, 2500, 5000); notice 365 days.
  - Covered perils:
    - `inpatient_admission`: items "Room and board" 3000–18000, "Pharmacy" 300–4000, "Laboratory" 200–3000, "Operating room services" 4000–25000;
    - `outpatient_surgery`: items "Outpatient surgery facility fee" 2500–15000, "Anesthesia" 600–3000, "Recovery room" 400–2500.
  - Excluded perils:
    - `cosmetic_surgery`;
    - `experimental_treatment`.

Each peril has two of our own descriptions. Every item description joins `MEDICAL_ITEMS`, so the medical bill itemises them. Both lines have `claim_type="health"` and `base_documents=("claim_form", "medical_bill")`. `OPTIONAL_DOCUMENTS` gives both `physician_report` at 0.3.

The Medicare `Line`s:
- titles "Medicare Part B - Physician/Supplier", "Medicare Part A - Inpatient", "Medicare Part B - Outpatient" and "Medicare Part D - Prescription Drug";
- `claim_type="health"`, deductibles `(0,)`, limits `(1000000,)`, notice 365 days;
- `base_documents=()`, one covered peril named after the table, no excluded perils;
- `cms_table` set to the table.

- [ ] **Step 1: Write the failing tests**

```python
def test_every_line_has_a_subclass():
    assert set(contract.SUBCLASS_BY_LINE) == set(ref.LINES)
    assert {contract.subclass_for(k) for k in ref.LINES} == set(contract.KNOWN_SUBCLASSES) | set(contract.NEW_SUBCLASSES)

def test_cms_lines_map_to_their_source_table():
    for key, line in ref.LINES.items():
        assert (contract.subclass_for(key) in contract.CMS_SOURCE_TABLES) == bool(line.cms_table)
        if line.cms_table:
            assert contract.subclass_for(key) == line.cms_table and line.claim_type == "health"
    assert set(ref.CLAIM_FILE_LINES) == {k for k, l in ref.LINES.items() if not l.cms_table}

def test_existing_lines_keep_their_order():
    assert list(ref.LINES)[:6] == ["auto", "property", "liability", "workers_comp", "life", "travel"]

@pytest.mark.parametrize("seed", range(200))
def test_npis_can_never_be_real(seed):
    n = medical.npi(random.Random(seed))
    assert re.fullmatch(r"\d{10}", n) and not medical.npi_is_valid(n)

def test_npi_luhn_check_knows_a_valid_number():
    assert medical.npi_is_valid("1234567893")  # CMS's published example

def test_identifier_shapes():
    r = random.Random(1)
    assert re.fullmatch(r"00000\d{6}", medical.ndc(r))
    assert re.fullmatch(r"\d{4}[A-Z]{2}", medical.facility_id(r))
    assert re.fullmatch(r"[0-9A-F]{16}", medical.beneficiary_id(r))

def test_existing_configs_are_unchanged(tmp_path):
    # write_dataset(GenConfig.load("configs/samples.yaml") with n_claims=40) on this branch;
    # compare every file but manifest.json with tests/data/samples40.sha256 (sha256 per file, recorded
    # on the base branch in this step, before any other change in this task)
```

- [ ] **Step 2: Record the fixture, then run the tests and confirm they fail**

Record `tests/data/samples40.sha256` on the base branch first.

Run: `pytest tests/test_subclasses.py -v`.

Expected: FAIL, because `medical` does not exist and `SUBCLASS_BY_LINE` has 6 entries.

- [ ] **Step 3: Implement**

Implement the contract, reference and medical changes above. Any line-specific draw in `sample_details` goes inside its own `elif lob == ...` branch, so the existing lines draw exactly as before.

- [ ] **Step 4: Run the tests and confirm they pass**

Run `pytest tests/test_subclasses.py tests/test_world_and_rules.py tests/test_mailroom_dojo.py -v`. Expected: PASS.

Some existing tests iterate over `LINES` and assume a claim file: a claim form, a determination letter, defects. Switch those to `CLAIM_FILE_LINES`. Do not weaken them.

- [ ] **Step 5: Commit and push**

Message: `Subclasses: one line per subclass, medical code sets`.

---

### Task 2: Commercial health claims and their forms

**Files:**
- Modify: `icm/world/sampler.py` (`sample_details`: health details)
- Modify: `icm/templates/forms.py` (two claim forms)
- Modify: `icm/packet/plan.py` (`CLAIM_FORMS`)
- Modify: `icm/scenarios/defects.py` (only where a defect assumes a non-health line)
- Test: `tests/test_health_claims.py` (new)

**Interfaces:**
- Consumes: Task 1's lines and `medical`.
- Produces:
  - In `sample_details`, for the health lines:
    - `rendering_npi` (from `medical.npi`) and `diagnosis_codes` (1–4 ICD-10 codes, comma-joined);
    - `service_codes`, comma-joined HCPCS codes, one per line item in item order;
    - for institutional claims, also `attending_npi`, `admission` and `discharge` (ISO dates: admission = `date_of_loss`, discharge 0–9 days later and never after `date_filed`), plus `facility`, taken from `ref.MEDICAL_PROVIDERS`.
  - `forms.health_professional_claim(claim) -> tuple[Doc, DocumentLabel]`:
    - `doc_kind` `health_professional_claim`, role `claim_form`;
    - title "Professional Health Claim";
    - prints the insurer, member ID (`policy_number`), claim number, patient (`insured_party`) and first date of service (`date_of_loss`);
    - then the diagnosis codes, a service-line table (date, code, our description, charge), the rendering provider with NPI, the total charge (`claimed_amount`), the date signed (`date_filed`) and the documents submitted.
  - `forms.health_institutional_claim(claim)`:
    - `doc_kind` `health_institutional_claim`; title "Institutional Health Claim";
    - the same core fields, plus the facility, admission and discharge dates, the attending NPI, the principal diagnosis and revenue lines.
  - Both forms label `intent="claim_filing"` and `claim_type="health"`, with a `subject_matter` and `keywords` (≤ 8, verbatim) built like `core.loss_notice`.
  - `plan.CLAIM_FORMS` gains both forms.

- [ ] **Step 1: Write the failing tests**

```python
HEALTH = ("health_professional", "health_institutional")

@pytest.mark.parametrize("lob", HEALTH)
def test_clean_health_claims_are_approved(lob):
    for i in range(60):
        claim = sample_claim(random.Random(i), i, lob, date(2026, 12, 1))
        assert decide(claim).determination == "approved"

@pytest.mark.parametrize("lob", HEALTH)
def test_every_applicable_defect_derives_its_outcome(lob):
    # for each kind in defects.applicable(claim) over 40 claims: inject, decide, reasons == [expected_reason]

@pytest.mark.parametrize("lob", HEALTH)
def test_health_claim_form_states_the_core_verbatim(lob):
    # generate_claim on a lob-only config; the claim_form document has doc_kind f"{lob}_claim";
    # all 7 CORE_FIELDS populated; id/name/date values in doc_text; claimed_amount printed as money;
    # every service code in claim.details["service_codes"] is printed; claim_type == "health"

def test_health_npis_are_never_real():
    # every rendering_npi / attending_npi over 60 claims fails medical.npi_is_valid

def test_institutional_stay_is_inside_the_claim_dates():
    # admission == date_of_loss <= discharge <= date_filed

@pytest.mark.parametrize("lob", HEALTH)
def test_health_files_render_to_pdf(lob, tmp_path):
    # pytest.importorskip playwright; write_dataset(n_claims=4, lob_weights={lob: 1}, renditions=[text, pdf]); every PDF opens
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `pytest tests/test_health_claims.py -v`.

Expected: FAIL. The forms do not exist, and the claim form falls back to `loss_notice`.

- [ ] **Step 3: Implement the details, both forms and the `CLAIM_FORMS` entries**

Pick each service code with `rng.choice(medical.HCPCS)`, independently per item. The form prints our description beside each code.

- [ ] **Step 4: Run the tests and confirm they pass**

Run `pytest tests/test_health_claims.py tests/test_claim_files.py tests/test_attachment_library.py -v`. Expected: PASS.

- [ ] **Step 5: Look at the rendered forms**

Render one PDF of each form and look at it. Check that the layout is our own (spec section 6, mode 3) and readable, and that it has the synthetic band.

- [ ] **Step 6: Commit and push**

Message: `Health: professional and institutional claim files`.

---

### Task 3: CMS Medicare records

**Files:**
- Create: `icm/world/cms.py`
- Create: `icm/templates/cms.py`
- Modify: `icm/world/sampler.py` (`sample_claim` delegates to `cms.sample_cms_claim` when `line.cms_table`)
- Modify: `icm/packet/plan.py` (a CMS claim's file is its record alone)
- Modify: `icm/generate.py` (no defect or file defect on a CMS claim; the plan draws are still made)
- Modify: `icm/scenarios/defects.py` (`applicable` returns `[]` on a CMS claim)
- Modify: wherever the foreign-document draw is made (`foreign_document_rate`): a CMS matter gets no foreign document, but its draw is still made so later claims keep theirs
- Modify: `icm/world/sampler.py` `settle`: confirm it is a no-op on a CMS claim, whose details lack the keys it settles, and add an early return for `cms_table` lines so it stays one
- Test: `tests/test_cms_records.py` (new)

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `cms.sample_cms_claim(rng, index, line: ref.Line) -> Claim`. It needs no `as_of`: CMS dates are 2008–2009. The fields:
    - insured and claimant: one `Party` whose name is `LAST, FIRST` in capitals; address, phone and email synthetic as usual;
    - `policy.carrier` `CMS Medicare`; `policy.number` from `medical.beneficiary_id`;
    - effective date 1 January of the service year; expiration 31 December of the year after; `agency` `"Medicare"`;
    - `adjuster=""` (labelled absent) and `prior_claims_12m=0`;
    - one `LineItem` per paid service line (whole tens);
    - `attachments=[]`;
    - `details` with the table's codes: `npis`, `hcpcs`, `icd9`, `drg`, `ndc`, `quantity`, `days_supply`, `facility_id`, `from_date` and `thru_date` (lists comma-joined).
  - `cms.CLAIM_PREFIX = {"carrier": "887", "inpatient": "196", "outpatient": "542", "pde": "233"}`.
  - `templates.cms.record(claim) -> tuple[Doc, DocumentLabel]`, with role `claim_record`. Its labels are:
    - `claim_type` `health`, `intent` `claim_data_record`, `coverage_determination` `approved`;
    - `adjuster`, `denial_reasons` and `claim_checklist` left out, so they are `schema_documented_absence`.

The four tables differ like this:

| Table | Paid amounts | Codes | Dates | `damages_description` (exact) |
|---|---|---|---|---|
| `carrier` | 1–4 service lines of $10–$150 each | 1–3 ICD-9; HCPCS per line | from = thru, or thru up to 3 days later | `Physician/supplier professional services {from} to {thru}; diagnoses (ICD-9): {icd9, ", "-joined}; {n} billed service lines.` |
| `outpatient` | 1–3 lines; total $10–$3,000 | 2–5 ICD-9; 1–15 HCPCS | one service date | `Outpatient facility services on {date}; diagnoses (ICD-9): {icd9}; services (HCPCS): {hcpcs}.` |
| `inpatient` | one DRG payment, whole thousands from $1,000 to $30,000 | 2–6 ICD-9; one MS-DRG | stay of 1–20 days | `Inpatient hospital stay from {admit} to {discharge} ({days} covered days), MS-DRG {drg}. Principal diagnoses (ICD-9): {icd9}.` |
| `pde` | one fill of $10–$200 | quantity 30.0 or 90.0; supply 30 or 90 days | one fill date | `Pharmacy fill of prescription drug product NDC {ndc} ({quantity:.1f} units, {days}-day supply) on {date}.` |

`keywords` recipes (≤ 8, every keyword printed in the record):

| Table | Keywords |
|---|---|
| `carrier` | `Medicare Summary Notice`, `Part B`, NAME, `approved`, `HCPCS {first}`, `diagnosis {first icd9}`, `paid {money}`, `claim total paid {money}` |
| `outpatient` | `Medicare Summary Notice`, `outpatient services`, `Part B`, `approved`, `{money} paid`, NAME, `HCPCS {first}`, `diagnosis {first icd9}` |
| `inpatient` | `Medicare Summary Notice`, `inpatient stay`, `Part A`, `First Last`, `approved`, `paid by Medicare`, `diagnoses`, `MS-DRG {drg}` |
| `pde` | `Medicare Part D`, `pharmacy statement`, `approved`, `First Last`, policy number, fill date, `{money}`, `coverage determination` |

NAME is the printed `LAST, FIRST`. `First Last` is the same name in title case, and the record prints it too, in its greeting line.

`subject_matter` patterns (our wording, in the dataset's style):
- carrier: `Medicare Summary Notice for beneficiary {First Last} showing approved physician/supplier claim for HCPCS {first} with diagnosis {first icd9}, paid {money}.`
- outpatient: `This Medicare Summary Notice for {First Last} shows the adjudication of an outpatient claim, with a coverage determination of approved and payment of {money}.`
- inpatient: `Medicare Summary Notice for inpatient stay of beneficiary {First Last}, claim period {admit} to {discharge}, with diagnoses and procedures, approved and paid {money}.`
- pde: `Medicare Part D pharmacy statement for beneficiary {First Last}, showing approved coverage for a prescription fill on {date}.`

`supporting_documents` follows Decisions.

- [ ] **Step 1: Write the failing tests**

```python
CMS = {"medicare_carrier": "carrier", "medicare_inpatient": "inpatient",
       "medicare_outpatient": "outpatient", "medicare_pde": "pde"}
DESCRIPTION = {
    "carrier": r"Physician/supplier professional services \d{4}-\d\d-\d\d to \d{4}-\d\d-\d\d; diagnoses \(ICD-9\): [0-9EV]+(, [0-9EV]+)*; \d billed service lines\.",
    "outpatient": r"Outpatient facility services on \d{4}-\d\d-\d\d; diagnoses \(ICD-9\): .+; services \(HCPCS\): .+\.",
    "inpatient": r"Inpatient hospital stay from \S+ to \S+ \(\d+ covered days\), MS-DRG \d{3}\. Principal diagnoses \(ICD-9\): .+\.",
    "pde": r"Pharmacy fill of prescription drug product NDC 00000\d{6} \((30|90)\.0 units, (30|90)-day supply\) on \S+\.",
}
DOC_REF = r"provider NPI \d{10}|NDC 00000\d{6}|facility provider \d{4}[A-Z]{2}|HCPCS detail \(\d+ codes\)"

@pytest.mark.parametrize("lob,table", CMS.items())
def test_cms_record_matches_the_dataset_shape(lob, table):
    for gen in generate(GenConfig(n_claims=30, seed=5, lob_weights={lob: 1})):
        [doc] = gen.documents
        v = {k: f.value for k, f in doc.fields.items()}
        assert (doc.group_role, v["insurer"], v["claim_type"], v["intent"], v["coverage_determination"]) == (
            "claim_record", "CMS Medicare", "health", "claim_data_record", "approved")
        assert re.fullmatch(cms.CLAIM_PREFIX[table] + r"\d{12}", v["claim_number"])
        assert re.fullmatch(r"[0-9A-F]{16}", v["policy_number"])
        assert re.fullmatch(r"[A-Z]+, [A-Z]+", v["insured_party"])
        assert "2008-01-01" <= v["date_of_loss"] <= v["date_filed"] <= "2009-12-31"
        assert v["claimed_amount"] > 0 and (v["claimed_amount"] * 100) % 1000 == 0
        assert re.fullmatch(DESCRIPTION[table], v["damages_description"])
        assert v["supporting_documents"] and all(re.fullmatch(DOC_REF, s) for s in v["supporting_documents"])
        assert all(not medical.npi_is_valid(s.split()[-1]) for s in v["supporting_documents"] if "NPI" in s)
        assert 1 <= len(v["keywords"]) <= 8 and all(k in doc.doc_text for k in v["keywords"])
        for f in ("adjuster", "denial_reasons", "claim_checklist"):
            assert doc.fields[f].presence == "schema_documented_absence"
        assert gen.decision.determination == "approved" and gen.defect is None and gen.file_defect is None

def test_cms_claim_numbers_never_collide():
    # 2000 indices across the four lines: all claim numbers distinct

def test_a_cms_line_with_defects_on_does_not_raise_or_shift_other_claims():
    mixed = GenConfig(n_claims=40, seed=3, defect_rate=1.0, file_defect_rate=0.5,
                      lob_weights={"auto": 1, "medicare_carrier": 1})
    gens = list(generate(mixed))
    assert all(g.defect is None for g in gens if g.claim.lob == "medicare_carrier")
    assert all(g.defect is not None for g in gens if g.claim.lob == "auto")
    # each auto claim equals generate_claim of the same index under lob_weights {"auto": 1} when the
    # plan stream picked auto (compare claim.model_dump and the documents' doc_text)
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `pytest tests/test_cms_records.py -v`.

Expected: FAIL, because `icm.world.cms` does not exist.

- [ ] **Step 3: Implement the sampler, the record template and the plan branch**

- **Plan.** For a CMS claim, `plan_claim_file` returns `[cms.record(claim)]` before it makes any draw.
- **Generation.** In `generate_claim`, always draw `plan.random()` for the defect. Act on it only when `not line.cms_table`. Skip `file_defects.apply` for CMS claims.
- **Layout.** Our own, in this order: letterhead "CMS Medicare"; the title "Medicare Summary Notice" or "Medicare Part D Pharmacy Statement"; the beneficiary (NAME); the greeting "Dear {First Last},"; the Medicare number (`policy_number`); the claim number; the dates; a services table with codes, our descriptions and "Medicare paid" amounts; "Claim total paid"; the provider and facility lines; a closing note. Mark each scored value with `F(...)`.

- [ ] **Step 4: Run the tests and confirm they pass**

Run `pytest tests/test_cms_records.py tests/test_generate_and_export.py -v`. Expected: PASS.

- [ ] **Step 5: Commit and push**

Message: `CMS: Medicare records labelled as the dataset labels them`.

---

### Task 4: Export, packages, audit and coverage

**Files:**
- Modify: `icm/export/mailroom.py` (no package rows for a CMS matter)
- Modify: `icm/export/dfe.py`: no `dfe.jsonl` or `packages.jsonl` row for a CMS matter, which has no claim form to be the parent. The audit's "one package per claim" check excludes CMS claims.
- Modify: `icm/splits.py`, only if needed: a CMS matter is assigned to a set like any claim matter (confirm with a test)
- Modify: `icm/audit/contract.py` (replace the CMS refusal with the variant checks)
- Modify: `icm/audit/coverage.py` (the subclass axis lists every subclass)
- Test: `tests/test_subclasses.py`, `tests/test_cms_records.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces:
  - `audit.contract.cms_findings(row, native, presence, text) -> list[str]`. It holds the `cms_desynpuf` rules for a row whose `expected_subclass` is in `CMS_SOURCE_TABLES`:
    - `claim_type` is `health`;
    - `insurer` is `CMS Medicare`;
    - `intent` is `claim_data_record`;
    - `adjuster` and `denial_reasons` are `schema_documented_absence`;
    - every `supporting_documents` item matches the `DOC_REF` shapes and is verbatim in the text;
    - every NPI fails the Luhn check.
  - Reverse rule: a non-CMS row with insurer `CMS Medicare` or intent `claim_data_record` is a finding.
  - The coverage axis `subclass` becomes `tuple(dict.fromkeys(contract.SUBCLASS_BY_LINE.values()))`.

- [ ] **Step 1: Write the failing tests**

```python
def test_mixed_subclass_set_audits_clean(tmp_path):
    out = write_dataset(GenConfig(n_claims=96, seed=21, lob_weights={k: 1 for k in ref.LINES},
                                  require_coverage={"subclass": list(dict.fromkeys(contract.SUBCLASS_BY_LINE.values()))}), tmp_path)
    assert audit(tmp_path) == []

@pytest.mark.parametrize("mutate,finding", [
    (lambda gt, p: gt.update(claim_type="auto"), "claim_type"),
    (lambda gt, p: (gt.update(adjuster="Pat Doe"), p.update(adjuster="populated")), "adjuster"),
    (lambda gt, p: gt.update(supporting_documents='["provider 12345"]'), "supporting_documents"),
    (lambda gt, p: gt.update(insurer="Harbor Mutual"), "insurer"),
])
def test_cms_rows_breaking_the_variant_are_found(tmp_path, mutate, finding): ...
    # write a medicare_carrier-only set, mutate the first row's gt_fields/gt_presence, re-audit: a finding naming `finding`

def test_non_cms_rows_may_not_claim_to_be_medicare(tmp_path): ...
    # an auto row with insurer "CMS Medicare" -> finding

def test_cms_matters_ship_no_packages(tmp_path):
    # lob_weights {auto: 1, medicare_inpatient: 1}, bundles both kinds: no bundle row's matter is a CMS claim;
    # the auto packages are byte-identical to an auto-only run's packages for the same indices

def test_cms_core_lost_to_text_noise_goes_to_review(tmp_path):
    # medicare lines only, text_grade T4: rows with an unreadable core field have review_expected "true",
    # review_reason "reporting_incomplete"; adjuster/denial_reasons presence stays schema_documented_absence on every row
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `pytest tests/test_subclasses.py tests/test_cms_records.py -v`.

Expected: FAIL. Today the audit reports "is a CMS source table" on every CMS row.

- [ ] **Step 3: Implement**

Implement the audit, coverage and package skip. In `noise/text.py`, a `schema_documented_absence` field is never relabelled. Confirm this holds; if it does not, fix it there.

- [ ] **Step 4: Run the tests and confirm they pass**

Run the whole suite. Expected: PASS.

- [ ] **Step 5: Commit and push**

Message: `Audit: CMS rows checked against the cms_desynpuf variant`.

---

### Task 5: dojo conformance, checks and docs

**Files:**
- Modify: `tests/test_mailroom_dojo.py`
- Create: `configs/subclasses.yaml`
- Modify: `scripts/check.sh`
- Modify: `README.md`
- Modify: the spec (sections 3, 6, 7, 12 and 13)
- Modify: `docs/handoff/mailroom-dojo-requirements.md`

**Interfaces:**
- Consumes: everything above.
- Produces: `configs/subclasses.yaml`:
  - `dataset_name: ideal-claims-subclasses`, `seed: 20261211`, `n_claims: 600`, `defect_rate: 0.6`;
  - `lob_weights` with all 12 lines at weight 1;
  - `require_coverage`:
    - `subclass`: all 12 tokens;
    - `claim_type`: `[auto, property, liability, health, life, workers_comp, other]`;
    - `intent`: `[claim_filing, coverage_determination, loss_report, claim_data_record, other]`;
    - `coverage_determination`: all four.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("table", contract.CMS_SOURCE_TABLES)
def test_cms_rows_score_perfectly_under_the_variant(profile, table):
    from mailroom_dojo.field_scoring import score_extraction
    lob = next(k for k, v in contract.SUBCLASS_BY_LINE.items() if v == table)
    for gen in generate(GenConfig(n_claims=20, seed=9, lob_weights={lob: 1})):
        [doc] = gen.documents
        truth = {n: f.value for n, f in doc.fields.items()}
        result = score_extraction(profile, contract.DOC_TYPE, truth, truth, doc_text=doc.doc_text, subclass=table)
        assert result.overall == 1.0 and result.verified_precision == 1.0, (table, result.field_scores)
        assert "supporting_documents" in result.field_scores
```

Then extend the existing tests:
- the `ALL_LINES` used by the dojo tests now covers all 12 lines, so the existing perfect-score, core-v4 and Hub import tests cover every subclass;
- in `test_hub_export_imports_cleanly_into_dojo`, assert that each imported CMS row has `subclass` equal to its table and `adjuster` presence `schema_documented_absence`.

- [ ] **Step 2: Run the tests and confirm they fail**

Run `pytest tests/test_mailroom_dojo.py -v`.

Expected: the new test passes only if Tasks 1–4 are right, so a failure here is a real defect. Fix it in the task that owns it.

- [ ] **Step 3: Add the `check.sh` stage**

Add a stage `== every subclass: deterministic, conform, covered`. It runs `twice subclasses --config configs/subclasses.yaml --n-claims 240`, then a PDF run of 12 claims (one per line, `renditions: text,pdf`).

Then add a step that diffs a `configs/phase3.yaml` 120-claim run against the base branch's output, recorded once as `tests/data/phase3-120.sha256`. The stack keeps its test data in `tests/data/`. Apply the same convention to Task 1's fixture.

- [ ] **Step 4: Update the docs**

- **README:** a "Subclasses" section with a table of line → subclass → documents → notes. Mark the CMS rows "CMS Medicare, as in the mailroom dataset (owner's decision, 2026-12-11)".
- **Spec section 3:** note that the generator now covers all six dataset subclasses.
- **Spec section 6, health row:** record that both health forms are built on our own layouts, and that structural clones stay in phase 6.
- **Spec section 7:** `claim_data_record` is generated, on CMS rows only.
- **Spec section 12:** add a bullet. The four CMS subclasses name `CMS Medicare` and use Medicare Summary Notice / Part D wording, to match the mailroom dataset **[owner's decision, 2026-12-11; an exception to the invented-names rule]**. People, NPIs (Luhn-invalid), NDCs (labeler 00000) and amounts stay synthetic, the layout is our own, and the synthetic band stays.
- **Spec section 13:** mark the phase 3 health line built.
- **Handoff doc:** replace "The generator never emits `carrier` … The audit refuses them" with "The generator emits all four CMS tables, labelled for the `cms_desynpuf` variant". Mark `health_professional` and `health_institutional` "Built now".

- [ ] **Step 5: Verify**

- the full suite passes;
- every `scripts/check.sh` stage passes (run the slow scan stages on their own if the run passes 10 minutes);
- `icm audit` on the 600-claim `configs/subclasses.yaml` set reports 0 findings, with every required coverage value present.

- [ ] **Step 6: Commit, push and open the draft PR**

Commit and push, then open a draft PR titled "Stack 21: every insurance claim subclass (the dataset's CMS tables, health forms, gap-fill lines)", base `claude/icm-20-topic-sentiment`. The body follows the stack's PR style: What, Evidence, Stack. It ends with the generic Claude Code footer only, with no session link. Read the body back after creating it.
