# Stack 4: first claim files (phase 3, part 1)

**Base:** `claude/icm-03-dojo-contract` · **Spec:** `docs/superpowers/specs/2026-12-03-claims-generation-suite-design.md`
sections 6, 6a, 7 and 13 (phase 3) · 2026-12-06

Stacks 1–3 deliver two documents per claim (notice of loss and determination letter) for three
lines, in three renditions, checked against mailroom-dojo. Phase 3 is done when "a balanced set
covering every `claim_type`, determination and intent value exists as PDF, clean image and
clean text". This stack builds that set, except health (phase 6: its standard forms).

## Requirements

**Functional**

1. New lines: workers' compensation, life and travel (`claim_type` `other`, subclass `travel`).
2. A packet planner decides each claim's file: which documents, in arrival order, with roles.
3. New documents, each labelled by construction against the 17-field contract:

   | Document | Role | Intent | Speaks for the claim (core v4) |
   |---|---|---|---|
   | Employer's first report of injury | `claim_form` | `claim_filing` | yes |
   | Life claimant's statement | `claim_form` | `claim_filing` | yes |
   | Cover letter from the claimant | `cover_letter` | `claim_filing` | no (no claim number yet) |
   | Police report | `police_report` | `other` | no |
   | Itemised medical bill | `medical_bill` | `other` | no |
   | Repair or contractor estimate | `repair_estimate` / `contractor_estimate` | `other` | no |
   | Receipts | `receipts` | `other` | no |
   | Adjuster's report | `adjuster_report` | `loss_report` | yes |
   | Reservation of rights letter | `reservation_of_rights` | `coverage_determination` | yes |

4. Coverage: the manifest reports the achieved count per axis; a config may name values that
   must appear (`require_coverage`), and the run fails if one is missing.

**Non-functional:** deterministic bytes per config (unchanged rule); every label verbatim in
the text; ground truth scores 1.0 under dojo's scorer; `icm audit` 0 findings; dojo's Hub
importer reads every row.

**Constraints:** no engine changes for a new document (a template, its values, a test);
all names invented (section 12); no real form numbers or seals.

## Design

```
 sample_claim ─▶ defects.inject ─▶ decide/rederive ─▶ packet.plan ─▶ [Planned(kind, role, build)]
                                                                       │
                     templates/{core,forms,letters,attachments}.py ◀───┘   each returns (Doc, DocumentLabel)
```

- **World.** `Line` gains `insured_kind` and `claim_type`; `Claim` gains `details`, a flat map
  of line-specific Layer B facts (employer's job title and weekly wage, decedent's cause of
  death, trip destination). Rules do not read `details`, so the double derivation is unchanged.
- **Packet planner** (`icm/packet/plan.py`). Deterministic from a `packet` substream:
  - cover letter with probability 0.5;
  - the line's claim form (always);
  - every *received* attachment that has a template, in the line's document order;
  - adjuster's report when the claim reached the amount review (approved, partial, or denied
    below the deductible), with probability 0.6;
  - reservation of rights when the claim is held for an investigation referral;
  - the determination letter (always).
  An attachment not received is never rendered, so `missing_required_document` stays true on
  the page. Attachments with no template yet (photos, inventories, death certificates) stay
  listed by name only: they are phase 5.
- **Labels on attachments.** Only what the attachment prints: a police report states the date
  of loss, the parties and a narrative, never the policy or claimed amount. An estimate or bill
  states costs, not a claim, so `claimed_amount` is absent on it. Its own entities (report
  number, officer, provider, line items) go in the sidecar through `details`.
- **Claim-level roles** grow to `claim_form`, `determination_letter`, `adjuster_report`,
  `reservation_of_rights`; the audit requires the seven core v4 fields on each.

## Trade-offs

- *Attachments route as `insurance_claim` with a `group_role`* (spec question 2, default). If
  the owner rules they route as their own class, only `expected` per role changes.
- *Estimates do not label `claimed_amount`.* Stricter than "the total is the claim", and it keeps
  the label to what the document says; the cost is fewer populated money labels.
- *Adjuster reports do not label `coverage_determination`.* A report recommends; only a letter
  determines.
- *Probabilistic documents* (cover letter, adjuster report) vary file shape without a config
  knob. A `packet` config section can expose them later.

## Revisit as it grows

- Health lines (CMS-1500 and UB-04 style clones, subclasses `health_professional` and
  `health_institutional`): phase 6.
- Attachments for every family, cross-document conflicts and stray attachments: phase 5.
- Review routing for held claims (`review_expected`) once dojo rules on it.
