# What mailroom-dojo needs to score the synthetic claims

**From:** `Exios66/ideal-claims-machine` (the claims generator) · **For:** the owner of
`Exios66/mailroom-dojo` · **Read against:** mailroom-dojo @ `159500e` · 2026-12-06

mailroom-dojo is the source of truth for the schema and the scoring (ADR-0009). This generator
reads its contract from dojo and changes nothing in dojo. Dojo's project memory lists "align the
generator to fill the insurance label gaps" as standing work; this note lists what dojo has to add
on its side, so the generated claims are scored by subclass and enter scoring and calibration
without being labelled by hand. Each item follows dojo's own workflow: claim it on tracker #21
(schemas) or #25 (labels) first, then open a PR to `develop`.

## What the generator delivers today

- Rows in the mailroom-dataset format (`default` and `ground_truth`), class `insurance_claim`,
  with the 17 fields and types of dojo's `scoring.yaml` and the same label vocabularies.
- **Every scored field of every document carries a decided label**: `populated`,
  `schema_documented_absence` or `not_applicable`, never `pending_annotation`. Routing (class,
  subclass, specialist, stage, review), matter grouping and split are always filled.
  `icm audit` fails any row that breaks this, and `manifest.json` reports `label_completeness`.
- Every claim form, determination letter, adjuster's report and reservation of rights values all
  seven `insurance_claim/core@v4` fields; attachments value only what they print (item 6).
- Fed back as a prediction, the ground truth scores 1.0 under `mailroom_dojo.field_scoring` on the
  mailroom-dataset profile and on the core v4 schema (`tests/test_mailroom_dojo.py`). That score
  compares the prediction with the label. `verified_precision` there is dojo's rate when the
  prediction matches the label; it does not prove every string occurs in `doc_text`. `icm audit`
  checks ids, names, dates, amounts, denial reasons, supporting documents and checklist entries
  against the text. Dojo's date grounder does not treat a year-first ISO date as present in the
  document, so a date label can score while `verified_in_doc` is 0. The label keeps the ISO date,
  which is what the spec requires; accepting that form is a change in dojo.
- `icm export-hub` writes the Hub layout (`manifest.txt` with a `sha256 :` block, parquet shards);
  `mailroom_labels.importers.hub.build_hub` imports it with no row refused, no label unlabelled
  and every `content_sha256` verified (same test).
- PDFs and page images share each row's `document_id`, so they carry the same labels.

## Requested of dojo

### 1. Register the new subclass tokens (tracker #21)

The generator emits these `expected_subclass` values, which dojo's `insurance_claim.subclasses`
(`fold: allowed_set`) does not list yet:

| Token | Line | Notes |
|---|---|---|
| `liability` | Third-party liability | Built now |
| `workers_comp` | Workers' compensation | Built now |
| `life` | Life | Built now |
| `travel` | Travel (`claim_type` `other`) | Built now |
| `health_professional` | Professional health claim form | Built now. Not `carrier`: see below |
| `health_institutional` | Institutional health claim form | Built now. Not `inpatient`/`outpatient` |

Until a token is registered, dojo scores the row on the class core, which is correct but
coarse. Places to add each token:

- `config/clients/mailroom-dataset/scoring.yaml`, `insurance_claim.subclasses.tokens`;
- `config/clients/mailroom-dataset/profile.yaml`, `insurance_claim.subclasses`;
- `extraction-schema/schema-selection.yaml`, `insurance_claim.subclasses`, and a family if one
  fits (`liability` with `auto` and `property` in `property_casualty`, if the owner agrees);
- the derived lineage files (`derive_schemas.py`), logged in `admission-log.jsonl`.

The generator emits all four CMS tables, labelled for the `cms_desynpuf` variant: in dojo
`carrier`, `inpatient`, `outpatient` and `pde` are CMS DE-SynPUF source tables and select that row
variant (`cms_source_table` added, `adjuster` and `denial_reasons` documented-absent). The audit
checks the variant's rules. Dojo's Hub importer derives `cms_source_table` from the subclass; a
direct `score_extraction` call must put it in the expected values.

### 2. Specialist prompts per new subclass (ADR-0019, tracker #21)

One prompt per registered lineage (`<set>/insurance_claim/<subclass>.txt`), with the source line
of each core field for that subclass's forms. The generator can supply, per template, the label
printed beside each core field, so the contracts' `by_subclass` entries can be written from it.

