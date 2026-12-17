# Ideal Claims Machine — design and build plan

**Status:** draft for review, revision 7 · 2026-12-06 · phases 0–3 built (the frozen-sandbox
baseline run excepted, see section 13); phase 4 built (text grades T1–T4, scan grades Q2–Q5, content and fill noise; checkbox marks and calibration open)
(stack 4: `docs/superpowers/plans/2026-12-06-stack-04-claim-files.md`)
**Studied:** `Susmita-Dev-04/insurance-claims-synthetic-data-generator` (generator reference),
`Exios66/local-mailroom-sandbox` @ `efb11c5` (pipeline `llm-mailroom` 0.9.3 and scorer
`llm-dojo-scoring` 0.30.1, vendored), `Exios66/Mailroom-Corpus-EDA` @ `8671a8e`
(mailroom-dataset v9.3), `Exios66/mailroom-dojo` @ `bbe0d05` (the lean rewrite workspace)

> **Superseded scorer (2026-12-06).** mailroom-dojo is the source of truth for schemas and
> scoring; `llm-dojo-scoring` is superseded and its schemas are not what the mailroom requires.
> Wherever this spec names `llm-dojo-scoring` as the scorer or a dependency, read
> mailroom-dojo @ `159500e`: the `insurance_claim` class of
> `config/clients/mailroom-dataset/scoring.yaml`, the `insurance_claim/core@v4` extraction
> schema, `mailroom_dojo.field_scoring` and the Hub importer. See `icm/schema/contract.py` and
> `tests/test_mailroom_dojo.py`.

Revision 2 replaces the assumed schema, label format and scorer of revision 1 with the ones
the mailroom already uses, and reorders the build around the gaps measured in the current
corpus (section 3). Revision 3 records two decisions (section 10a): output is a separate
dataset, and integration lands in mailroom-dojo while the sandbox is frozen as a baseline. Revision 4
adds the Hugging Face survey (section 2a) and the decided noise principle (section 9).
Revision 5 makes rendered PDFs, attachments and scanned-page images first-class (sections
4a and 6a) and moves them forward in the build order. Revision 7 brings the plan in line with
what was built through phase 3: mailroom-dojo replaces `llm-dojo-scoring` throughout, the
stack and output layout match the code, and it records two decisions made while building:
the matter split (section 10) and claim packages (section 10).

Items marked **[my call]** are decisions made in this draft that nobody has confirmed yet.
Section 14 lists the questions whose answers would change what gets built.

---

## 1. Intent

Build a generation suite that produces synthetic insurance claim **documents** (not just
claim records) that:

1. are modelled on real, commonly used claim forms and their supporting paperwork;
2. carry a complete, exact ground truth for the mailroom's existing claim extraction schema,
   so every document can be labeled, scored and fed to the mailroom pipeline with no human annotation;
3. vary in a controlled, measurable way across claim type, form type, claim validity,
   business outcome, content and capture quality;
4. stay a *manageable* extraction task: short documents, a bounded set of entities, mostly
   key-value and table structure — unlike long, dense contracts or merger agreements.

The purpose is to widen the claim coverage map of the mailroom pipeline: every cell in
"line of business × document type × validity × outcome × quality" should have labeled
examples on demand.

### Goals

- One seed and one config reproduce a dataset byte-for-byte.
- Ground truth is produced by the generator at render time, never recovered afterwards by
  OCR or heuristics.
- The core schema is the first thing built; every template, scenario and noise option is
  added only once it can emit labels against that schema.
- Output is a separate dataset in the mailroom's row format, scored by the mailroom's own
  scorer: in mailroom-dojo going forward, and in the frozen sandbox as the baseline.
