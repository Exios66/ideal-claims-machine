# Ideal Claims Machine — design and build plan

**Status:** draft for review · 2026-12-03
**Reference studied:** `Susmita-Dev-04/insurance-claims-synthetic-data-generator` (commit at HEAD, shallow clone)

Items marked **[my call]** are decisions made in this draft that nobody has confirmed yet.
Section 14 lists the questions whose answers would change what gets built.

---

## 1. Intent

Build a generation suite that produces synthetic insurance claim **documents** (not just
claim records) that:

1. are modelled on real, commonly used claim forms and their supporting paperwork;
2. carry a complete, exact ground truth for a small core entity-extraction schema, so every
   page can be labeled, scored and fed to the mailroom pipeline with no human annotation;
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
- Coverage is requested declaratively ("500 auto collision claims, 20% invalid, quality
  tiers 2–4") and reported back as a coverage matrix.
- Each kind of variance is an independent, recorded dial, so a pipeline failure can be
  attributed to a cause.

### Non-goals

- No extraction model, OCR engine or mailroom pipeline in this repository; it produces their
  inputs and scores their outputs.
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

## 3. Approaches considered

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
| 4 Render | document plan → clean PDF + label record with boxes | Label is written by the same code that places the text |
| 5 Fill noise | clean → "as filled" | Changes what is on the page; label records both canonical and as-printed value |
| 6 Capture noise | as-filled → scanned/faxed/photographed image | Geometric changes are applied to boxes too; each field gets a legibility flag |
| 7 Export | label records → pipeline formats | One canonical format, several derived ones |
| 8 Score & QA | predictions + labels → metrics; dataset → coverage report | Same code scores the mailroom pipeline and audits the generator |

**Stack [my call]:** Python 3.12; pydantic v2 models as the single schema source (exported
as JSON Schema); HTML/CSS templates rendered to PDF with headless Chromium, which gives
exact text boxes from the DOM; fillable-PDF path via `pypdf` for real blank forms;
OpenCV + Augraphy for capture noise; Typer CLI; pytest + Hypothesis. No web app, no database.

---

## 5. The core extraction schema (built first)

Three tiers. Tier 1 is what makes a claim a claim and must be present in the label of every
claim-initiating document; it is deliberately small.

**Tier 1 — universal core (about 25 fields)**

| Group | Fields |
|---|---|
| Document | `doc_type`, `form_id` (e.g. template family + edition), `page_count` |
| Claim | `claim_number`, `policy_number`, `line_of_business`, `claim_type` (peril / cause) |
| Dates | `date_of_loss`, `date_reported`, `date_signed`, `policy_effective`, `policy_expiration` |
| Insured | `insured_name`, `insured_address`, `insured_phone`, `insured_dob_or_tax_id` |
| Claimant | `claimant_name`, `claimant_relationship`, `claimant_contact` |
| Carrier / agency | `carrier_name`, `agency_name`, `adjuster_name` |
| Loss | `loss_location`, `loss_description` |
| Money | `amount_claimed`, `currency` |
| Attestation | `signature_present`, `fraud_warning_acknowledged` |

**Tier 2 — line-of-business extensions** (each a small fixed set)

- Auto: VIN, year/make/model, plate, driver name and licence, other-party vehicle and
  insurer, police report number, injuries yes/no.
- Property: property address, cause of loss, mortgagee, damaged-items table, date premises
  secured, authority contacted.
- Health / dental: patient, subscriber and member ID, group number, provider name and NPI,
  diagnosis codes, service lines (date, procedure code, modifier, units, charge), total
  charge, amount paid, facility type.
- Workers' compensation: employer, employee, job title, injury date and time, body part,
  nature of injury, wage, last day worked, return-to-work date.
- Life / disability: decedent or claimant, date and cause of death or disability onset,
  beneficiary, attending physician, payment election.
- Liability: occurrence description, injured party, witness, property damaged.

**Tier 3 — line items and free text:** repeating rows (estimate lines, service lines,
inventory of loss) and narrative fields.

**Every labeled field instance records**

```json
{
  "field": "date_of_loss",
  "canonical": "2026-03-14",
  "as_printed": "3/14/26",
  "page": 1, "bbox": [412, 233, 498, 251],
  "fill_mode": "handwritten",
  "legibility": "degraded",
  "defects": ["ambiguous_date_format"],
  "source_entity": "loss.date"
}
```

`canonical` is what a perfect extractor should normalise to; `as_printed` is what is
literally on the page; `legibility` (`clear` / `degraded` / `unreadable` / `absent`) says
whether a model can fairly be expected to recover it. Scoring uses all three, so a model is
not punished for failing to read a field that was faxed into a black bar.

**Claim-level labels** (attached to the packet, not a page): `validity`, `validity_reasons[]`
(reason codes), `outcome`, `approved_amount`, `routing_queue`, `priority`, `fraud_score`,
`missing_documents[]`, `cross_document_conflicts[]`.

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
| Health | CMS-1500 (professional), UB-04 (institutional) | Itemised bill, EOB, referral/authorisation, medical records cover |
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

## 7. Coverage map

A dataset is specified as a distribution over these axes; the generator reports the
achieved matrix and fails the run if a requested cell is empty.

| Axis | Values (initial) |
|---|---|
| Line of business | auto, property (home/commercial), general liability, workers' comp, health professional, health institutional, dental, life, disability, travel |
| Claim type / peril | per line: e.g. collision, theft, glass, hail, fire, water, wind, burglary, slip-and-fall, strain injury, inpatient, outpatient, death, short-term disability … |
| Document type | section 6 |
| Template variant | family × edition × carrier skin × mode |
| Validity | valid; invalid for a labeled reason; indeterminate (needs information) |
| Outcome | pay in full, partial pay, deny, refer to special investigation, request documents, duplicate-close, reopen |
| Fill mode | typed, printed-from-system, handwritten, mixed |
| Quality tier | Q1–Q5 (section 9) |
| Packet shape | single form; form + attachments; multi-claim batch; mixed with unrelated mail |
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
| 4 Packet | Pages out of order, upside-down, duplicated or missing; blank separator pages; unrelated documents mixed in; fax header lines; several claims in one envelope | Page-level labels: order, orientation, document boundaries |

**Quality tiers** bundle layer 3 into named presets so results are comparable:

| Tier | Looks like |
|---|---|
| Q1 | Born-digital PDF from a portal |
| Q2 | Clean 300 dpi office scan |
| Q3 | Typical mailroom scan: slight skew, light speckle, a stamp |
| Q4 | Fax or multi-generation photocopy |
| Q5 | Phone photo or badly degraded fax; some fields unreadable |

**Realism guards**

- Default mix is weighted to Q2–Q4; Q5 is a minority.
- Noise parameters are sampled per document from distributions, with correlation (a faxed
  document is also bilevel, low-resolution and has a header line), rather than applied
  uniformly.
- `legibility` is computed, not assumed: after degradation each field crop is compared with
  its clean crop, and fields below a threshold are flagged so they are scored separately.
- A calibration step compares image statistics of generated pages with a small sample of
  real scanned mail, if one can be made available (section 14).

---

## 10. Outputs for the mailroom pipeline

Per dataset:

```
dataset/
  manifest.json            config, seed, generator version, coverage matrix
  claims.jsonl             one claim world + claim-level labels per line
  packets/<packet_id>/
    packet.pdf | pages/*.png | message.eml
    packet.json            page order, document boundaries, doc types
    docs/<doc_id>.json     field labels (section 5)
  defects.jsonl            registry of every injected defect
  exports/                 derived formats
```

The tasks this supports, each with labels: document classification; packet splitting and
page ordering; key-value extraction; line-item extraction; cross-document consistency;
validity and outcome prediction; routing.

Exports are thin converters from the canonical label record to whatever the pipeline and
labeling tools consume (token-level tags, question-answer pairs, a labeling-tool import).
Which ones to build first depends on the answer to question 1 in section 14.

**Scoring harness:** field-level exact match on `canonical`, normalised match (dates,
money, names), string similarity for free text, box overlap where the pipeline returns
positions, line-item matching, and classification/splitting metrics — all broken down by
every coverage axis and by `legibility`, so results read as "auto loss notices, Q4,
handwritten: date_of_loss 81%".

---

## 11. Quality assurance of the generator itself

- **Schema tests:** every emitted record validates; every template's field map covers its
  required Tier 1 fields.
- **Round-trip test:** for Q1 output, text read back from the PDF inside each label box
  must equal `as_printed`. This is the test that guarantees labels match pages.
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
- Carrier, agency and provider names are invented; no real company names or logos.
- Every output carries synthetic-data provenance in file metadata and the manifest; a
  visible "SYNTHETIC — NOT A CLAIM" marking is on by default and is a recorded dial that can
  be turned off only for training sets **[my call]**.
- No real claim data is ever used as a generation source. Real samples, if provided, are
  used only for aggregate calibration statistics and are never committed.

---

## 13. Build phases

Each phase ends with something usable by the mailroom team.

| Phase | Delivers | Done when |
|---|---|---|
| 0 Foundations | Repo skeleton, config, seeding, CLI, CI | `icm generate --config smoke.yaml` runs and is deterministic |
| 1 Core schema | Tier 1 + auto and property Tier 2 models, label record, JSON Schema, scoring harness skeleton | Schemas published; scorer runs on hand-written fixtures |
| 2 World + validity | World sampler, rule engine, defect registry, double derivation for auto and property | Invariant and double-derivation tests pass over 10k claims |
| 3 First templates | Structural clones of auto and property loss notices + repair estimate + cover letter, Q1 only | Round-trip test passes on every field |
| 4 Noise | Layers 1–3, quality tiers, box transforms, legibility | Labeled Q1–Q5 set of 1k packets; contact sheets reviewed |
| 5 Packets | Layer 4, packet planner, splitting/ordering labels, exports | First end-to-end run through the mailroom pipeline, scored by cell |
| 6 Health family | CMS-1500, UB-04, dental, EOB, itemised bill; code tables | Same gates as phases 3–4 for the new forms |
| 7 Remaining lines | Workers' comp, liability, life/disability, travel; public-form fill and bring-your-own-blank modes | Coverage matrix has no empty cell in the agreed scope |
| 8 Calibration loop | Realism calibration, failure-driven generation ("more of what the pipeline gets wrong") | Pipeline error analysis feeds back into dataset configs |

Phases 1–3 are the critical path; 6 and 7 can run in parallel once 5 is done. Adding a form
after phase 5 should be a template, a field map and a fixture — no engine changes.

**Proposed layout**

```
icm/
  schema/      core, extensions, label record
  world/       entities, samplers, reference data
  rules/       validity checks, outcome, rederive
  scenarios/   defect injectors + registry
  templates/   <family>/<variant>/{layout.html, fieldmap.yaml, meta.yaml}
  render/      html→pdf, pdf form fill, box capture
  noise/       content, fill, capture, packet
  export/      canonical + converters
  score/       metrics, coverage report
configs/  tests/  docs/
```

---

## 14. Open questions

1. **What does the mailroom pipeline consume and emit today?** Field names, label format,
   whether it uses positions, whether it works on packets or single documents. If a schema
   already exists, section 5 should map onto it rather than replace it.
2. **Market.** US forms are assumed because the well-known standard claim forms are US
   ones. The reference repository is India-based. Which markets matter?
3. **Form licences.** Does the organisation hold licences for the copyrighted form
   families, and will generated data stay internal? This decides how much is built as
   structural clones versus real blanks.
4. **Line priority.** Auto and property are proposed first, then health. Is that the order
   the coverage map needs?
5. **Real samples.** Is there any real scanned mail (even a few hundred pages, internal
   only) available to calibrate noise against?
6. **"This repository, and similar like it."** Should the plan also cover adapting other
   existing generators into this suite, and if so which ones?