### 3. A pinned Hub revision for the synthetic set (tracker #25)

When a synthetic set is published, its `manifest.txt` and shard hashes go into a pins file in
the form of `hub-revisions.yaml`, and the import runs `mailroom-labels import-hub` with a profile
that names the synthetic dataset repository. The generator's export is deterministic, so a pin
can be checked against a fresh export.

### 4. A tier ruling for labels that are synthetic by construction (ADR-0011)

ADR-0011 defines `gold`, `ground_truth` and `silver`; headline scores and calibration read gold
and ground truth only. These labels are written by the same code that prints each value, and
every one is checked verbatim against the text, so none needs a person to label it. The ask is a
ruling, recorded as dojo records rulings, on which tier they take:

- **`ground_truth`** (the generator's recommendation): they are the published value of their
  dataset, like the Hub's, so they feed scoring and calibration directly and leave the labeling
  campaign to other classes. They would be reported in their own rows by source corpus, so a
  synthetic share never hides in a headline.
- **A new tier** (for example `synthetic`), if the owner prefers synthetic rows never be pooled
  with real ones, scored and reported separately like silver but without a gate round.

Either way the rows must not enter an annotation queue: `annotation_method` is `synthetic` and no
field is `pending_annotation`.

### 5. Evidence rules for the blocked candidate `adjuster`

`adjuster` is blocked as a candidate because it is valued on auto only. The generator's coverage
report will give, per field, the dominant-value share overall and within each subclass, the two
numbers dojo's evidence rules test (near-constant and fixed-by-subclass, both failing at 0.90),
and the gap-fill config is tuned so `adjuster`, `coverage_determination` and `claim_type` vary
within every subclass. Whether synthetic evidence may count toward admission is part of the tier
ruling above.

### 6. A ruling on how attachments in a claim file route (spec question 2)

Claim files now hold attachments and carrier documents beside the claim form: cover letters,
police reports, itemised medical bills, repair and contractor estimates, receipts, adjuster's
reports and reservation of rights letters. The generator routes every one as
`insurance_claim`, with its kind in `group_role` and its siblings in `related_document_ids`, and
labels each with only the fields it prints:

| `group_role` | `intent` | Values the seven core v4 fields |
|---|---|---|
| `claim_form`, `determination_letter`, `adjuster_report`, `reservation_of_rights` | `claim_filing`, `coverage_determination`, `loss_report`, `coverage_determination` | yes, all seven |
| `cover_letter` | `claim_filing` | all but `claim_number` (none is assigned yet) |
| `police_report`, `medical_bill`, `repair_estimate`, `contractor_estimate`, `receipts` | `other` | only those printed; never `claimed_amount` or `policy_number` |

The ask: confirm `insurance_claim` routing for attachments, or name the class each `group_role`
should route to (a cover letter as `correspondence`, for example). Only `expected` per role
changes on the generator's side. Dojo's core v4 scoring already handles a row that values only
some core fields: it scores the fields that are valued.

**Answered by dojo ADR-0027 and its pull request #105 (2026-12-06), with three gaps.** Every
document of a claim file routes as `insurance_claim` with its role in `group_role`, and the
client's `document-roles.yaml` sorts each role into `claim_level`, `attachment` or `package`; a
role it does not list is an `unknown_group_role` error. The file lists the roles of this item's
table. Since then the generator writes more, so `icm/classes/roles.py` keeps a copy of the file
(`DOJO_ROLES`) and the roles it adds (`ADDITIONS`), and `tests/test_document_roles.py` checks every
role written against both, and against dojo's own parser when the checkout has it. The asks:

- **`insurance_claim`, `attachment`:** the attachment library's other fifteen kinds,
  `attorney_letter`, `beneficiary_form`, `contents_inventory`, `death_certificate`,
  `declarations_page`, `demand_letter`, `fire_report`, `incident_report`, `photos`,
  `physician_report`, `recorded_statement`, `summons_complaint`, `sworn_proof_of_loss`,
  `travel_itinerary` and `wage_statement` (they value only what they print).
- **`insurance_claim`, `claim_level`:** `claim_note`, the terse note from an insured that is a
  must-not-be-other hard positive (it speaks for its claim).
- **`other`, `claim_level`:** `other_document`, every `other`-bin document's role, which dojo's DFE
  design (its ADR-0028, proposed) puts in the expert's overlay.

Correspondence now carries the Hub's own role, `correspondence`, on every document (dojo reads it
as claim-level, as it reads a message with no role); the kind stays in `expected_subclass` and
`doc_kind`. Before, the generator wrote the kind (`email`, `memo`, `dunning_letter`, ...) as the
role, which the file does not list.