- Coverage is requested declaratively ("500 auto collision claims, 20% invalid, quality
  tiers 2–4") and reported back as a coverage matrix.
- Each kind of variance is an independent, recorded dial, so a pipeline failure can be
  attributed to a cause.

### Non-goals

- No extraction model, mailroom pipeline or scorer in this repository; it produces their
  inputs in their format and leaves scoring to mailroom-dojo.
- No actuarially correct pricing or reserving. Money rules need to be internally consistent
  and plausible, not calibrated to a real book.
- No long-form policy contracts. A one-page declarations page is in scope as a supporting
  document; the policy jacket is not.

### Anti-goals (would make this a failure even if it runs)

- Labels that disagree with what is printed on the page.
- Noise so heavy or so uniform that documents stop looking like real mail.
- Documents that could be mistaken for, or used as, genuine claim submissions (section 12).
- Redistributing copyrighted form artwork without a licence (section 6).

---

## 2. What the reference repository gives us, and what it does not

The reference generates 15 relational CSV tables (customer, policy, coverage, incident,
claim, claim_item, document, assessment, reserve, settlement, status events …) for 2,000
policies and 1,000 claims across five products (AUTO, HLTH, PROP, TRVL, LIAB), in an Indian
market setting (INR, Indian cities and names).

**Worth adopting as patterns**

| Pattern in the reference | How it carries over |
|---|---|
| Fixed seed, every tunable number in one config module | Same; config becomes versioned YAML validated by schema |
| Ordered eligibility checks with reason codes (CHK01–08 → R01–R10) | Becomes the validity engine; reason codes become labels |
| Money formulas (approved, reserve, settlement) derived, never random | Same; outcome labels are computed from the claim world |
| Independent re-derivation module that recomputes outcomes and diffs | Same idea, extended to "re-read the rendered page and diff against labels" |
| Clean baseline + separately injected anomalies + `ground_truth.csv` registry | Same; each injected defect is a registered, labeled event |
| Append-only history (status events, reserve versions) | Kept in the world model; drives multi-document claim files |

**Gaps the new build has to fill**

- It renders no documents. Its `document` table is a list of document *types* received;
  there are no pages, layouts, text or pixels. Document generation is the whole new build.
- No extraction labels, bounding boxes, or any notion of capture quality.
- Eight anomaly types, one instance each; anomalies are data-integrity defects, not the
  things mail actually gets wrong (missing signature, wrong form, illegible field).
- Market mismatch: real form families such as ACORD, CMS-1500 and UB-04 are US forms.
- The repository has no licence file, so its code cannot be copied. We reimplement the
  ideas; we do not vendor the source.

**Other projects to borrow from** (to be verified for fit and licence when each is adopted)

- *Synthea* — synthetic patient histories with diagnosis and procedure codes, for health claims.
- *Augraphy* — scan, fax, print and photocopy degradation pipelines for document images.
- *Faker* — locale-aware names, addresses, companies.
- *SynthDoG / FUNSD / CORD / DocILE* — conventions for synthetic document rendering and for
  key-value and line-item label formats that existing tooling already reads.

---

## 2a. Hugging Face survey: comparison and modelling sources

Searched the Hub with the `hf` CLI on 2026-12-03: 75 queries, 645 distinct datasets, 28
dataset cards read. **This is a card-level survey; no dataset rows were downloaded or
inspected**, so sizes, contents and licences below are as the cards state them and need
checking before anything is used.

**Finding: nothing on the Hub does what this suite is for.** No dataset offers labeled
claim documents across lines of business with determination labels, graded quality and a
fixed extraction schema. Most "insurance claims" datasets are tables for fraud or pricing
models, not documents. The US market in particular is thin: the best document corpora are
European or Latin American.

**Closest comparators**

| Dataset | What it is | Licence (per card) | Use for us |
|---|---|---|---|
| `NikolaiSachok/strata-insurance-corpus` | 1,311 synthetic P&C documents for one fictional Eurozone insurer: declarations, FNOLs, adjuster reports, estimates, settlement and denial letters, scan-only police reports; built by a seeded generator with truth by construction | CC BY 4.0, generator MIT | Closest in method. Comparison set for auto/property; design reference (below) |
| `gratex/GNOTHEIA-synthetic-insurance-dataset-v2` | 2,305 household/building claim contexts, 11 document types (FNOL, site inspection, invoices, police confirmation …), rules-first generation | Apache 2.0 | v1 is already the mailroom's property source. v2 is the natural multi-document claim-file comparator |
| `agustinrojas/insurance-inbox-docs` | 530 insurer-mailbox documents in 13 types, half English; workers' comp accident reports, medical notes, invoices; rendered as digital, phone photo, bad photo and illegible | CC BY 4.0 | Workers' comp comparator; its quality ladder, including an explicit *illegible* grade, matches our noise principle |
| `Gritworks/synthetic-health-insurance-claims-ocr-sample` | One health claim case as CMS-1500, itemised invoice, EOB, patient statement; each as a clean and a degraded PDF with expected values and boxes | CC BY 4.0 (small preview) | Health-form comparator; clean/degraded pairing |
| `Symage/synthetic-us-forms-preview`, `Symage/coherent-forms-1040-cms1500-i9` | Synthetic US forms including CMS-1500, word boxes and key-value links; one identity carried across several forms | CC BY 4.0 / "other" | CMS-1500 layout and label reference |
| `hyperbots-inc/synthetic-fax-forms`, `-handwritten-forms`, `-stamped-documents` | 100 pages each: fax degradation, handwriting, stamps over values; checkbox mark styles and initials over print labeled; noise parameters stored per page | CC BY 4.0 | Stress sets for the image modality; model for how to record noise |
| `hmnshudhmn24/noisy-medical-document-images-ocr` | 1,000 degraded hospital bills and discharge summaries with field truth | not stated | Supporting-document comparator for health |
| `Voxel51/form_understanding_in_noisy_scanned_documents_plus` | 1,026 **real** noisy scanned forms (FUNSD+) | not stated | The only real-scan source found; calibration of image noise |

**Calibration and rule sources (not documents)**

| Dataset | Use |
|---|---|
| FEMA NFIP redacted claims (`claritystorm/fema-nfip-flood-insurance-claims` is a 1,000-row sample; the FEMA source is free) | Real distributions of flood loss causes, amounts and payment status for the property world model |
| `referencesource/insurance-claim-handling-deadlines` | State deadlines to acknowledge, decide and pay: basis for timely-notice and timeliness rules |
| `mteb/InsurancePolicyInterpretationLegalBenchClassification`, `botmartzai/cgl-insurance-exclusion-bench` | Coverage and exclusion reasoning cases: source of realistic denial grounds for liability |
| `Vezano/medical-billing-appeals-synthetic` | Denial reason and appeal pairs for health |
| `feihuangfh/INSURBIAS`, `bdr-ai-org/insurance-motor-claims-decision-v1` | Already mailroom sources for auto; kept as the auto baseline |

**Excluded:** non-commercial licences (`lainmn/AgentDS-Insurance`,
`quailrobot/*`, `SoniciumQuantumLab/*`), tabular fraud and pricing sets, non-English
document sets, and card-less uploads that could not be assessed (`catochris/ub04-v1`,
`panchsan123/insurance-claims`, `Cleanlab/insurance-claims-extraction`).

**What the survey changes in this plan**

1. *External comparator suite.* A small adapter maps the comparators above onto the
   mailroom row format. The frozen sandbox is run on them alongside our set. If our
   documents score far above or below comparable external ones at the same quality grade,
   our difficulty is miscalibrated. This is the realism check that needs no private mail.
2. *Paired releases.* Every claim is released at every quality grade from the same world,
   so a score drop is attributable to noise alone (as Gritworks and hyperbots do).
3. *Noise is recorded as parameters,* not just a tier name: per document, the exact skew,
   resolution, speckle, mark style and so on that were applied.
4. *Scan-only facts.* Some facts appear only in a degraded attachment and nowhere in a
   clean document, checked by a leak guard (from Strata), so recovery under noise is
   genuinely tested.
5. *Marks are labels.* Checkbox state, initials over print, stamps over values and
   signatures are labeled objects, because they decide what a form means and are what
   extractors most often drop.
6. *An explicit illegible grade* with a routing expectation, not just a low score.
7. *Use GNOTHEIA v2* as the model for multi-document property claim files rather than
   designing that shape from scratch.

Nothing found changes the approach, the schema or the build order.

---

## 3. What the mailroom already defines

Read from the two mailroom repositories. These are fixed points; the suite conforms to them.

**The pipeline reads text.** A document is a row with `filename`, `doc_text`, `prompt`,
`metadata`. The claims specialist extracts from `doc_text` and can optionally be given page
images as well. The frozen sandbox is therefore the *text* baseline. Scanned-page input is a decided
requirement for the next pipeline iterations in mailroom-dojo (section 4a), so every claim
is produced as a rendered PDF and page images as well as text.

**The extraction contract is `InsuranceClaimExtraction`** (17 fields, typed by the scorer):

| Field | Scorer type | How it is scored |
|---|---|---|
| `claim_number`, `policy_number` | id | uppercase, strip punctuation, exact |
| `insurer`, `insured_party`, `adjuster` | name | containment, then fuzzy |
| `claim_type` | label | exact; `auto, property, liability, health, life, workers_comp, other` |
| `date_of_loss`, `date_filed` | date | parsed; year must be verifiable |
| `claimed_amount` | money | numeric, one-cent tolerance |
| `damages_description`, `subject_matter` | free text | token F1 |
| `coverage_determination` | label | exact; `approved, denied, partial, pending` |
| `denial_reasons`, `claim_checklist` | list of free text | per-element |
| `supporting_documents`, `keywords` | list | per-element |
| `intent` | label | exact; `claim_filing, coverage_determination, loss_report, claim_data_record, other` |

`claim_checklist` has ten fixed categories: Coverage Determination, Policy Limits,
Exclusions Cited, Deductible, Reservation Of Rights, Timely Notice, Proof Of Loss,
Subrogation, Independent Medical Exam, Amount Consistency.

**Label rules the generator must obey**

- *Verbatim contract:* every populated `id`, `name` and `date` value, and every entry of
  `damages_description`, `denial_reasons` and `supporting_documents`, appears verbatim in
  `doc_text`; a `money` value appears as its printed amount. Label fields (`claim_type`,
  `coverage_determination`, `intent`) take canonical vocabulary values and need not be
  printed: `intent` in particular is a property of the document, never a string on it.
  Labels keep their canonical form (ISO dates, decimal amounts). Where noise prints a value
  another way (a date as `12/03/2026`, section 9), the field is `degraded`: its label stays
  canonical and its spans hold the printed form, so the verbatim rule applies to `clear`
  fields and a `degraded` field is checked through its spans instead. `icm audit` asserts
  these rules on the written dataset.
- *Empty-field contract:* an unstated scalar is `null`, an unstated list is `[]`, and
  correct emptiness earns full credit.
- *Presence codes:* every labeled field carries one of `populated`,
  `schema_documented_absence`, `pending_annotation`, `not_applicable` in `gt_presence`; a
  field missing from it is unscored.
- *Consistency:* `approved` implies empty `denial_reasons`; `denied`/`partial` imply
  non-empty.
- *Row format:* the `ground_truth` config (35 columns): `expected`, `expected_subclass`,
  `gt_fields` (JSON), identity hashes, the evaluation contract (`expected_specialist`,
  `expected_stage`, `review_expected`, `review_reason`, `retry_expected`, …), annotation
  provenance, and matter grouping (`matter_id`, `group_id`, `group_role`,
  `related_document_ids`). Split is `md5(filename) % 10 == 0 → test`.
- *Subclasses* for `insurance_claim` are a closed list: `auto, carrier, inpatient,
  outpatient, pde, property`.

**What the current 1,100 claim rows cover — and do not** (v9.3 status data). The generator now
covers all six dataset subclasses (`auto`, `property`, `carrier`, `inpatient`, `outpatient`,
`pde`) and six more (`liability`, `workers_comp`, `life`, `travel`, `health_professional`,
`health_institutional`).

| Axis | Present | Missing or thin |
|---|---|---|
| Line of business | health 600, auto 300, property 200 | liability 0, life 0, workers' comp 0, other 0 |
| Determination | approved 660, pending 404, denied 36 | partial 0; denials only on auto |
| `denial_reasons` populated | 36 rows | everything else |
| `adjuster` populated | 150 rows (auto only) | all health and property |
| Intent | claim_data_record 600, claim_filing 350, coverage_determination 150 | loss_report 0, other 0 |
| Document form | Medicare-style EOB text rows (600), property FNOL (200), short auto narratives (150, ~650 characters) plus 150 other auto | adjuster reports, estimates, denial and reservation-of-rights letters, demand packages, proof of loss, any real form layout |
| Length | every claim row in the ≤4k-token band | — |
| Grouping | none on claim rows | multi-document claim files |
| Surface realism | placeholder names such as `SynthGivenA21`; health rows have one fixed layout | varied carriers, layouts, fill styles, noise |

That table is the coverage map this suite exists to fill.

---

## 3a. Approaches considered

**A. Extend the reference's shape: records first, documents as a late add-on.**
Generate the CSV world, then bolt on a renderer. Cheap start, but labels end up as a join
between tables and pages, layout knowledge lives nowhere, and noise has no model.

**B. Template-first: collect real blank forms, fill them with random plausible values.**
Fast visual realism. But values on different documents of the same claim will not agree,
validity and outcome cannot be labeled because nothing was decided, and coverage is
whatever the random fill happens to produce.

**C. Truth-first layered pipeline (recommended).**
A claim *world* is sampled and adjudicated by rules; documents are *views* of that world
rendered through templates; noise is applied afterwards as recorded transformations; labels
are emitted by the renderer and carried through every transformation.

C is the only option where "easily labeled and scored" is guaranteed by construction rather
than checked after the fact, and where a claim's packet of documents is mutually consistent
(or inconsistent on purpose, with the inconsistency labeled). It costs more up front,
because the schema and world model must exist before the first page renders. That ordering
matches the stated priority: bare-bones extraction schema first.

**D. LLM-written documents.** Rejected as the backbone: no determinism, no guaranteed
agreement between text and label. Kept as an optional, bounded source of free-text fields
(loss descriptions, adjuster notes) where the generated text is itself the label.

---

## 4. Architecture

```
 config + seed
      │
      ▼
 ┌────────────┐   ┌──────────────┐   ┌───────────────┐   ┌──────────────┐
 │ 1 World    │──▶│ 2 Scenario & │──▶│ 3 Packet      │──▶│ 4 Render     │
 │   model    │   │   validity   │   │   planner     │   │   (clean)    │
 └────────────┘   └──────────────┘   └───────────────┘   └──────┬───────┘
  parties, policy,  defects injected,   which documents,         │ page + label
  loss, items       outcome derived     which templates          ▼
                                                         ┌──────────────┐
 ┌────────────┐   ┌──────────────┐   ┌───────────────┐   │ 5 Fill noise │
 │ 8 Score &  │◀──│ 7 Export     │◀──│ 6 Capture     │◀──│ (how a human │
 │   QA       │   │   labels     │   │   noise       │   │  filled it)  │
 └────────────┘   └──────────────┘   └───────────────┘   └──────────────┘
```

Each stage reads and writes plain files (JSONL plus page images/PDFs) keyed by stable IDs,
so any stage can be rerun alone and stages can be developed independently.

| Stage | Input → output | Key rule |
|---|---|---|
| 1 World model | config → claim worlds (JSON) | Internally consistent by construction |
| 2 Scenario & validity | world → world + defects + derived outcome | Outcome is computed by rules, never sampled |
| 3 Packet planner | world → list of documents with template choice | Required/optional/missing documents follow line-of-business rules |
| 4 Render | document plan → clean text (and, later, clean PDF with boxes) + label record | Label is written by the same code that places the text; the verbatim contract (section 3) is checked on the written dataset by `icm audit` |
| 5 Fill noise | clean → "as filled" | Changes what the document says; label follows the as-printed value |
| 6 Capture noise | as-filled → degraded text, or scanned image → OCR text | `icm audit` re-checks the verbatim contract for `clear` fields and the spans of `degraded` ones; a field that no longer survives is re-coded, never left wrong |
| 7 Export | label records → mailroom-dataset rows, claim packages, Hub parquet | Written from the contract pinned from mailroom-dojo, without validation at export; `icm audit` and the contract tests then validate the decoded labels against it, and `tests/test_mailroom_dojo.py` catches drift from mailroom-dojo when its checkout is present |
| 8 Score & QA | dataset → coverage report and `icm audit`; pipeline runs → mailroom-dojo | The mailroom's own scorer is the scorer; this repo only audits the generator |

**Stack (as built):** Python 3.11 or later; pydantic v2; one layout model per document
(`icm/render/layout.py`) that renders to plain text with spans and to HTML, so the text and
image modalities share a layout and a label; HTML → PDF with Playwright's pinned Chromium,
PDF → PNG with pypdfium2, PDF merging and metadata with pypdf (the `render` extra, pinned so
bytes are reproducible); pyarrow for the Hub export (the `hub` extra); an argparse CLI
(`icm generate | audit | gallery | export-hub`); pytest + Hypothesis. Image degradation
(phase 4) uses Pillow and NumPy, and the OCR text of degraded pages comes from the
Tesseract binary. No mailroom code is a runtime dependency: the contract is pinned in
`icm/schema/contract.py` and checked against a mailroom-dojo checkout by
`tests/test_mailroom_dojo.py` (`ICM_MAILROOM_DOJO_SRC`).

---

## 4a. Three renditions of every document (decided)

Every document in every claim is produced in three linked renditions from one layout
definition and one label record. Scanned-page input matters: the aim is to move the
pipeline from text-only experiments to classification and extraction starting from an
uploaded low-quality image, using multimodal models.

| Rendition | What it is | Who consumes it |
|---|---|---|
| **PDF** | A rendered document that looks like a real one of its class: letterhead, form grid, tables, signatures, stamps, page furniture | Humans reviewing realism; source of the other two |
| **Page images** | The PDF as it would arrive: printed, filled, scanned, faxed or photographed, at a recorded quality grade | Multimodal models; the image-input experiments |
| **Text** | `doc_text`, in two variants: clean text from the born-digital PDF, and text recovered by OCR from the page images | The current text pipeline and the frozen baseline |

Rules that keep the three honest:

- One claim, one truth. The true value of every field is shared by all three renditions,
  but extractability (section 9) is recorded **per rendition**, and each rendition's scored
  label follows its own status: capture noise can make a field `unreadable` in the page
  images and their OCR text while the clean text still shows it, so that field is scored
  in the clean-text row and unscored in the image rows. Positions also differ (character
  spans in text, page and box in images).
- The image experiment gets **no text layer**. Degraded PDFs and images are rasterised, so
  a model cannot read the answer from hidden text. Clean text and labels are kept out of
  model inputs.
- OCR text is produced by actually running OCR on the degraded image, not by simulating
  errors, so the text and image experiments on a given document differ only in who does
  the reading.
- Rows for the text pipeline and rows for the image pipeline share a `document_id`, so
  results are compared on identical claims.

---

## 5. The extraction schema (built first)

Two layers. The first is the mailroom's, unchanged. The second is ours and never leaks
into scored labels unless the mailroom registers the field.

**Layer A — scored core: `InsuranceClaimExtraction`, exactly as in section 3.**
This is the bare-bones schema every generated document is labeled against from day one.
The generator imports no mailroom code at runtime (section 10a): the exporter writes from
the pinned contract in `icm/schema/contract.py`. Drift is caught by tests instead:
`tests/test_mailroom_dojo.py` compares the pinned field types, vocabularies and subclasses
with mailroom-dojo's scoring profile and scores the ground truth as a prediction. Those tests
skip when the dojo checkout is not available, so a drift check needs that checkout.

How each field's truth is produced:

| Field group | Source of truth | Rule |
|---|---|---|
| ids, names | the world model | value is the exact string printed in the document |
| dates | the world model | ISO date in the label; the printed form is recorded alongside (question 3) |
| `claimed_amount` | sum of line items, or the stated demand | numeric; the document prints it at least once |
| `claim_type`, `coverage_determination`, `intent` | derived by rules | always from the closed vocabularies |
| `denial_reasons` | the rule trace | one entry per failed check, phrased as printed in the letter |
| `claim_checklist` | the rule trace + what the document states | only categories the document actually evidences |
| `damages_description`, `subject_matter`, `keywords` | template text | the generated text is the label |
| `supporting_documents` | the packet plan | documents the text refers to |
| absent fields | — | `null` / `[]` with presence `schema_documented_absence` |

**Layer B — extended truth (sidecar, unscored).** Everything else the world knows, kept
per document for analysis, future schema growth and the image modality:

- line-specific entities: VIN, vehicle, driver, police report number (auto); property
  address, cause of loss, mortgagee, contents inventory (property); patient, member ID,
  provider NPI, diagnosis and service lines (health); employer, body part, wage, return to
  work (workers' comp); decedent, beneficiary, cause of death (life); injured party,
  witness (liability);
- per field: canonical value, as-printed value, character span in `doc_text`, fill mode,
  defects applied, and for images the page and box;
- per claim: validity, reason codes, derived outcome, approved amount, fraud indicators,
  cross-document conflicts.

A Layer B field graduates to Layer A only when the mailroom adds it to its registry; the
plan does not assume that happens.

---

## 5a. Growing the schema in increments (decided)

The 17-field contract is the bare-bones core used for every claim document. It grows in
small, versioned increments, each added only when it can be labeled by construction and
scored. In the current mailroom dataset only insurance claims and correspondence record
attachments at all, and only as a list of names, so attachments are the first increment.

| Increment | Adds | Status |
|---|---|---|
| 0 Core | The 17 fields of section 3 | built (phases 0–2) |
| 1 Attachment manifest | Per referenced attachment: kind, reference number, received or missing (built); issuer, date and amount (not yet in the `Attachment` model) | kind, reference and receipt in the world model; issuer, date and amount remaining; documents in phase 3 |
| 2 Parties and contact | Claimant vs. insured, addresses, phone, representative | in the world model; unscored |
| 3 Line items | Itemised amounts with covered / not covered | in the world model; unscored |
| 4 Line-specific entities | Vehicle, property, injury, provider and so on (Layer B) | later phases |
| 5 Attachment-internal entities | Report number and officer, provider and service lines, case number and court, speakers | with each attachment family |

Each increment ships as sidecar truth first. It becomes a scored field when the
mailroom-dojo module registers it, with a schema version recorded in the manifest so older
releases stay comparable.

---

## 6. Template library: real forms

Every template is a registry entry: a layout, a **field map** (template field → core schema
field), fill rules, and licence metadata. A template without a complete field map does not
merge.

**Target form families** (US market **[my call]**)

| Line | Claim-initiating forms | Supporting documents |
|---|---|---|
| Auto | Automobile loss notice (ACORD 2 style), carrier-specific FNOL, state crash report | Repair estimate, tow/rental invoice, photos sheet, police report |
| Property | Property loss notice (ACORD 1 style), sworn proof of loss, flood proof of loss (FEMA) | Contents inventory, contractor estimate, receipts, mortgagee letter |
| General liability | Notice of occurrence/claim (ACORD 3 style) | Incident report, witness statement, demand letter |
| Workers' comp | First report of injury (state forms, IAIABC-style, ACORD 4 style) | Wage statement, physician's report, work-status note |
| Health | CMS-1500 (professional), UB-04 (institutional). **Built stack 21:** both forms on our own layouts (`health_professional`, `health_institutional`); structural clones of the standard forms stay in phase 6 | Itemised bill, EOB, referral/authorisation, medical records cover |
| Dental | ADA dental claim form | Treatment plan, x-ray cover sheet |
| Life / disability | Claimant's statement, attending physician's statement, employer's statement | Death certificate (state-style), beneficiary form |
| Cross-line | Cover letter, fax cover sheet, email printout, claim acknowledgment, reservation of rights, denial letter, EOB/payment advice, subrogation notice | — |

**Licensing is a real constraint and shapes the design.** As I understand it, ACORD forms,
the CMS-1500 (NUCC), the UB-04 (NUBC/AHA) and the ADA dental form are copyrighted by their
publishers, while federal forms such as FEMA's proof of loss and most state agency forms
are freely reproducible. **This needs confirming with whoever handles licensing before any
generated output or template leaves the organisation.** The registry therefore supports
three template modes:

1. **Public-form fill** — the actual blank PDF, filled through its form fields or by
   coordinate map. Used where the form is confirmed free to reproduce.
2. **Bring-your-own-blank** — the repository ships only the field map and coordinates; the
   blank PDF is supplied locally under the organisation's own licence and is never committed.
3. **Structural clone** — our own HTML layout that reproduces the field set, section order,
   density and box-grid style of a form family without copying its artwork, logos or text.
   Always redistributable; also the easiest mode to vary (editions, carrier variants).

Mode 3 doubles as the variance engine: each clone is parameterised (field order, label
wording, box vs. line fields, one vs. two columns, edition year), which prevents a model
from memorising a single layout.

---

## 6a. Attachments

A claim arrives as a file, not a form. Each claim's packet planner decides which
attachments the scenario calls for, and each attachment is rendered from the same claim
world, so names, dates, amounts and reference numbers agree with the claim (or disagree on
purpose, as a registered defect).

| Family | Documents | Mainly for |
|---|---|---|
| Authority reports | Police or crash report, fire department incident report, theft report | auto, property, liability |
| Medical | Itemised medical bill, hospital statement, EOB, physician's report, discharge summary, work-status note, prescription receipt, independent medical exam report | health, workers' comp, liability, disability |
| Costs | Repair estimate, contractor estimate, invoice, receipt, tow or rental bill, contents inventory with values, wage statement | auto, property, workers' comp |
| Correspondence | Cover letter, claimant letter or email printout, acknowledgment, request for information, reservation of rights, denial or partial-approval letter, demand letter, attorney letter of representation, subrogation notice, fax cover sheet | all |
| Legal | Summons and complaint, court order, judgment, release and settlement agreement, sworn proof of loss, notarised affidavit | liability, life, disputed claims |
| Transcripts | Recorded statement of insured or witness, examination under oath excerpt, call-centre intake transcript | liability, auto, investigated claims |
| Identity and status | Policy declarations page, driver licence or ID specimen, vehicle registration, death certificate, beneficiary designation, employer's first report | all, life, workers' comp |
| Evidence sheets | Photo sheet with captions (damage photos as labeled placeholders) | auto, property |

How attachments are handled:

- **Role in the claim file.** Each attachment row carries the claim's `matter_id`, a
  `group_role` (for example `claim_form`, `police_report`, `medical_bill`) and links to its
  siblings. The claim form's `supporting_documents` lists the attachments it refers to;
  an attachment that is referred to but not sent, or sent but not referred to, is a
  registered defect.
- **Labels.** An attachment that is itself claim documentation is labeled against the claim
  schema with the fields it actually states, the rest marked absent. Its own entities
  (report number, officer, provider, line items, case number, court, speakers) go in the
  sidecar.
- **Classification is an open point.** Some attachments belong to other mailroom classes
  when they stand alone (a letter is `correspondence`). Whether an attachment inside a
  claim file is expected to route as `insurance_claim` or as its own class is question 2
  in section 14.
- **Realism without impersonation.** Authority, court and medical documents use invented
  agencies, courts, facilities and case-number formats, with our own layouts. No real
  seals, badges, court captions or agency form numbers (section 12).
- **Length stays bounded.** Attachments are one to four pages; transcripts and court
  papers are excerpts. The claim file as a whole stays a short-document extraction task.

---

## 6b. Beyond claims: the DFE, the `other` bin and correspondence (built, stacks 10–15)

The generator also fills the mailroom corpus's gaps outside insurance claims. The scope and its
reasons are in `docs/superpowers/plans/2026-12-06-dfe-other-bin-correspondence-scope.md`; in short:

- **Every class from one registry.** `icm/classes/registry.py` holds a `ClassSpec` per class
  (`insurance_claim`, `correspondence`, `other`): fields, types, subclasses, vocabularies, pinned
  to dojo where dojo defines them. Rows, the audit, label completeness, coverage and the gallery
  all read the document's own class spec.
- **Dev, calibration and held-out sets** (`icm/splits.py`), per stream and exact; a matter never
  spans two sets; held-out matters get carrier palettes, layouts (a forwarded email) and a hand
  no other set has.
- **The Digital Forensics Expert's expected answers**: per attachment (`dfe.jsonl`: kind, key
  facts, relation, forensic flags, disposition) and per claim file (`packages.jsonl`: the claim
  form as the parent, attachments nested under it).
- **The `other` bin** (`icm/mail/other.py`), the DFE's: invoices first, commercial paper, junk
  mail and invented phishing, must-not-be-other hard positives and boundary pairs, each with its
  expected triage; `icm primer` writes the templates catalog and primer from the same registry.
- **Correspondence** (`icm/mail/correspondence.py`, `icm/mail/handwritten.py`): all nine
  subclasses as threads, typed and about a fifth by hand (lined paper, notecards, memo pads),
  every field labelled by construction and verbatim.
- **Foreign documents and panning seeds**: unrelated `other` mail in a claim file's envelope,
  listed by the claim's package under `foreign` for the DFE to flag and detach; `other` documents
  inside correspondence threads that routing must leave in the bin. Both opt in by rate and
  leave every other document unchanged.
- **The balance set** (`configs/mailroom-balance.yaml`): correspondence at least 30 / 40 / 40 per
  subclass and set, the other bin in every set, defective claim files; checked by
  `icm coverage` floors in `scripts/check.sh`.

What dojo must add to score these (the DFE agent, the `other` class, field admission for
correspondence) is in `docs/handoff/`, with a draft ADR for the DFE.

## 7. Coverage map

A dataset is specified as a distribution over these axes; the generator reports the
achieved matrix and fails the run if a requested cell is empty. The first datasets target
the empty cells of section 3 rather than adding more of what exists: liability, workers'
comp and life claims; denied and partial determinations with stated reasons; adjuster
reports (`loss_report`); documents that evidence each `claim_checklist` category; and
multi-document claim files.

| Axis | Values (initial) |
|---|---|
| `claim_type` (scored) | auto, property, liability, health, life, workers_comp, other — with finer lines (dental, disability, travel, commercial property) recorded in Layer B |
| Claim type / peril | per line: e.g. collision, theft, glass, hail, fire, water, wind, burglary, slip-and-fall, strain injury, inpatient, outpatient, death, short-term disability … |
| Document type | section 6 |
| Template variant | family × edition × carrier skin × mode |
| Validity | valid; invalid for a labeled reason; indeterminate (needs information) |
| `coverage_determination` (scored) | approved, denied, partial, pending — with the finer outcome (refer to investigation, request documents, duplicate-close, reopen) in Layer B |
| `intent` (scored) | claim_filing, coverage_determination, loss_report, other (`claim_data_record` is generated, on the CMS Medicare rows only) |
| Checklist evidence | which of the ten `claim_checklist` categories the document states |
| Fill mode | typed, printed-from-system, handwritten, mixed |
| Quality tier | T0–T4 for text, Q1–Q5 for images (section 9) |
| Claim file shape | single document; claim file of related documents sharing a `matter_id`; stream mixed with unrelated mail |
| Channel | post scan, fax, email attachment, phone photo, portal PDF |

**Validity reason codes** start from the reference's R01–R10 (outside policy period,
cancelled before loss, missing mandatory document, duplicate, exclusion applies, over limit,
fraud referral) and add the defects that mail actually arrives with:

