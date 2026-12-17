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

Phases 0–3 of the plan are built (the health lines included), and phase 4 has its text
and scan grades:

| Built | Not yet built |
|---|---|
| Seeded, reproducible generation and a CLI | Structural clones of standard health forms, dental forms (phase 6) |
| The mailroom's 17-field claim schema, checked against mailroom-dojo | Checkbox marks; a calibration against real scanned mail (phase 4 extras) |
| Claim worlds for auto, property, liability, workers' comp, life, travel, two commercial health forms and the four CMS Medicare records | |
| Rule engine with reason codes, checked by an independent re-derivation | The Hugging Face release and the mailroom-dojo module |
| 11 registered defect kinds, each producing a known outcome | |
| Claim files: claim form, 20 attachment kinds, adjuster's report, letters | |
| Claim-file defects: conflicting, stray and duplicate attachments | |
| Every document as text, PDF and page images, labelled by construction | |
| Coverage per axis, with required values that fail a run when empty | |
| Dev, calibration and held-out sets in dojo's split format, and coverage against its corpus | |
| The Digital Forensics Expert's expected attachment triage and archive packages | |
| The `other` bin: invoices, junk mail, hard positives, boundary pairs, triage, and the primer | |
| Correspondence: all nine subclasses as threads, typed and handwritten | |
| The balance set: correspondence 30 / 40 / 40 per subclass, the other bin, defective claim files | |
| Foreign mail in claim envelopes and panning seeds in correspondence threads | |
| Export in the mailroom row format and the Hub layout, plus an audit | |
| Text grades T1–T4 with labels that follow the damage, paired on the same claims | |
| Scan grades Q2–Q5: degraded page images and the text OCR reads from them | |
| Content noise: claimant slips, reformatted, ambiguous and unknown values | |
| Fill noise: handwritten entries, signatures, RECEIVED stamps; folds, staples, punch holes on scans | |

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
| `dfe.jsonl` | The Digital Forensics Expert's expected triage of every attachment: kind, key facts, flags, disposition (below) |
| `packages.jsonl` | One archive package per claim file: the claim form as parent, its attachments nested under it |
| `splits/<split_id>/` | With `splits`: the dev, calibration and held-out assignments in dojo's split format |
| `other_bin.jsonl` | With `other_mail`: for every non-claim document, what routing and triage of the `other` bin must do |

## Subclasses

Every line of business maps to one `expected_subclass` token (`contract.SUBCLASS_BY_LINE`), and
`lob_weights` may name any of them. `configs/subclasses.yaml` builds all twelve and requires
every one to appear.

| Line | Subclass | Documents | Notes |
|---|---|---|---|
| `auto` | `auto` | claim form, repair estimate, photos | |
| `property` | `property` | claim form, contractor estimate, photos | |
| `liability` | `liability` | claim form, incident report | |
| `workers_comp` | `workers_comp` | claim form, medical bill, wage statement | |
| `life` | `life` | claim form, death certificate, beneficiary form | |
| `travel` | `travel` | claim form, receipts, itinerary | `claim_type` `other` |
| `health_professional` | `health_professional` | professional claim form, medical bill, optional physician's report | Invented carriers, ICD-10-CM codes; our own layout, not a CMS-1500 clone |
| `health_institutional` | `health_institutional` | institutional claim form, medical bill, optional physician's report | As above |
| `medicare_carrier` | `carrier` | Medicare Summary Notice, Part B (physician/supplier) | CMS Medicare, as in the mailroom dataset (owner's decision, 2026-12-11) |
| `medicare_outpatient` | `outpatient` | Medicare Summary Notice, Part B (outpatient facility) | as above |
| `medicare_inpatient` | `inpatient` | Medicare Summary Notice, Part A (inpatient stay) | as above |
| `medicare_pde` | `pde` | Medicare Part D pharmacy statement | as above |

The four Medicare lines are one record each, not claim files: always approved, one document, no
cover letter, no defects, no packages, no DFE or foreign rows. They are labelled as the dataset
labels its CMS rows (`claim_type` `health`, `intent` `claim_data_record`, `adjuster` and
`denial_reasons` documented absent), so dojo scores them with its `cms_desynpuf` variant, and the
audit checks that variant's rules. The people, identifiers and amounts stay synthetic: NPIs fail
the NPI check digit, NDC labelers are `00000`, and the layout is our own, under the mandatory
synthetic margin band.

## Claim files

Each claim is a file of related documents sharing a `matter_id`, in the order they arrive:

| Document | `group_role` | `intent` |
|---|---|---|
| Cover letter from the claimant (half of claims) | `cover_letter` | `claim_filing` |
| Notice of loss; employer's first report of injury (workers' comp); claimant's statement (life) | `claim_form` | `claim_filing` |
| Attachments the claim calls for, when received: police or fire report, business incident report, itemised medical bill, repair or contractor estimate, receipts, contents inventory, photo sheet, wage statement, travel itinerary, death certificate, beneficiary designation | the attachment kind | `other` |
| Optional documents some claimants send: declarations page, recorded statement transcript, sworn proof of loss, attorney letter of representation, physician's report, summons and complaint, demand letter | the attachment kind | `other` |
| Adjuster's report, on most claims that reached the amount review | `adjuster_report` | `loss_report` |
| Reservation of rights, on claims held for investigation | `reservation_of_rights` | `coverage_determination` |
| Determination letter | `determination_letter` | `coverage_determination` |

