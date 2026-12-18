# Scope: Digital Forensics Expert data, `other` bin, correspondence (memos, emails, handwritten) and dev / calibration / held-out sets

## Context

**Where things stand.** PRs #1–#9 are stacked and end at `claude/icm-09-file-defects` (PR #9: claim-file defects, i.e. conflicting, stray and duplicate attachments).

- **Claim files are now much bigger than the mailroom's claims.** Each claim file carries a claim form, a cover letter, carrier letters and up to 20 attachment kinds.
- **Attachment facts are recorded but not scored.** Each attachment's facts are kept as sidecar `attachment_entities`: report numbers, officers, providers, articles, wages, courts and so on.
- **Bundles exist.** `bundles.jsonl` holds two kinds of bundle: `claim_submission` and `claim_file`.

**What the mailroom corpus lacks** (runbook-v2 split, mailroom-dojo @ 159500e; 3,302 documents in 5 classes):

- **Correspondence (806 documents) is skewed.**
  - email: 425
  - memo: 71
  - letter: 68
  - press_release: 68
  - notice: 64
  - demand: 58
  - meeting_request: 49
  - attorney_demand: **3**
  - other: **0**
- **Its labels are all silver.** ADR-0011 lets calibration read only gold and ground-truth labels, so none of these can be used.
- **Its schema is thin.** Core v3 has only 3 fields. `demand_amount` is valued on 0 documents, and one `urgency` value covers 88.4% of them.
- **No handwritten correspondence.**
- **No `other` documents.** So the weak classification band, `ambiguous_band [0.5, 0.85]`, cannot be calibrated.