- *Form-level:* missing signature or date, wrong form for the line, obsolete form edition,
  required field blank, pages missing, unsigned fraud statement.
- *Content-level:* date of loss after date reported, policy number fails its check format,
  totals do not equal the sum of lines, invalid or mismatched codes (diagnosis vs.
  procedure, NPI checksum), VIN checksum failure, claimant not on policy.
- *Cross-document:* estimate total ≠ amount claimed, names or dates differ between form and
  police report, attachment belongs to a different claim.
- *Timeliness:* filed past the notice or timely-filing limit.

Every defect is a registered event with an ID, the fields it touched, and the outcome the
rules derive from it — the reference's `ground_truth.csv` idea, applied per document.
Defects that should stop automatic processing also set the row's evaluation contract
(`review_expected`, `review_reason`, `expected_stage`), so the pipeline's review routing is
tested as well as its extraction.

---

## 8. World model and outcome derivation

Entities: carrier, agency, policy (with coverages, limits, deductibles), insured, claimant,
other parties, providers, vehicles/property/patients, loss event, line items, adjuster,
status history, payments.

- Sampling uses realistic joint structure, not independent draws: loss cause depends on
  line and season; amounts are skewed and depend on cause; repair lines sum to the
  estimate; names, addresses and phone numbers agree across a claim's documents.