Every document is labelled with only what it prints. An attachment labels the policy number
only when it is about the policy (declarations, beneficiary designation, contents inventory,
proof of loss), and an amount claimed only when it claims one (demand letter, sworn proof of
loss): an estimate states costs, not a claim. Only letters label a determination. Each
attachment's own entities (report and case numbers, officers, providers, courts, speakers,
articles and wages) are sidecar truth in `extended.jsonl` (`attachment_entities`), unscored.
Optional documents are never required, so the rules never read them, and the claim form lists
every document sent. Documents that speak for the claim value all seven core v4 fields.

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
builds a browsable view of every document beside its routing and labels (`--pdfs` adds the
PDFs and a contact sheet): claim files, the other bin and correspondence, filtered by class,
subclass, set, typed or handwritten and forensic flag, with each claim file's nested archive
package (the claim form, its attachments with their flags and dispositions, the carrier's
documents, the detached).

## Text grades

`text_grade` (or `icm generate --text-grade`) degrades every document's text the way text is
damaged on its way to a pipeline (spec section 9), without changing the claim:

| Grade | `doc_text` looks like |
|---|---|
| T0 | clean, as from a born-digital PDF (the default) |
| T1 | PDF text extraction: lines re-wrapped, page footers, a repeated header |
| T2 | form flattening: labels and values on separate lines, indentation lost, bullets as ☐ |
| T3 | OCR-like: 0/O, 1/l, 5/S, m/rn confusions, dropped and doubled spaces, hyphenation |
| T4 | heavy: a fax header, lines lost and garbled, more confusions |

The same config at each grade gives a **paired set**: identical claims, documents, filenames,
splits and packages; only the text and its labels differ, so a score drop is attributable to the
grade. Each character keeps the index of the clean character it came from, so every label span
is re-mapped onto the damaged text and the field graded:

- `clear`: still printed exactly; scored as usual.
- `degraded`: damaged but readable (most of its characters survive); the **true** value is
  scored, `as_printed` holds the damaged text and `canonical` what it was.
