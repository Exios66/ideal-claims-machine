# ADR-XXXX (draft): A Digital Forensics Expert triages claim attachments and owns the `other` bin

**Status:** Proposed. A draft from `Exios66/ideal-claims-machine`, for mailroom-dojo to number,
amend and decide.
**Date:** 2026-12-06
**Deciders:** the mailroom-dojo owner
**Related:** [`mailroom-dojo-requirements.md`](mailroom-dojo-requirements.md) items 9, 10 and 13;
dojo ADR-0010 (the effective schema per subclass), ADR-0011 (calibration reads gold and ground
truth only), ADR-0018 and ADR-0019 (prompts generated from the schemas)

## Context

- **Claim files are bigger than one specialist can read well.** A claim arrives with its form, a
  cover letter and up to 20 kinds of attachment: police and fire reports, estimates, medical
  bills, wage statements, court papers. The insurance claims specialist extracts the claim's
  fields. Nobody classifies the attachments, extracts what they state, or notices when one
  contradicts the form, belongs to another claim or is sent twice.
- **`other` has no owner.** `unknown_label: other` is the classifier's fallback, but it has no
  definition, fields or specialist. Whatever lands there (invoices, statements, junk mail,
  phishing, and named-class documents the classifier was unsure of) is neither extracted nor
  checked, and the weak classification band (`ambiguous_band [0.5, 0.85]`) cannot be calibrated
  against it.
- **Retraining from the top is what this design avoids.** Earlier systems had to be retrained
  whenever a template, schema or expectation changed. An agent that extracts the important facts
  of a document it has no schema for, and is measured on kinds it has never seen, shows whether
  a prompt or primer update is enough.
- **Data exists to score it.** `ideal-claims-machine` writes, labelled by construction, the
  expected answer for every attachment (`dfe.jsonl`), the archive package per claim file
  (`packages.jsonl`), the `other` bin with its expected triage (`other_bin.jsonl`), a templates
  catalog and primer (`icm primer`), and dev / calibration / held-out sets (`icm-v1`) whose
  held-out set holds layouts and a handwriting hand no other set has.

## Decision

Add a sixth agent, **`digital_forensics_expert` (DFE)**, with four duties.

1. **Attachment triage for the insurance claims specialist.** For every document of a claim file
   other than the claim form: classify it over the attachment kinds; extract its key facts
   (open-schema, verbatim, each marked `core` or `supporting` and naming the claim field it bears
   on); state its relation to the claim; raise forensic flags (`amount_conflict`,
   `identity_conflict`, `date_conflict`, `stray`, `duplicate_of`) with a disposition (`keep`,
   `review`, `detach`, `drop_duplicate`). Proposed schema: `attachment/core.v1`.
2. **Archive packaging.** The archivist stores the claim form as the parent record and each
   attachment as a nested relation under it, with the carrier's documents beside them and
   detached strays kept apart, in the shape of `packages.jsonl`.
3. **Owner of the `other` bin.** `other` becomes a registered class, last in
   `classification.match_order`, chosen only when a document fails the definition of every named
   class (a partial fit goes to that class with review). The DFE classifies what lands there over
   the `other_kind` vocabulary, extracts `other/core.v1` (issuer, recipient, dates, reference,
   amounts, key facts) and sets a triage action: `discard_spam`, `archive`, `reclaim` (with the
   class it belongs to) or `review`.
4. **Idle panning.** When it has no claim file waiting, the DFE pans the `other` bin and reclaims
   what the classifier missed.

**Backup triage by the five core specialists.** After an extended idle threshold (a
threshold-registry entry, longer than the DFE's), a core specialist may triage the `other` bin
with an `other_templates` tool that reads `other-templates.json`. Responsibility and score
ownership stay with the DFE: backup triage is scored on rows of its own, and a reclaim by a core
specialist is reviewed as the DFE's would be.

**Scoring.** Rows of their own for: attachment kind; key facts (entity-list matching, precision
from the verified-text audit); forensic flags and disposition; package structure; `other`
classification and extraction; triage action and reclaim class; panning catch rate, on two
counts: misroutes recovered and documents rightly left in `other`. Calibration of the weak band
uses the `other` rate on `must_not_be_other` documents (over-weighting `other`) and `other`
recall on `must_be_other`, both within `ambiguous_band`, on the `calibration` set only. The
`heldout` set is reported separately and never tuned on.

**Context rule.** A bill inside a claim file is that claim's attachment, scored under duty 1; a
standalone invoice is `other`. Invoices are not a core class.

## Consequences

- The insurance claims specialist's view of a claim does not change: a forensic defect is
  recorded on the claim file, never in the claim's own fields.
- Attachment facts that were sidecar data become scored output, and the archive gains a nested
  structure the claim and its evidence can be audited through.
- `other` gets a definition, fields and an owner, so the classifier's weak band can be
  calibrated and misroutes recovered rather than lost.
- A sixth agent adds prompts (generated from `attachment/core.v1` and `other/core.v1` under
  ADR-0018), threshold entries and score rows to maintain.
- Until ADR-0011's tier ruling on synthetic labels, the generated data is a stratum of its own
  beside the real corpus. It adds to the runbook sets and never replaces real documents.

## Alternatives considered

- **Give attachments to the insurance claims specialist.** One prompt would carry 17 claim
  fields and 20 attachment kinds; the specialist's scores would mix the two, and a forensic
  conflict between the form and an attachment has no natural owner inside the claim's schema.
- **Leave `other` as an unowned fallback.** The weak band stays uncalibrated, and every misroute
  into `other` is lost unless a person happens to look.
- **Make invoices a core class.** The corpus has no invoice class, and its invoices are claim
  attachments; a standalone invoice is rare enough that a sixth class for it would mostly be
  empty. The `other_kind` subclass keeps it extractable without a class of its own.
- **Let the core specialists own the bin in rotation.** Ownership spread over five agents leaves
  no one accountable for `other`'s scores; backup triage with DFE ownership keeps the idle
  capacity without that cost.

## What the generator writes for the two hardest duties

- **Foreign documents** (`foreign_document_rate`, `icm/mail/foreign.py`): unrelated mail (a
  marketing mailer, a newsletter, another vendor's invoice) in a claim file's envelope, among the
  attachments. It is labelled as a document of class `other` in a matter of its own and in the
  claim file's set; the claim's `packages.jsonl` row lists it under `foreign` with flag
  `foreign_document`, disposition `detach` and `route_to: other`, and `after_position` gives its
  place in the envelope. The claim's own documents and bundles never change.
- **Panning seeds** (`correspondence_mail.panning_seed_rate`): one `other` document inside a
  correspondence thread (the vendor's invoice in a dispute, a newsletter in a kickoff, a personal
  note beside the thank-you notes), calibration group `panning_seed`. Routing must leave it in
  the bin however correspondence-like its neighbours are; it carries its kind's triage in
  `other_bin.jsonl`. With the `other` stream's must-not-be-other hard positives, the catch rate
  is scored both ways: misroutes recovered, and `other` documents rightly left in `other`.