- Reference data is public and checkable: diagnosis codes, VIN structure with check digit,
  provider identifiers with valid checksums, postal formats. Procedure-code sets that are
  themselves licensed are replaced by structurally valid placeholders unless a licence is
  supplied **[my call]**.
- Outcome is derived by an ordered rule set and returned with the full check trace. A
  second, independently written derivation recomputes it and must agree (the reference's
  `rederive` pattern).

---

## 9. Noise model

Noise is four separate layers, each seeded, each logged per document, each switchable off.
Layers 1–2 change what is on the page; layers 3–4 change how it is seen.

| Layer | Examples | Effect on labels |
|---|---|---|
| 1 Content | Typos, abbreviations, nicknames, transposed digits, mixed date formats, value in the wrong box, crossed-out and corrected entries, blank optional fields, irrelevant marginal notes | `as_printed` differs from `canonical`; defect recorded |
| 2 Fill | Handwriting fonts with per-writer variation, pen colour, text overflowing or misaligned to boxes, typewriter drift, checkbox marks (X, tick, scribble), stamps ("RECEIVED" + date), sticky notes, signatures | Boxes come from actual placed glyphs |
| 3 Capture | Skew, rotation, resolution, JPEG and fax compression, bilevel thresholding, speckle, streaks, fold and staple marks, hole punches, shadows, perspective from a phone photo, partial crop, bleed-through | Boxes transformed with the image; `legibility` computed |
| 4 Claim file | Related documents that agree or deliberately conflict; duplicates; an attachment from another claim; unrelated mail interleaved | `matter_id`, `group_role`, `related_document_ids`; conflicts registered as defects |