### 7. Claim packages as an input unit

Each claim is also written as two packages, each one row read at once:
- `claim_submission`: the claimant's envelope;
- `claim_file`: the whole file.

A package's text is every document's text in order, separated by form feeds, and its labels are
the claim's fields as the package states them. `icm export-hub --bundles` writes them as their
own Hub layout. Dojo's importer reads that layout with nothing refused, and its scorer gives the
ground truth 1.0 on the profile and on core v4 (`tests/test_mailroom_dojo.py`).

The ask: decide whether dojo scores packages as their own dataset revision (the generator's
recommendation, so a package never pools with the documents it repeats), and whether they need
a `group_role` or document class of their own.

All files of a claim share one split. The `md5(filename)` rule is unchanged; filenames are chosen
so that every file of a matter lands in the matter's split. Dojo needs no change for this.

### 8. Register the synthetic experiment sets (split `icm-v1`)

A config with a `splits` block assigns every matter to `dev`, `calibration` or `heldout` and
writes `splits/<split_id>/assignments.jsonl` (`mailroom.experiment_split/v1`, the runbook-v2
columns) with a source manifest. `icm export-hub` writes the same split cut to the rows it
exports. `mailroom_labels.splits.parse_assignments` and `build_splits` accept it against the
index of our own Hub snapshot, and `load_splits` reads it back with every Hub split agreeing
with its set (`tests/test_mailroom_dojo.py::test_experiment_sets_import_into_dojo`).

What the generator guarantees: a matter never spans two sets; `heldout` is always the Hub's
`test` split; held-out matters use carrier palettes no other set uses; a draw is sealed by its
`split_id`, and a changed draw gets a new id rather than a regenerated held-out set.

The ask: import `icm-v1` beside runbook-v2 once the synthetic Hub revision is pinned (item 3),
and confirm that synthetic documents add to the runbook sets (a separate stratum) instead of
replacing real ones. `icm coverage --baseline splits/runbook-v2/assignments.jsonl` shows both side
by side.

### 9. The Digital Forensics Expert, and archive packages with nested attachments

A generated claim file carries up to 20 kinds of attachment, far more than the mailroom's real
claims. The generator proposes a new agent, `digital_forensics_expert` (DFE), and writes what it
is expected to produce:

- `dfe.jsonl`, per attachment: `attachment_kind`, `key_facts` (verbatim, each with importance and
  the claim field it supports), `relation`, forensic `flags` and a `disposition`
  (`keep`, `review`, `detach`, `drop_duplicate`).
- `packages.jsonl`, per claim file: the claim form as the parent, the attachments as its nested
  relations, the cover letter, the carrier documents and the detached strays.

The asks:

1. Add the agent with its first duty: triage the attachments of a claim file for the insurance
   claims specialist, and package its output with the claim.
2. Register the proposed `attachment/core.v1` schema (`attachment_kind` label over the 20
   kinds, `key_facts` entity_list:free_text, `flags` entity_list, `disposition` label). Every
   expected answer scores 1.0 under dojo's scorer with the class added, and verified precision
   is 1.0 (`tests/test_mailroom_dojo.py::test_dfe_expectations_score_perfectly_under_dojo`).
3. Have the archivist store the parent claim with its attachments as nested relations, in the
   shape of `packages.jsonl`, and score package structure against it.
4. Score rows for the DFE: attachment kind and key facts, forensic flags, disposition, package
   structure. Its other duties (the `other` bin, idle panning) follow in the next items.

### 10. Register the `other` class, its last-resort rule and the DFE's bin

`unknown_label: other` is dojo's fallback, but `other` has no definition, fields or specialist,
so no threshold in the ambiguous band can be calibrated against it. The generator writes an
`other` stream (`other_mail`): invoices first, then the other commercial and junk kinds; hard
positives of named classes that must not be routed to `other`; and invoice + dunning-letter
boundary pairs. Every document carries its expected triage in `other_bin.jsonl`. dojo's Hub
importer reads the stream with nothing refused, its split importer accepts the sets against
that index, and its scorer gives every document 1.0 (the claim notes and correspondence on the
profile as it is, the `other` documents on the profile with the proposed class added).