**The agent (the owner's design, 2026-12-06).** A new **Digital Forensics Expert (DFE)** joins the five specialists:

1. **Attachment assistant to the insurance claims specialist.**
   - Classifies every attachment in a claim file.
   - Extracts its most important facts, especially those that bear on the claim.
   - Flags forensic problems.
   - Packages its output with the claim. The claim document goes into the archive as the parent, and its attachments are nested relations under it.
2. **Owner of the `other` bin.** `other` is classification's last option. The DFE classifies what lands there and extracts its most important facts, even outside any prepared schema.
3. **Idle panning.** When idle, the DFE pans the `other` bin and catches what the classifier missed, such as invoices.
4. **Backup triage.** The five core specialists also get pointers and a tool to the templates most often routed to `other`, and triage that bin after extended idle time. Responsibility stays with the DFE.

**Why open-schema extraction is scored.** Earlier ML systems had to be retrained from the top whenever a template, schema or expectation changed. Here the held-out set deliberately contains **document kinds and layouts never seen in dev or calibration**. That measures whether a prompt or primer update is enough.

**Outcome.** ICM generates, labelled by construction and in dojo's formats:

- the DFE's expected outputs for every claim attachment, plus the expected nested archive package;
- the `other` bin: invoices first, with expected classification, extraction, triage action and reclaim;
- correspondence for all 9 subclasses, typed and handwritten;
- assignment of every matter to dev, calibration or a sealed held-out set.

**ICM's part and dojo's part.** ICM produces data, expectations, a primer and a templates catalog. Building the DFE agent, the idle rotation and the archive relations happens in mailroom-dojo, through `docs/handoff/` only. We never push to dojo.

**Standing decisions:**
- Invoices are not a core class. They appear only in `other`, and inside claim files as attachments.
- The margin-band synthetic marking.
- Every field gets a decided label.
- Sequential PRs that merge cleanly bottom-up.
- No GitHub Actions: verification runs locally through `scripts/check.sh`.

---

## Stack 10: class registry and dev / calibration / held-out sets (all classes)

1. **`icm/classes/registry.py`: `ClassSpec`**
   - Holds the key, specialist, subclasses, field types, core fields and vocabularies.
   - Values are pinned from dojo's `scoring.yaml`, `profile.yaml` and `extraction-schema/` at `MAILROOM_DOJO_COMMIT`.
   - `icm/schema/contract.py` becomes the `insurance_claim` spec.
   - `rows_for` in `icm/export/mailroom.py` reads the spec instead of `DOC_TYPE` / `SPECIALIST`.
   - Output for `configs/smoke.yaml` and `configs/phase3.yaml` must stay **byte-identical**; a test checks this.
2. **`icm/splits.py`: set assignment**
   - **Unit:** the matter (a claim file, a thread or an `other` pair). All of a matter's documents go to one set.
   - **Quotas:** per class × subclass, from config.
   - **`hf_split`:** derived from the set: dev and calibration → train, heldout → test.
3. **Held-out isolation.** Held-out matters use their own seed namespace and reserved factors:
   - template variants and skins;
   - name and organization pools;
   - one handwriting hand;
   - **whole document kinds** (some attachment kinds and some `other` kinds appear only in held-out).

   A test asserts these factors are disjoint between the sets.
4. **Export in dojo's split format:** `splits/<split_id>/assignments.jsonl` (`mailroom.experiment_split/v1`, the runbook-v2 columns) with a source manifest.
   - **Manifest contents:** sizes, seed, dataset revision and `retired`.
   - **Sealing:** a sealed held-out set is never regenerated. Changes get a new `split_id`: `icm-v1`, `icm-v2`, …
5. **`icm coverage --baseline <runbook-v2 assignments.jsonl>`.**
   - Reports before and after counts per class × subclass × set.
   - Reports dojo's two evidence-rule shares per field.
   - Exits non-zero if a configured floor is missed.

## Stack 11: DFE expectations for claim attachments, and the archive package

1. **Attachment triage labels**, on every non-claim-level document in a claim file, in `ground_truth` / `extended`:
   - `attachment_kind`: the 20-kind taxonomy from PR #8, as a label vocabulary.
   - `key_facts`: an open-schema list. Each fact has `name`, `value`, `type`, `span`, `importance` (`core` or `supporting`) and `supports`, the claim field it bears on (for example a police report's date supports `date_of_loss`, an estimate's total supports `claimed_amount`).
     - Facts are printed through `Field` runs, so every fact is verbatim at its span.
     - They are promoted from today's unscored `attachment_entities`.
   - `relation`: `belongs_to_claim`, a matching `claim_number` or reference, and the attachment's position in the file.
2. **Forensic defects, scored as DFE flags.** PR #9 already injects `conflict`, `stray` and `duplicate` and records them in `file_defects.jsonl`. This stack turns those records into the DFE's expected flags and dispositions, and adds the interleaved-mail case.

   | Defect | Expected flag or disposition |
   |---|---|
   | Estimate or bill total ≠ amount claimed | `amount_conflict` |
   | A name or date differs between the form and an attachment | `identity_conflict`, `date_conflict` |
   | Stray attachment from another claim | `stray`, disposition `detach` with the true matter |
   | Duplicate attachment | `duplicate_of` |
   | Attachment interleaved with unrelated mail | `foreign_document` |

   - Each defect is registered and is recorded on the claim file.
   - The rule engine's view of the claim never changes.
3. **The expected archive package**, `packages.jsonl`, one per claim file:

   ```
   { parent:      { document_id, class: insurance_claim, fields },
     attachments: [ { document_id, attachment_kind, group_role, key_facts, supports,
                      flags, disposition } ],
     carrier_documents: [ … ],
     detached:    [ … ] }
   ```

   This is the nested-relations shape the archivist should store. It is built from the same labels as `bundles.jsonl`.
4. **Scoring check.** Every attachment kind is checked against dojo's scorer through a small proposed schema, `attachment/core.v1`:
   - `attachment_kind`, `key_facts`, `flags`;
   - `key_facts` uses entity-list matching, and precision comes from dojo's verified-text audit.

   A perfect answer must score 1.0.

## Stack 12: the `other` bin (DFE-owned)

1. **Proposed `other/core.v1` schema.** ICM pins it, and dojo registers it via the handoff.

   | Field | Type | Notes |
   |---|---|---|
   | `other_kind` | label | Also the subclass; vocabulary below |
   | `issuer` | name | |
   | `recipient` | name | |
   | `document_date` | date | |
   | `reference_number` | id | |
   | `total_amount` | money | Where printed |
   | `due_date` | date | |
   | `key_facts` | open list | As in Stack 11 |
   | `triage_action` | label | `discard_spam`, `archive`, `reclaim`, `review` |
   | `reclaim_class` | label | |
   | `subject_matter` | free_text | |
   | `keywords` | entity_list | |

   - **`other_kind` vocabulary:** `invoice`, `receipt`, `account_statement`, `purchase_order`, `shipping_notice`, `marketing`, `newsletter`, `spam`, `phishing`, `blank_or_illegible`, `personal`, `other`.
   - **Routing columns:**
     - `expected = other`;
     - `expected_subclass` is the `other_kind`;
     - `expected_specialist = digital_forensics_expert`.
2. **Generators (our own layouts).**
   - **Invoices first:** vendor invoice, utility bill, statement, past-due invoice.
   - **Commercial paper:** receipt, purchase order, packing slip.
   - **Junk mail:** marketing mailer, newsletter, spam email.
   - **Phishing-style email:**
     - The brands are invented, and links use reserved `.example` domains.
     - There is no working form, and the email is never styled as a real organization's.
     - Its only use is training discard decisions.
   - **Other kinds:** a blank or illegible page, a personal note.
   - **Noise:** every kind goes through text, scan, content and fill noise.
3. **The last-resort rule and calibration groups.**
   - **The rule:** `other` is chosen "only when the document fails the definition of every named class; a partial fit goes to that class with review."
   - **Must-be-`other`:** the generators above.
   - **Must-not-be-`other`:** hard positives triage should reclaim, carrying `other_risk = high`. Examples:
     - a handwritten demand on a notecard;
     - an email whose body is mostly an invoice;
     - a terse claim note.
   - **Boundary pairs:** each invoice comes with a dunning letter (`correspondence/demand`) or a forwarding email from the same matter.
   - **Measures:** the `other` rate on must-not-be-`other` documents (over-weighting) and `other` recall. Both are taken within the ambiguous band, which is how the weak thresholds get calibrated.
4. **Triage expectations,** recorded for every `other`-bin document:
   - spam → `discard_spam`;
   - invoice → `archive` with its fields;
   - misrouted → `reclaim` with that class's full labels;
   - illegible → `review`.

   The idle-panning set also seeds invoices and other `other` kinds into the core-class streams. The DFE's catch rate is then scored on two things:
   - misroutes the classifier made, which panning should recover;
   - documents correctly left in `other`.
5. **The templates catalog and primer, written by script.**
   - `icm primer` writes `other-templates.json` (the data the tool reads) and `docs/handoff/other-bin-primer.md`.
   - Each kind has one card: what it looks like, the fields it states and where they print, discard and reclaim cues, and two examples from dev only.
   - The same command writes `attachment-templates.json` for the DFE's attachment role.
   - Both are generated from the template registry, so they cannot drift (the same principle as dojo ADR-0018 and ADR-0019).

## Stack 13: typed correspondence (9 subclasses)

1. **World.**
   - **Organizations:** invented, with departments and people. Email domains are reserved `.example` and `.test` names.
   - **Matter scenarios:** each produces a thread across subclasses, linked by `matter_id` and `related_document_ids`. Examples:
     - vendor dispute: email → letter → demand → attorney_demand;
     - kickoff: memo → meeting_request → email;
     - policy change: memo → notice;
     - launch: email → press_release.
   - **The `other` subclass:** thank-you, condolence and out-of-office notes.
2. **Templates** (on the layout model, with seeded skins):

   | Template | Contents |
   |---|---|
   | Email printout | Headers, quoted and forwarded chains, signature, disclaimer |
   | Memo | MEMORANDUM block |
   | Business letter | Letterhead |
   | Notice | |
   | Demand letter | |
   | Attorney demand | Invented firm |
   | Meeting request | Invite printout |
   | Press release | |

3. **Labels by construction.**
   - **`communication_type`:** the subclass.
   - **`sender`, `recipient`, `communication_date`:** printed verbatim.
   - **`additional_recipients`:** the printed Cc list.
   - **`demand_amount`:** valued only on demand and attorney_demand, where it is printed.
   - **`action_items`:** printed bullets, verbatim.
   - **`urgency`:** a scenario rule with a printed cue. The config keeps every value under 90%.
   - **`intent`:** mapped to the dojo vocabulary.
   - **`subject_matter`:** the subject or RE line.
   - **`keywords`:** taken from the scenario.
4. **Checks.** The audit is generalized through `ClassSpec`. `tests/test_mailroom_dojo.py` runs perfect answers per subclass (`score_extraction` with `effective_schema("correspondence", subclass)`) and a Hub import through `build_hub`.

## Stack 14: handwritten correspondence

- Reuse `icm/noise/fill.py` (hands, inks, signature, stamp).
  - Add correspondence kinds to `WRITTEN`.
  - New layouts: a lined-paper letter, a notecard, a handwritten memo reply.
  - Typed memos can carry image-only margin notes.
- Scan grades Q2–Q5 apply. The text is OCR, and labels follow the alignment. A document OCR can't read routes to review.
- One hand is held-out only.
- Handwritten share defaults to about 20% of letters, notes and memos.

## Stack 15: balance config, gallery, handoff

1. **`configs/mailroom-balance.yaml`.**
   - **Correspondence:** 30 / 40 / 40 per subclass (dev / calibration / heldout).
   - **`other`:** about 150 per set, invoices the largest share, plus about 40 must-not-be-`other` documents per set and every boundary pair.
   - **Claim files:** the forensic defect rates.
   - **Rule:** synthetic documents add to the corpus; they never replace real ones.
2. **Gallery.**
   - Filters by class, set, handwritten, `other_kind` and forensic flag.
   - The claim-file view shows the nested package.
3. **Handoff** in `docs/handoff/mailroom-dojo-requirements.md`, plus a draft ADR, "Digital Forensics Expert". It asks dojo to:
   - add the agent `digital_forensics_expert` with its four duties and these score rows:
     - attachment kind and key facts;
     - forensic flags;
     - package structure;
     - `other` classification and extraction;
     - triage action and reclaim;
     - panning catch rate;
   - make the archivist store the parent claim with nested attachment relations, matching `packages.jsonl`;
   - add the idle policy as threshold-registry entries: the DFE pans `other` when idle, and core specialists triage `other` only after an extended idle threshold, with the `other_templates` tool reading `other-templates.json`. Responsibility and score ownership stay with the DFE, and backup triage gets its own rows;
   - register the `other` class: definition, last-resort rule, last in `match_order`, `other/core.v1`, and the proposed `attachment/core.v1`;
   - rule on the tier of synthetic labels (ADR-0011), as a separate stratum until then;
   - re-run field admission for correspondence `demand_amount`, `urgency`, `action_items` and `additional_recipients`;
   - register split id `icm-v1`;
   - write the context rule that a bill inside a claim file is `insurance_claim` while a standalone invoice is `other`.
4. Add stages for stacks 10–15 to `scripts/check.sh`. Update the README and a spec section on the DFE, `other` and correspondence.

---

## Critical files

**Modify:**
- `icm/schema/contract.py` (becomes the insurance `ClassSpec`)
- `icm/export/{mailroom,bundles,hub}.py`
- `icm/templates/library.py`: facts as `Field` runs, `key_facts`
- `icm/scenarios/defects.py`: forensic defects on the claim file
- `icm/packet/plan.py`: strays, duplicates, interleaving
- `icm/audit/{contract,coverage}.py`
- `icm/generate.py`
- `icm/config.py`: `extra=forbid`, so every new key is declared
- `icm/noise/fill.py`
- `icm/cli.py`, `icm/gallery/build.py`
- `scripts/check.sh`, `tests/test_mailroom_dojo.py`
- README, the spec, the handoff doc

**New:**
- `icm/classes/{registry,other,attachment}.py`
- `icm/splits.py`
- `icm/export/packages.py`
- `icm/other/{generators,triage}.py`
- `icm/templates/other/*.py`
- `icm/correspondence/{world,scenarios}.py`
- `icm/templates/{email,memo,letter,notice,demand,press,meeting,handwritten}.py`
- `icm/primer.py`
- `configs/mailroom-balance.yaml`
- `docs/handoff/adr-draft-digital-forensics-expert.md`
- tests per stack

**Reuse:**
- the layout model and renderers in `icm/render/`
- `substream`
- `rows_for`, `bundle_rows_for` and `merge_labels`
- the noise modules
- the attachment templates and `Doc.entities`
- the dojo loaders already in the tests: `load_scoring_profile`, `score_extraction`, `effective_schema`, `build_hub`; plus `mailroom_labels.splits.parse_assignments`.

## Verification

1. **Tests.** The full suite passes with dojo (`ICM_MAILROOM_DOJO_SRC`). New tests:
   - byte-identical insurance output after the registry refactor;
   - every `key_fact` is verbatim at its span;
   - a forensic defect yields exactly its flag and disposition;
   - packages match the bundles;
   - every `other` document has decided fields and a triage expectation;
   - boundary pairs share a matter;
   - held-out kinds and factors are disjoint from dev and calibration;
   - no matter split across sets;
   - primer and catalog cards exist for every kind, with dev-only examples;
   - perfect answers score 1.0 for correspondence per subclass, for `other`, and for `attachment` (pinned schemas until dojo registers them).
2. **Dojo integration.** `build_hub` imports with no unparseable rows (including `expected = other`). `parse_assignments` and `build_splits` accept the split against our own Hub index.
3. **Determinism and audit.** Each `scripts/check.sh` stage generates twice and compares with `diff -r`. `icm audit` reports 0 findings.
4. **Coverage.** `icm coverage` against runbook-v2 shows:
   - every correspondence subclass at its floor in all three sets;
   - `urgency` and `intent` under 0.90 dominant share in every subclass;
   - the `other` and must-not-be-`other` quotas met.
5. **Look.** Render one matter per correspondence subclass (typed and handwritten), the invoice pairs, a claim file with each forensic defect, and its nested package view.
   - Check the pages by eye.
   - Send the PDFs to the owner.
   - Update the private gallery.
6. **Delivery.**
   - One PR per stack (10–15), each based on the previous, merged bottom-up with merge commits.
   - Push only to `claude/` branches.
   - Nothing pushed to mailroom-dojo.