Clean text needs its own degradation ladder for the text-only pipeline, independent of
images (PDF extraction and form flattening damage text even with no scan involved). **Built
(phase 4, `icm/noise/text.py`):** `text_grade` T0–T4, paired on the same claims; labels follow
the damage through a per-character origin map; `clear`, `degraded` and `unreadable` statuses;
completeness and extractability grades; review routing with cause `reporting_incomplete`.
Content noise (layer 1) is built too (`icm/noise/content.py`, `content_noise_rate`): reformatted,
misstated, ambiguous and unknown values on claimant-written documents, printed in text and PDF
alike, labelled as the page states them with the truth in the sidecar.

| Tier | `doc_text` looks like |
|---|---|
| T0 | Clean render, as from a born-digital PDF |
| T1 | PDF text extraction: odd line breaks, repeated headers and footers, page markers |
| T2 | Form flattening: label and value separated, columns interleaved, checkbox glyphs, table rows wrapped |
| T3 | OCR-like: character confusions (0/O, 1/l, 5/S), dropped or merged spaces, broken hyphenation |
| T4 | Heavy: fax header lines, missing lines, garbled fields |

**Noise principle (decided).** Noise never changes the truth of the claim. It changes the
*quality, completeness and extractability* of the information in the document, the way
real submitted mail is degraded by human error, technical failure or the sender simply not
knowing what is needed. The world model stays exact; each document records what it still
supports.