The asks:

1. **Register `other`** as a class: definition "fails the definition of every named class";
   last in `classification.match_order`; specialist `digital_forensics_expert`; subclasses the
   `other_kind` vocabulary; fields from `other/core.v1` (`icm/classes/registry.py`). Until then,
   its list fields (`key_facts`, `keywords`) stay JSON text in an imported snapshot.
2. **The last-resort rule** in the classifier's and the sorter's prompts: choose `other` only
   when no class fits; a partial fit goes to that class with review.
3. **Calibration** of the weak band against the groups: the `other` rate on `must_not_be_other`
   documents (over-weighting `other`) and `other` recall on `must_be_other`, within
   `ambiguous_band`.
4. **Triage and panning** as the DFE's duties: score `triage_action` and `reclaim_class` against
   `other_bin.jsonl`; when idle, the DFE pans the bin and reclaims what the classifier missed.
5. **The idle policy** as threshold-registry entries: core specialists triage the bin only after
   an extended idle threshold, with an `other_templates` tool reading `other-templates.json`
   (`icm primer`). Responsibility and score ownership stay with the DFE; backup triage is scored
   on rows of its own.
6. **The context rule**: a bill inside a claim file is that claim's attachment; a standalone
   invoice is `other`.

### 11. Field admission for correspondence, from typed correspondence with gold-grade labels

The corpus's correspondence is 806 documents with silver labels only: 425 emails, 3 attorney
demands and no `other`; `demand_amount` is valued on no document and one `urgency` value holds
0.884 of them, so dojo's field admission cannot admit either field. The generator's
`correspondence_mail` stream writes all nine subclasses in about equal shares, as threads (a
vendor dispute runs email, letter, demand, attorney demand; a kickoff memo, invite and
follow-up; a policy memo and its notice; a launch email and its press release; courtesy notes
for `other`), each labelled by construction: `demand_amount` valued on every demand and attorney
demand where it is printed, `urgency` printed with its cue (a deadline, URGENT, CRITICAL, an
embargo) with no value drawn for more than 0.8 of any subclass, `action_items` and `additional_recipients`
verbatim. A forwarded email is drawn only for held-out matters.

The ground truth fed back scores 1.0 on dojo's profile **as it is** and on each subclass's
effective schema (core v3), with verified precision 1.0
(`tests/test_mailroom_dojo.py::test_correspondence_scores_perfectly_on_dojos_profile_and_schemas`),
and the Hub and split importers accept the stream with nothing refused.

The asks:

1. Re-run field admission for correspondence `demand_amount`, `urgency`, `action_items` and
   `additional_recipients` with the synthetic stratum (item 4's tier ruling decides whether it
   counts as gold).
2. Calibrate the correspondence specialist's thresholds per subclass on the `calibration` set,
   and report the `heldout` set separately, including the held-out-only forwarded layout.

### 12. Handwritten correspondence as a stratum of its own

The corpus has no handwritten correspondence. The correspondence stream writes about a fifth of
letters, demands, memos and notes by hand (lined-paper letters and demands, memo-pad replies,
notecards), each in one of four hands; one hand is drawn only for held-out matters. The text is
the same characters as a typed page would hold, so on born-digital renditions the labels are
those of typed mail; on scanned grades OCR reads the hand and the labels follow what it read, and
an unreadable page is routed to review. The ground truth fed back scores 1.0 on dojo's profile for
handwritten documents too.

The asks:

1. Report correspondence metrics split by `expectations.handwritten`, and by the held-out-only
   hand, so a drop on handwriting is visible rather than averaged away.
2. Treat a handwritten demand as correspondence (subclass `demand`), however informal: it is a
   must-not-be-other case for the `other` bin's last-resort rule (item 10).

### 13. The balance set, and the DFE as a decision

`configs/mailroom-balance.yaml` is the set written for the corpus's gaps, split `icm-v1` with
sets weighted 3 : 4 : 4 (dev, calibration, held-out):

- **Correspondence:** every one of the nine subclasses at least 30 / 40 / 40 documents (dev /
  calibration / held-out), about a fifth of letters, demands, memos and notes by hand. `urgency`'s
  most frequent value holds 0.50 of documents (corpus: 0.884) and `demand_amount` is valued on
  0.23 (corpus: none).