- `unreadable`: lost or garbled; `gt_presence` is `pending_annotation`, so the field is left
  unscored (dojo's Hub importer reads it as unlabelled).

A document that loses a core field, or more than a fifth of what it states, is routed to review
(`review_expected: "true"`, `expected_stage: review`, `review_reason: reporting_incomplete`). A
package still states a field if any of its documents does. Each document's sidecar records
the edit parameters, the field statuses and its completeness and extractability grades
(`extended.jsonl`, `text_noise`). Text grades apply to the text rendition only; PDFs and page
images are rendered at T0.

## Scan grades

`image_grade` (or `--image-grade`, with renditions `text,pdf,png`) ships each page as a scan and
makes `doc_text` what OCR actually reads from it (the `tesseract` binary, version recorded in
the manifest):

| Grade | Pages look like |
|---|---|
| Q1 | born-digital (the default; the text is the clean text) |
| Q2 | a clean 300 dpi office scan: slight tilt, paper tone, sensor noise |
| Q3 | a mailroom scan at 200 dpi: skew, light blur, speckle |
| Q4 | a fax: bilevel, about 200 dpi (half that vertically in standard mode), streaks |
| Q5 | a phone photo: tilt, uneven light, blur, heavy compression |

The PDF is still the born-digital document (its `renditions.jsonl` record keeps the clean text it
states); the page images under `pages/<doc>/<grade>/` are the scans. Labels follow the OCR text
by aligning it with the clean text and are graded as for text grades; a value OCR read in another
column is found where it is. A page OCR cannot read at all routes its document to review as an
`empty_document`. OCR reads a twin of each page with the marking band blanked, degraded with the
same draws, so the band never becomes text.

## Content noise

`content_noise_rate` is the chance that each field a claimant writes (on the cover letter or
claim form: claim and policy numbers, insured, dates, amount) is written wrongly or unclearly.
It is applied to the layout before rendering, so the text and the PDF print the same thing, and
it combines with any text or scan grade. The claim itself never changes.

| Kind | On the page | Label |
|---|---|---|
| `reformat` | `10/29/2026`, `October 29, 2026`, `USD 4,072.38` | the true value, status `degraded` |
| `misstate` | a typo, transposed digits, a wrong year | what the page says, status `misstated` |
| `ambiguous` | two readings, e.g. `TC-00123775 / TC-00123757` | unscored (`pending_annotation`) |
| `unknown` | the policy number as "See card" | absent |

The sidecar keeps each change with the true value (`extended.jsonl`, `content_noise`). A lost
core field (ambiguous or unknown) routes the document to review. A package states what most of
its documents say; documents that disagree evenly make the field ambiguous.

## Claim-file defects

`file_defect_rate` is the chance that a claim file arrives with one defect of the file itself.
The claim, its rules and its decision never change.

| Kind | What happens | Labels and routing |
|---|---|---|
| `conflict` | one attachment states a date of loss, the insured's name or an amount that disagrees with the rest of the file | labelled as its page states it (`misstated`); review, cause `boss_conflict` |
| `stray` | an attachment from another claim is in the envelope | labelled with what it states; review, `boss_conflict`; never a vote in the package's labels |
| `duplicate` | an attachment arrives twice | the copy is labelled like the original; the sidecar names the original |

A package holding a conflicting or stray document goes to review as `boss_conflict` too; where
two documents of a package disagree with no majority, the field is ambiguous (unscored). Each
defect is registered in `file_defects.jsonl` and on the documents it touched
(`extended.jsonl`, `file_defect`).

**Foreign documents.** With `foreign_document_rate`, a claim file's envelope also holds one piece
of unrelated mail (a marketing mailer, a newsletter, another vendor's invoice, a shipping notice)
among the attachments. It is labelled as what it is, a document of class `other` with its own
fields and triage, in a matter of its own (`ICM-FOREIGN-...`) and the claim file's set. The claim's
package lists it under `foreign`: flag `foreign_document`, disposition `detach`, `route_to: other`,
and `after_position`, the claim-file document it follows. The claim and its bundles never change.

## Attachment triage (the Digital Forensics Expert)

A claim file carries far more than a claim form: police and fire reports, estimates, bills,
statements, court papers. The Digital Forensics Expert (DFE), a proposed mailroom-dojo agent,
assists the insurance claims specialist with them. `dfe.jsonl` is what it is expected to report,
one row per attachment:

- `attachment_kind`: one of the 20 attachment kinds.
- `key_facts`: each with `name`, `value`, `type`, `importance` (`core` or `supporting`),
  `supports` (the claim field it bears on: a police report's date supports `date_of_loss`, an
  estimate's total supports `claimed_amount`), and `spans` and `as_printed`, verbatim in the
  attachment's `doc_text`. They come from two places: the claim fields the attachment prints,
  and the attachment's own facts (report and case numbers, officers, providers, courts, totals;
  the table is `icm/classes/attachment.py`). Text or scan noise that destroys a fact moves it
  to `facts_not_legible`; nothing is expected that the page no longer shows.
- `relation`: the claim it belongs to and its place in the file.
- `flags` and `disposition`, from the claim-file defects:

  | Defect | Flags | Disposition |
  |---|---|---|
  | conflicting attachment | `date_conflict`, `identity_conflict` or `amount_conflict` | `review` |
  | stray attachment | `stray` (and the claim it belongs to) | `detach` |
  | duplicate attachment | `duplicate` (and `duplicate_of`) | `drop_duplicate` |
  | none | | `keep` |

`packages.jsonl` is the archive package the archivist should store for each claim file: the
claim form as the parent with its fields, the attachments nested under it with the claim fields
each supports, the cover letter, the carrier's documents, and what was detached. It places
every document of the file exactly once, the same documents as the `claim_file` bundle.

The proposed `attachment/core.v1` schema (`attachment_kind`, `key_facts`, `flags`,
`disposition`) scores every expected answer 1.0 under dojo's own scorer, with every fact
verified in the text (`tests/test_mailroom_dojo.py`).

## The `other` bin

`other` is classification's last resort: a document goes there only when it fails the
definition of every named class, and a partial fit goes to that class with review. What lands
there is still scored. An `other_mail` block writes the bin's documents beside the claims:

```yaml
other_mail:
  n_matters: 150          # matters of non-claim mail
  kind_weights: {}        # share per kind; default: invoices the largest share
  hard_positive_rate: 0.2 # must-not-be-other documents
  pair_rate: 0.35         # invoices arriving with their dunning letter
```

| Group | Documents | Class | Triage if found in the bin |
|---|---|---|---|
| must be other | invoice (vendor, past due, utility: held-out only), receipt, account statement, purchase order, packing slip, marketing, newsletter, spam, phishing-style email, blank or illegible page, personal note, other | `other` | `archive`, `discard_spam` or `review` |
| must not be other | a terse claim note; an email quoting an invoice | `insurance_claim`, `correspondence` | `reclaim` to its class |
| boundary pair | an invoice and its dunning letter, one matter | `other` + `correspondence` (`demand`) | the letter is reclaimed |

An `other` document is labelled against the proposed `other/core.v1`: `other_kind`, `issuer`,
`recipient`, `document_date`, `reference_number`, `total_amount`, `due_date`, `key_facts` (what
it states that no schema asks for), `triage_action`, `reclaim_class`, `subject_matter`,
`keywords`. It routes to `digital_forensics_expert`, who owns the bin.
`other_bin.jsonl` records each document's calibration group and expected triage. Every vendor
and brand is invented, every link a reserved `.example` domain, and a phishing-style message has
no working form: it exists to train the discard decision.

`icm primer <dataset> --out <dir>` writes the bin's templates catalog
(`other-templates.json`, read by the `other_templates` tool), the attachment catalog for the
DFE (`attachment-templates.json`) and `other-bin-primer.md`. Both are generated from the
template registries, with examples from the `dev` set only. `configs/other-bin.yaml` is an
example.

## Correspondence

A `correspondence_mail` block writes typed correspondence for all nine subclasses of dojo's
`correspondence` class, as threads that share a matter, a set and `related_document_ids`:

```yaml
correspondence_mail:
  n_matters: 240        # threads
  scenario_weights: {}  # share per scenario; the default gives each subclass the same share
```

| Scenario | Thread |
|---|---|
| vendor dispute | email, letter, demand, attorney demand (one amount throughout) |
| kickoff | memo, meeting request, email (internal) |
| policy change | memo, notice |
| launch | email, press release |
| courtesy | a thank-you, condolence or out-of-office note (`other`) |
| single | a letter, demand, attorney demand, memo, meeting request, notice or press release alone |

Every field is labelled by construction: `sender`, `recipient`, `communication_date` and the
subject line (`subject_matter`) where they print; `additional_recipients` the printed Cc or
optional attendees; `action_items` the printed next steps; `demand_amount` on demands only, where
it prints; `urgency` from a printed cue (a deadline, URGENT, CRITICAL, an embargo) drawn so no
value holds 90% of a subclass; `intent` in dojo's vocabulary. A forwarded email is drawn only for
held-out matters. Every organization, firm and person is invented, and mail domains are reserved
`.example` names. `configs/correspondence.yaml` is an example; `icm generate --correspondence N`
overrides the count.

**Topic and tone.** Every correspondence document is also labelled with `content_topic` (11 values,
such as `energy_market`, `legal_contracts`, `scheduling`) and `sentiment_label` (`neutral`,
`positive`, `negative`). Both are fields of dojo's mailroom-dataset profile that its scoring does
not score yet, so the generator labels them but they are not among the 11 scored fields. The topic
is fixed by what the document is about, never drawn on its own, and every topic comes with a printed
cue; the tone is drawn per thread document from the tones it allows (a thread's demands and a vendor
dispute are negative; a kickoff or launch document and a press release are positive or neutral) and
printed as one sentence after the body line, with no sentence for a neutral tone. The sentences are
keyed by context (`dispute`, `project`, `announcement`, `general`), so the wording of a delay or of
disappointment is only ever printed by a dispute's documents. Courtesy notes carry their tone
in their body. Single memos, notices and press releases draw a subject area, so the energy, IT,
regulatory and announcement topics occur (a launch's press release is `marketing_clients`, a
stand-alone one is that or a company announcement). The evidence for both is printed in the document and recorded in the extended row's
`label_evidence` (the topic's `cue` and the tone's `sentence`); `icm audit` checks that it is
there, and that the label is one the generator can produce from it (the sentence is one of the tone's
lines, the cue one the topic prints). At T1-T4 and Q2-Q5 the cue and sentence may not survive in
`doc_text`; the audit checks them against the clean text where it is kept (T0/Q1 `doc_text`, Q2-Q5
`clean_text`), and the labels stay populated at every grade. Text and scan damage never relabel
either field. A cue states its own document's topic but can also appear in sibling documents of the
same thread (a kickoff memo prints "kickoff meeting", the meeting request's cue). **Convention:** the
Hub snapshot's annotators use `general_business` as a catch-all (its demands are mostly
`general_business`; here they are `finance_earnings`), so dojo may want to remap before admitting the
fields to scoring. The invoice email and dunning letter of
the other bin are `finance_earnings`, `neutral`, with no new text.

**Panning seeds.** With `correspondence_mail.panning_seed_rate`, a thread also carries one document
of class `other` after its first document: the vendor's invoice or statement in a dispute, a
newsletter in a kickoff, a personal note beside the thank-you notes. Routing must leave it in the
`other` bin however correspondence-like its neighbours are (calibration group `panning_seed`, with
its kind's triage in `other_bin.jsonl`). The thread's own documents are unchanged.
`configs/foreign-panning.yaml` renders a small set with foreign documents and panning seeds.

### Handwritten correspondence

A share of the letters, demands, memos and notes (`other`) in a thread is written by hand
(`handwritten_rate`, default 0.2):

| Subclass | Handwritten layout | Paper |
|---|---|---|
| `letter` | a personal letter | lined |
| `demand` | a demand for payment from a person, not a billing office | lined |
| `memo` | a reply scrawled on a memo pad | memo pad |
| `other` | a thank-you or sympathy note | notecard |

Each page is written throughout in one of four vendored OFL hands, in one ink, signed with a
scrawl and stamped RECEIVED on arrival (`icm.noise.fill`). One hand is drawn only for held-out
matters. Labels are by construction, as for typed mail. The hand is the page's look, never its
words: the PDF states exactly `doc_text`. At a scanned grade OCR reads the hand, the labels follow
what it read, and a page OCR cannot read goes to review. `extended.jsonl` records `handwritten`,
`hand` and `paper` under `expectations`. `configs/handwritten.yaml` renders an example.

## Experiment sets

A `splits` block assigns every matter (a claim file, every document and package in it) to one
named set, in mailroom-dojo's split format, so a generated set is evaluated the way the real one is:

```yaml
splits:
  split_id: icm-v1                                   # one sealed draw; a new draw gets a new id
  sets: {dev: 0.3, calibration: 0.35, heldout: 0.35} # exact shares of the matters
```

- **A matter is never split.** Its documents share text, so they share a set.
- **The sealed set is `test`.** `heldout` maps to the Hub's `test` split, every other set to
  `train`; without `splits` the mailroom rule (`md5(filename) % 10`) applies unchanged.
- **Held-out looks are new.** Held-out matters draw their carrier colours from palettes no other
  set uses, so a held-out score measures layouts a tuned prompt has not seen.
- **dojo imports it.** `splits/<split_id>/assignments.jsonl` (`mailroom.experiment_split/v1`,
  the runbook-v2 columns) and its source manifest are what `mailroom-labels import-splits`
  reads. `icm export-hub` writes the split cut to the rows it exports, so it checks against that
  Hub revision's index.

`icm coverage <dataset> --baseline <runbook-v2 assignments.jsonl>` puts the generated documents
beside the real corpus per class, subclass and set, with each field's evidence (the share
valued, and the share of a label's most frequent value). `--floor N` and `--max-dominant X`
make it exit 1 when a cell is short or one label value dominates; both can be given per class
and set instead (`--floor correspondence/dev=30 --floor other=1 --max-dominant
correspondence=0.9`, the most specific key winning). `configs/splits.yaml` is an example.

### The balance set

`configs/mailroom-balance.yaml` is the set written for the mailroom corpus's gaps (sets 3 : 4 : 4):

| Stream | Per set (dev / calibration / held-out) |
|---|---|
| Correspondence | every subclass at least 30 / 40 / 40 documents, about a fifth handwritten; `urgency`'s top value 0.50 (corpus 0.884), `demand_amount` valued on 0.23 (corpus 0) |
| The other bin | about 120 / 160 / 155 `other` documents, invoices first; 40–60 must-not-be-other and 20–40 boundary pairs per set |
| Claim files | 300, about 3 in 10 with file defects and 15 in 100 with foreign mail in the envelope, for the DFE |
| Panning seeds | an `other` document in about 15 in 100 correspondence threads (37 / 59 / 70) |

`scripts/check.sh` checks its floors with `icm coverage`. Synthetic documents add to the corpus;
they never replace real ones.

## Releases

A release is a generated set captured so that anyone can regenerate it and prove they got the same
bytes. `releases/<name>/` holds its config, `release.json` and `DATASET_CARD.md`; the data itself is
regenerated, not committed.

```bash
icm release build releases/ideal-claims-mailroom-v1/config.yaml \
    --out out/releases/ideal-claims-mailroom-v1 --record releases/ideal-claims-mailroom-v1 \
    --dojo ../mailroom-dojo --licence CC-BY-4.0
icm release verify releases/ideal-claims-mailroom-v1/release.json             # data: text only, any machine
icm release verify releases/ideal-claims-mailroom-v1/release.json --renders   # and the PDFs
icm release verify releases/ideal-claims-mailroom-v1/release.json --data DIR  # a copy you already have
icm release pack out/releases/ideal-claims-mailroom-v1 --dest out/packed     # archives for publishing
```

`build` refuses uncommitted changes under `icm/` (or `pyproject.toml`) and a dataset `icm audit`
faults. It records the generator's commit and the tree of `icm/`, the config text and its sha256,
the Python, Playwright, Chromium, pypdfium2, pypdf and Pillow versions, the mailroom contract pin,
the licence (`--licence`, an SPDX identifier; none is granted without it), every file's sha256 and
size, counts per class, subclass and set, and two digests:

- **data** (rows, labels, claims, expectations, set assignments): these depend only on the
  generator and the config, so a text-only regeneration on any machine reproduces them exactly;
- **renderer-dependent** (PDFs, claim files, `renditions.jsonl`, the page ranges in
  `bundles.jsonl`, and `manifest.json`, which hashes them): these also need the same Chromium.
  In a scanned set (an image grade other than Q1) every file is renderer-dependent, since its text
  is OCR; a set with fill noise or a scanned grade is always verified with its renders.

`--dojo <mailroom-dojo checkout>` also imports the set with dojo's own Hub importer and role parser
(single documents and claim packages; every field parsed, every text verified, every role placed),
scores every document's and package's ground truth, fed back as the answer, with dojo's scorer
(1.0 with every value verified, on the full profile and on the class's core schema), lists the
subclasses dojo's profile does not know yet, and records that commit as `validated_against`. Nothing reads the clock: two builds of one commit
and config write the same `release.json`. A release is regenerated from its own commit
(`git checkout <commit>`); later generator changes may change its bytes, and `scripts/check.sh`
says whether the current generator still reproduces each release.

`pack` writes `<name>-data.tar.gz` (the data files, `release.json`, the card and `config.yaml`),
`<name>-renders.tar.gz` (the renderer-dependent files) and `SHA256SUMS`. The archives are
reproducible: sorted members, zero times and owners, and a gzip header with no name or time.
`verify --data` on an unpacked data archive checks the data; unpack both for the whole set.

`scripts/publish-release.sh <name>` publishes a committed release as a GitHub release of the same
name, from your own machine with `gh` signed in (a cloud session may not create releases). From a
clean, pushed checkout whose `icm/` is the release's, it regenerates the set, checks every file
against `releases/<name>/release.json`, packs, creates the release with the archives,
`SHA256SUMS` and `releases/<name>/RELEASE_NOTES.md`, and downloads each asset back to check it.
If your Chromium draws other PDF bytes it stops and says so; `--data-only` then publishes the data
archive alone, which is the same on every machine.

| Release | What | Documents | Data digest |
|---|---|---|---|
| [`ideal-claims-mailroom-v1`](releases/ideal-claims-mailroom-v1/DATASET_CARD.md) | the balance set with PDFs, split `icm-v1`, CC BY 4.0 | 4,091: 1,811 in 300 claim files, 1,626 correspondence, 654 `other` | `de8df2cb2200…` |

Its data is 34 MB and regenerates in seconds; with its PDFs it is about 490 MB and takes about two
minutes. It was validated against mailroom-dojo `staging` (`e69dd93`), and its perfect answers also
score 1.0 under the pinned `159500e`. It is published as a GitHub release of the same name: the two
archives and `SHA256SUMS`.

## Fill noise

`fill_noise_rate` (needs the `pdf` rendition) is the chance that a document the claimant sent
arrived on paper. Its PDF and page images are then drawn the way it was filled and received:

- the claimant's entries in a writer's own hand (four vendored SIL OFL handwriting fonts, with
  ink, size and drift out of the boxes); a cover letter is handwritten throughout;
- a signature scrawled across the signature line;
- the mailroom's RECEIVED stamp with its arrival date, at a slant, over whatever lies beneath.

Marks are images and handwriting is the same characters, so the PDF still states exactly
`doc_text` and the text labels do not change. What changes is what a reader of the page sees: on
a scanned grade OCR reads the handwriting, or not, and a stamp may cover a value, and the labels
follow what OCR read. Scan grades also fold, staple and punch the paper. The plan for each
document is recorded in `renditions.jsonl` (`fill_noise`).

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
text_grade: T0            # T1-T4 degrade the text (text rendition only)
image_grade: Q1           # Q2-Q5 scan the pages and OCR them (renditions text, pdf, png)
content_noise_rate: 0.0   # chance a claimant-written field is reformatted, misstated, ambiguous or unknown
file_defect_rate: 0.0     # chance a claim file has a conflicting, stray or duplicate attachment
fill_noise_rate: 0.0      # chance a submitted document arrived on paper (handwriting, signature, stamp; needs pdf)
require_coverage: {}      # e.g. {intent: [loss_report], line: [life]}; the run fails if one is missing
splits: null              # dev / calibration / held-out sets; see "Experiment sets"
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

This repository does not use GitHub Actions. `scripts/check.sh` runs the full verification
locally: the linter first, then the test suite, then the smoke, phase 3, text-grade, rendered-sample and scanned-grade
sets, each generated twice, diffed for byte-identical output and audited.

The linter is ruff with its default rules, configured in `pyproject.toml` and pinned in the `dev`
extra. Run `ruff check icm tests scripts` before committing: the check refuses a different ruff
version, because the default rule set changes between releases, and fails on any finding, so no
backlog of unlinted code builds up.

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