| Cause | Examples | What it does to the document |
|---|---|---|
| Human error | Field left blank, value in the wrong box, typo or transposed digits, wrong date written, unsigned, crossed-out corrections, contradictory entries, illegible handwriting | Information missing, wrong on the page, or ambiguous |
| Technical | Scan skew and speckle, fax compression, OCR confusions, cut-off or missing pages, truncated export, broken encoding, duplicated pages | Information present but degraded or lost |
| Unawareness | Wrong form for the line, required attachment not sent, policy number not known ("see card"), narrative letter instead of a form, lay wording, loss date confused with report date, sent to the wrong insurer | Information never supplied, or supplied in a non-standard place |

Every field in every document carries an **extractability** status with its cause:

| Status | Meaning | Scored label |
|---|---|---|
| `clear` | Stated and readable | the value |
| `degraded` | Stated; readable with effort | the value |
| `misstated` | The page says something other than the truth | what the page says; the true value and the conflict are kept in the sidecar |
| `ambiguous` | Two readings are both defensible | unscored for that row; flagged for review |
| `unreadable` | Was stated; destroyed by capture | unscored for that row; flagged for review |
| `absent` | Never supplied | `null` / `[]`, presence `schema_documented_absence` |

Each document also gets an overall **quality**, **completeness** and **extractability**
grade computed from its fields, and those grades drive the evaluation contract: a document
below the completeness or extractability threshold sets `review_expected` with the reason.
A pipeline is therefore credited for extracting what is there, for leaving empty what is
not, and for sending to review what cannot be trusted — and never penalised for failing to
read what no reader could.

For the image modality, **quality tiers** bundle layer 3 into named presets, and the text
shipped with an image is produced by actually running OCR on it. **Built (phase 4,
`icm/noise/image.py`):** `image_grade` Q2–Q5 with Pillow and NumPy degradation and Tesseract
OCR; labels follow the OCR text by alignment with the clean text; an empty read routes to review
as `empty_document`. Fill noise (layer 2, `icm/noise/fill.py`, `fill_noise_rate`) draws
handwritten entries in four vendored OFL hands, a scrawled signature and a RECEIVED stamp on
paper submissions, as images and fonts that leave the PDF's text exactly `doc_text`; scans add
folds, staples and punch holes. Checkbox marks are not built (the forms have no check boxes yet).

| Tier | Looks like |
|---|---|
| Q1 | Born-digital PDF from a portal |
| Q2 | Clean 300 dpi office scan |
| Q3 | Typical mailroom scan: slight skew, light speckle, a stamp |
| Q4 | Fax or multi-generation photocopy |
| Q5 | Phone photo or badly degraded fax; some fields unreadable |

**Realism guards**