- **The other bin:** about 120 / 160 / 155 `other` documents, invoices the largest share; 40 to 60
  must-not-be-other hard positives and 20 to 40 boundary pairs per set.
- **Claim files** with file defects (conflicting, stray, duplicate attachments) and foreign
  documents in their envelopes, for the DFE.

`scripts/check.sh` generates it twice, compares, audits it and checks its floors and ceilings
with `icm coverage --floor correspondence/dev=30 --floor correspondence/calibration=40 --floor
correspondence/heldout=40 --floor other=1 --max-dominant correspondence=0.9`; floors and
ceilings can be given per class and set. Against runbook-v2, `icm coverage --baseline` shows each
cell's real and synthetic counts side by side.

`icm gallery` shows any of these datasets with filters by class, subclass, set, typed or
handwritten and forensic flag; a claim file's view shows its nested archive package.

The asks:

1. Import the balance set as a stratum beside runbook-v2 (items 3, 4 and 8): calibrate on its
   `calibration` set, report its `heldout` set on its own, and never let it replace real
   documents.
2. Decide the DFE (items 9 and 10) as an ADR. A draft in dojo's format is in
   [`adr-draft-digital-forensics-expert.md`](adr-draft-digital-forensics-expert.md).

The balance set also carries the DFE's two hardest cases, in every set:

- **Foreign documents** (`foreign_document_rate: 0.15`; 13 / 18 / 16): unrelated mail in a claim
  file's envelope, labelled as class `other` in a matter of its own and the claim's set, listed
  by the claim's package under `foreign` (`foreign_document`, `detach`, `route_to: other`, its
  `after_position` in the envelope).
- **Panning seeds** (`panning_seed_rate: 0.15`; 37 / 59 / 70): an `other` document inside a
  correspondence thread that routing must leave in the bin.

Both have triage rows in `other_bin.jsonl` and score 1.0 on the profile with the proposed `other`
class (`tests/test_mailroom_dojo.py::test_foreign_documents_and_panning_seeds_score_perfectly_under_dojo`).
The ask: score the DFE's `foreign_document` flag and detach against the package's `foreign`
list, and report the `other` rate on `panning_seed` documents beside `must_be_other` recall.

### 14. Topic and tone on correspondence

Every correspondence document, typed and handwritten, thread and boundary mail, now carries
`content_topic` (11 values) and `sentiment_label` (`neutral`, `positive`, `negative`), the two
fields of the mailroom-dataset profile's `correspondence` class that `scoring.yaml` does not list.
Each is labelled by construction: the topic is fixed by what the document is about, and the tone
is a drawn sentence the document prints (none for neutral). The evidence, a topic cue and the tone
sentence, is printed in `doc_text` and recorded in `extended.jsonl` under `label_evidence`. Damage
to the text never relabels either field. The ground truth fed back with all 13 fields scores 1.0
on every subclass, and the Hub import reads both as `populated`
(`tests/test_mailroom_dojo.py`).

The convention: topics are fixed by what each generated document is about, with a printed cue
(a launch's press release is `marketing_clients`; a demand, even a payment demand, is
`finance_earnings`). The Hub snapshot's annotators use `general_business` as a catch-all (demands
are mostly `general_business` there), so dojo may want to remap before admitting the field to
scoring. Tone sentences are keyed by context, so dispute wording appears only in dispute documents.

The asks:

1. Admit `content_topic` and `sentiment_label` to correspondence scoring when dojo chooses to: the
   generator already labels them, and `configs/mailroom-balance.yaml` reaches every topic and
   every sentiment (`icm coverage` lists both).
2. Until then, leave them unscored; the generator's pin test fails if `scoring.yaml` changes the
   scored set, so the change is seen on the next pin bump.

## How the generator stays in step

`icm/schema/contract.py` pins `MAILROOM_DOJO_COMMIT`. `tests/test_mailroom_dojo.py` fails when the
profile's field types, vocabularies, subclass tokens, CMS variant markers or the core v4 field
list change, so a dojo change that affects claims is seen here on the next pin bump. When dojo
registers a token from item 1, the test asks for it to move from `NEW_SUBCLASSES` to
`KNOWN_SUBCLASSES`. `icm/classes/registry.py` holds one spec per class; the correspondence spec
(fields, subclasses, vocabularies, core v3) is checked against the profile the same way, and the
`other` spec, which dojo has not registered, is checked to still be unregistered.