- Default mix is weighted to the middle tiers (T1–T2, Q2–Q4); the worst tier is a minority.
- Noise parameters are sampled per document from distributions, with correlation (a faxed
  document is also bilevel, low-resolution and has a header line), rather than applied
  uniformly.
- `legibility` is computed, not assumed: after degradation each field crop is compared with
  its clean crop, and fields below a threshold are flagged so they are scored separately.
- A calibration step compares image statistics of generated pages with a small sample of
  real scanned mail, if one can be made available (section 14).

---

## 10. Outputs for the mailroom pipeline

The export is the mailroom-dataset row format, so a generated set can be loaded and scored
by mailroom-dojo with no adapter on its side (`icm export-hub` writes the Hub layout its
importer reads).

```
dataset/
  manifest.json              config, seed, generator version, pinned contract, file hashes,
                             coverage per axis (required values and any missing)
  default.jsonl              filename, doc_text, prompt, metadata (one row per document)
  ground_truth.jsonl         the ground-truth columns, gt_fields with gt_presence
  bundles_default.jsonl      one row per claim package, doc_text = its documents' texts
  bundles_ground_truth.jsonl the package's 17 fields merged from its documents
  bundles.jsonl              package composition: documents in order, offsets, pages, PDF
  extended/<doc>.json        Layer B sidecar (spans, as-printed values, defects, world)
  renditions.jsonl           per document: PDF and page images with hashes   (pdf, png)
  pdf/<doc>.pdf              rendered document                                (pdf)
  pages/<doc>/*.png          page images                                      (png)
  claim_files/<package>.pdf  a package's documents' PDFs in order             (pdf)
  defects.jsonl              registry of every injected defect
  [phase 4, to build] grades/<grade>/... degraded text, page images and OCR text per grade
```

**Matter split (decided, phase 3).** The mailroom split rule is `md5(filename) % 10 == 0` →
test. Applied to independent filenames it would scatter one claim's documents across train
and test, leaking the claim. The claim's split is computed once from its matter, and each
document's filename carries a small salt chosen so that its own md5 split equals the matter's
(`icm/export/mailroom.py`, `filename_of`); the rule is unchanged for consumers, and the audit
fails any matter whose documents are not all in one split.

**Claim packages (decided, phase 3).** A claim's documents also ship bundled, the way they
reach a mailroom, so a model reads every form at once (`icm/export/bundles.py`):

- `claim_submission`: what the claimant sends — cover letter, claim form and every
  attachment received, in arrival order; intent `claim_filing`.
- `claim_file`: the whole file, carrier documents included; intent
  `coverage_determination`.

A package's text is its documents' full texts joined by a form feed. Its labels are merged
from its documents' labels with every span shifted into the package text (the determination
and denial reasons are the latest document's; lists are unioned, keywords capped at the
schema's 8). Its PDF is its documents' PDFs in order. The audit re-checks text, offsets,
spans, split and PDF words for every package; `icm export-hub --bundles` exports them.

- `annotation_method = synthetic`, `annotation_source` names this generator and version,
  `source_corpus` is a new corpus key for this suite.
- `expected_subclass` uses the existing closed list where it fits (auto, property). New
  lines carry new subclass keys that are defined only in the mailroom-dojo module
  (section 10a); the frozen sandbox is not changed to know them.
- Filenames are stable and unique so the `md5(filename)` split rule gives a fixed split.
- Tasks supported, each with labels: class and subclass routing, field extraction, intent,
  determination and denial reasons, checklist evidence, review routing, and matter grouping.

---

## 10b. Publication (decided)

The dataset is published on Hugging Face, and this repository is published with it so
anyone can regenerate the set or tailor new claim documents with the same generation and
PDF rendering. Consequences:

- Only our own layouts are used. No licensed blank form, logo or official artwork is
  shipped or rendered, so "bring-your-own-blank" (section 6, mode 2) stays a local option
  and is never part of a release.
- Fonts and any reference data must be redistributable; each is recorded with its licence.
- The release carries a dataset card stating that everything is synthetic, how it was
  generated, the exact generator version and config, and the licence.
- The licences for the code and for the dataset are still to be chosen (section 14).

## 10a. Where it lands: mailroom-dojo and the frozen sandbox (decided)

**Decided:** generated claims are a **separate dataset**, never merged into
mailroom-dataset. Support for it is an **additional module in mailroom-dojo**, the
all-in-one workspace that holds the newest pipeline iterations. **local-mailroom-sandbox
is being frozen** so it can be versioned and kept as the production comparison point; this
plan makes no changes to it.

| Repository | Role for this suite | Changes |
|---|---|---|
| `ideal-claims-machine` | The generator, its templates, audits and the dataset release | all of the build |
| `mailroom-dojo` | Consumes the dataset: vocabularies, label snapshot, coverage, scoring | one new module (below) |
| `local-mailroom-sandbox` | Frozen baseline: the same dataset run through the pinned pipeline and scorer | none |

**The mailroom-dojo module [my call on shape, to be planned in that repository]**

mailroom-dojo is a set of packages with one-way dependencies, versioned vocabularies in
`packages/dictionaries`, and labels as hash-checked snapshots built by importers in
`packages/labels`. The module follows those conventions rather than adding a new mechanism:

- *Vocabulary:* the new claim subclasses (liability, workers' comp, life and any finer
  lines) as a versioned dictionary entry; `claim_type`, `coverage_determination` and
  `insurance_claim_intent` already exist there and are reused unchanged.
- *Labels:* an importer that turns a released dataset into a label snapshot, with its own
  layer name so synthetic labels are never mistaken for hub or reviewed labels.
- *Profile:* a client profile listing the class, fields, field types and vocabularies for
  the synthetic claims set.
- *Coverage and scoring:* reuse the existing coverage report and field-type scorers; the
  coverage axes of section 7 are passed through as row metadata.

It gets its own dated plan in `mailroom-dojo/docs/plans/`, written against that
repository's master design, once this plan is approved.

**Consequences for this build**

- The dataset release is the interface: a versioned, hash-manifested set of files. Neither
  consumer imports generator code, and the generator imports no mailroom code at runtime.
  Contract tests pin the schema and vocabularies by version instead.
- Because the sandbox is frozen, the baseline run only uses what it already understands.
  `claim_type` already covers every line, so field extraction can be compared on the full
  set; scoring of the new subclass keys happens only in mailroom-dojo. (To be confirmed by
  a smoke run in phase 1.)
- Each dataset release records which sandbox version and which mailroom-dojo version it was
  validated against, so later pipeline iterations are compared on identical documents.

---

## 11. Quality assurance of the generator itself

- **Contract tests:** every emitted row validates against `InsuranceClaimExtraction` and
  the empty-field contract; the pinned field types are compared with mailroom-dojo's
  profile when its checkout is present; the verbatim contract of section 3 holds
  (`icm audit`); determination and denial reasons are consistent.
- **Perfect-answer test:** feeding the ground truth back to mailroom-dojo's field scorers
  as a prediction must score 1.0 on every scored field, for documents and both package
  kinds (built: `tests/test_mailroom_dojo.py`). This catches labels the scorer cannot credit.
- **Round-trip test (images):** text read back from the clean PDF must state exactly the
  words of `doc_text`, in order (built, in `icm audit`). Per-field label boxes, and reading
  each as-printed value back from its box, are not built yet (phase 6).
- **Property-based tests:** world invariants (dates ordered, totals sum, checksums valid)
  hold for any seed; an injected defect breaks exactly the invariant it claims to.
- **Double derivation:** outcome engine and independent re-derivation agree on clean data
  and disagree only on registered defects.
- **Determinism test:** same config and seed → identical hashes.
- **Coverage report and realism review:** a contact sheet of sampled pages per cell for a
  human to eyeball; no cell ships unreviewed.

---

## 12. Safety and privacy

These are realistic-looking claim documents, including fraudulent-looking ones, so the
suite must not be able to produce something usable as a real submission.

- All people, policies and identifiers are synthetic and drawn from ranges that cannot be
  real (reserved phone prefixes, never-issued tax-ID ranges, non-routable email domains).
- Carrier, agency and provider names are invented; no real company names or logos. The four
  CMS subclasses (`carrier`, `inpatient`, `outpatient`, `pde`) name `CMS Medicare` and use
  Medicare Summary Notice and Part D wording, to match the mailroom dataset **[owner's decision,
  2026-12-11; an exception to the invented-names rule]**. Their people, NPIs (which fail the
  NPI check digit), NDCs (labeler `00000`) and amounts stay synthetic, the layout is our own,
  and the synthetic margin band stays.
- Police, fire, court and medical attachments name only invented agencies, courts,
  facilities, officers and case numbers, and never reproduce a real seal, badge, caption
  format or official form number. These are the documents most open to misuse, so the
  visible synthetic marking cannot be turned off for them.
- Every output carries synthetic-data provenance in file metadata and the manifest. The
  visible marking is a margin band drawn as an image on every PDF page and page image
  ("SYNTHETIC TEST DOCUMENT — ideal-claims-machine"), mandatory on authority, medical, death
  and court documents **[owner's decision, 2026-12-05; supersedes a text marking]**. It is
  deliberately not part of `doc_text`: the clean text is the pipeline input the labels are
  scored against, and a marking printed into it would be a token no real claim carries. The
  ground-truth rows record `source_corpus`, `annotation_method: synthetic` and
  `matter_construction: synthetic_constructed`. A `default.jsonl` row records
  `metadata.source_dataset` as that same corpus key, and the manifest records the generator
  version and the config. Those fields are the synthetic provenance.
- No real claim data is ever used as a generation source. Real samples, if provided, are
  used only for aggregate calibration statistics and are never committed.

---

## 13. Build phases

Each phase ends with something usable by the mailroom team.

| Phase | Delivers | Done when |
|---|---|---|
| 0 Foundations | Repo skeleton, config, seeding, CLI, local checks (`pytest`; no GitHub Actions; the `scripts/check.sh` wrapper follows with the noise phases), pinned contract versions | `icm generate --config configs/smoke.yaml --out out/smoke` runs and is deterministic |
| 1 Schema and export | Layer A binding, Layer B models, mailroom row exporter, contract and perfect-answer tests | Hand-written fixture rows run through the frozen sandbox and score 1.0 against themselves; mailroom-dojo module planned |
| 2 World + rules | World sampler, rule engine with reason codes, defect registry, double derivation for auto, property and liability | Invariant and double-derivation tests pass over 10k claims |
| 3 First claim files, three renditions | Render engine (layout → PDF, page images, text) and templates for the missing cells: denial, partial-approval and reservation-of-rights letters; adjuster report; liability notice; workers' comp first report; life claimant's statement; plus the core attachments (police report, medical bill, estimate, receipt, cover letter); claim packages | A balanced set covering every `claim_type`, determination and intent value exists as PDF, clean image and clean text; text rows and packages scored and imported in mailroom-dojo; contact sheets reviewed for likeness. **Built**, including the health lines (stack 21), except the frozen-sandbox baseline run, which is superseded by mailroom-dojo as the scorer and stays open only as an optional comparison |
| 4 Noise, all renditions | Content and fill noise; capture noise Q1–Q5 on images with real OCR text; text ladder T1–T4; extractability status and document grades | Paired set at every grade; score drop attributable per grade and field; unreadable fields correctly unscored |
| 5 Full attachment library and claim-file defects | Legal papers, transcripts, medical records, identity and status documents; cross-document conflicts; missing and stray attachments; streams with distractors | Every attachment family renders; claim files import in mailroom-dojo; grouping and review expectations scored. **In progress:** the library is built (20 kinds across authority, medical, costs, correspondence, legal, transcripts, identity and evidence families, with attachment-internal entities in the sidecar); claim-file defects (conflicting, stray and duplicate attachments, routed to review as `boss_conflict` and registered in `file_defects.jsonl`) are built; streams with distractor mail are next |
| 6 Standard form layouts | Structural clones of the standard loss-notice families and of the health professional and institutional forms (our own layouts are built); dental forms; bring-your-own-blank fill | Round-trip test passes on every field of every form |
| 7 Image-input experiments | Image rows and scoring for multimodal models in mailroom-dojo: classification and extraction from page images alone | Text-input and image-input runs compared on identical claims, by quality grade |
| 8 Calibration loop | External comparator suite; realism calibration; failure-driven generation ("more of what the pipeline gets wrong") | Pipeline error analysis feeds back into dataset configs |

Phases 1–3 are the critical path and deliver the first gap-filling dataset as PDFs, images
and text together. Phases 4, 5 and 6 are independent tracks after that; 7 needs 4. Adding a form after
phase 3 should be a template, a field map and a fixture — no engine changes.

**Proposed layout**

```
icm/
  schema/      Layer A binding, Layer B models, label record
  world/       entities, samplers, reference data
  rules/       validity checks, outcome, rederive
  scenarios/   defect injectors + registry
  templates/   forms/, letters/, attachments/ — each <family>/<variant>/{layout, fieldmap, meta}
  packet/      which documents a claim needs; roles and links
  render/      layout → pdf, page images, text; pdf form fill; span and box capture
  noise/       content, fill, text capture, image capture, claim file
  export/      mailroom-dataset rows, sidecars
  audit/       contract tests, coverage report
configs/  tests/  docs/
```

---

## 14. Open questions

Question 1 of revision 1 (what the pipeline consumes) is answered by section 3.
Questions 1 and 2 of revision 2 (where rows go, subclasses for new lines) are decided in
section 10a.

Question 3 of revision 2 (labels under noise) is decided in section 9.

2. *(decided in phase 3: attachments classify as `insurance_claim` with their `group_role`
   and intent `other`, and never label a claimed amount or policy number they do not
   state; recorded for mailroom-dojo in `docs/handoff/mailroom-dojo-requirements.md`,
   item 6.)*
4. **Market.** Which country's insurance conventions the documents follow. Phases 0–2
   assume the United States (dollars, US addresses, US lines of business).
5. **Licences for our own release.** One for the code and one for the dataset. Suggested:
   Apache-2.0 for the code and CC BY 4.0 for the dataset.
6. *(decided: scanned-page input is in scope from phase 3; section 4a.)*
7. **Real samples.** Is any real scanned or received claim mail available internally to
   calibrate noise against?
