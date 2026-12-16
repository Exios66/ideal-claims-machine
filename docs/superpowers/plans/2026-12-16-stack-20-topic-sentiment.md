# Stack 20: content topic and sentiment on correspondence — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every correspondence document the generator writes is labelled with `content_topic` and `sentiment_label`. That covers typed and handwritten thread documents and the other bin's boundary emails and dunning letters. Both are fields of the mailroom-dataset profile that dojo's scoring does not score yet. Each value is labelled by construction, and the evidence for it is printed in the document.

**Architecture:**
- **Fields.** `ClassSpec` gains `scored`, the fields dojo scores today. `CORRESPONDENCE.field_types` adds the two profile-only fields, so labelling, `gt_fields`, decoding, the audit's vocabulary check and `icm coverage` pick them up through the spec they already read.
- **Topic and tone catalogue.** A new module, `icm/mail/topics.py`, holds the topic and tone catalogue. `generate_correspondence` asks it for each document's tone before the template runs, and for its topic after.
- **Draws.** Tones, and the new subject areas of single memos and notices, come from streams of their own. No existing draw moves.

**Tech Stack:** Python 3.11+, pydantic 2, pytest, ruff 0.16.9 (pinned); a mailroom-dojo checkout via `ICM_MAILROOM_DOJO_SRC`.

**Spec:** `docs/superpowers/specs/2026-12-03-claims-generation-suite-design.md` (section 7's coverage axes; section 9, labels by construction; section 12, invented content). The correspondence scope is in `docs/superpowers/plans/2026-12-06-dfe-other-bin-correspondence-scope.md`, stacks 13–14. The field list is dojo's `config/clients/mailroom-dataset/profile.yaml`, class `correspondence`, at the pinned commit. The value sets come from dojo's label snapshot `labels/hub-ccd040f6/documents.jsonl`.

**Stack:** branch `claude/icm-20-topic-sentiment`, based on `claude/icm-19-dataset-release` (PR 21, head `c8e7e3a`). Merge after it.

## Global Constraints

- No GitHub Actions. Verify locally: `scripts/check.sh`, which lints first with the pinned ruff, then the full suite with `ICM_MAILROOM_DOJO_SRC=/home/user/exios66/mailroom-dojo`, from `.venv`.
- **No session links anywhere** (the repo rule in PR 18's `CLAUDE.md`): no claude.ai session, share or chat link, no `session_…` id and no `Claude-Session` trailer in commits, PR text or files. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` only.
- No model identifiers in the repository.
- Deterministic bytes per config.
- Claim rows, packages, DFE rows and the `other` class's own rows are byte-identical to the base branch for every config in `configs/`. Correspondence rows change only in three ways:
  - the two new label fields, in `gt_fields`, `gt_presence` and the extended `fields`;
  - the extended row's new `label_evidence`;
  - the text the tone lines and the single-scenario subject areas add.
- Every populated label is in its field's vocabulary. Its evidence (cue and tone sentence) is printed verbatim in `doc_text` at T0/Q1.
- The ground truth fed back scores 1.0 under dojo's scorer (verified precision 1.0) for every correspondence subclass.
- dojo's Hub importer accepts every row, with `content_topic` and `sentiment_label` imported as `populated`.
- `icm audit` reports 0 findings.

## Decisions

| Question | Decision |
|---|---|
| Field registration | `CORRESPONDENCE.field_types` holds 13 fields: the 11 it has, plus `content_topic: label` and `sentiment_label: label`. Add `ClassSpec.scored: frozenset[str]`, defaulting to all of `field_types`. For `CORRESPONDENCE` it is the 11. The dojo pin tests compare `scored` with `scoring.yaml`, and all of `field_types` with `profile.yaml`. |
| Vocabularies | `TOPICS`: `general_business`, `energy_market`, `hr_personnel`, `marketing_clients`, `scheduling`, `legal_contracts`, `regulatory`, `it_systems`, `finance_earnings`, `travel_logistics`, `announcements`. `SENTIMENTS`: `neutral`, `positive`, `negative`. Both go in `CORRESPONDENCE.vocabularies`. |
| Topic | Fixed by what the document is about, from the table in Task 2, never drawn on its own. Each row names a **cue**: a phrase the document already prints that states the topic. |
| New subject areas | `single_memo` and `single_notice` documents draw a subject area from `substream(seed, "correspondence-topic", index)`, so the energy, IT and regulatory topics occur. Their bodies are in Task 2. Every other document's body is unchanged. |
| Tone | One draw per thread document, from `substream(seed, "correspondence-tone", index, position)`, uniform over the tones the document allows (Task 2). The tone goes in `t.facts["tone"]`, and the sentence in `t.facts["tone_sentence"]`, before the template runs; both are popped after. A template prints the sentence right after its body line through `_tone(d, t)`. A neutral tone prints nothing. |
| Courtesy notes | They carry their tone in their body: a thank-you is `positive`, a condolence note `negative`, an out-of-office reply `neutral`. That body sentence is the evidence. No tone line is drawn or printed for subclass `other`. |
| Boundary mail (other bin) | Both labels are fixed, with no draw and no new text. The invoice email is `finance_earnings`, `neutral`, cue `invoice`. The dunning letter is `finance_earnings`, `neutral`, cue `balance of`. |
| Evidence | `MailDocument.evidence: dict`, written to the extended row as `label_evidence`. It is `{"content_topic": {"cue": str}, "sentiment_label": {"sentence": str \| None}}`. The sentence is `None` exactly when the tone is neutral. |
| Text noise | `content_topic` and `sentiment_label` belong to the document, so text and scan damage never relabel them, as with `claim_type` and `intent` on claims. They stay `populated` with the generated value at every grade. |

## Review Focus

1. **Other streams must not move.** The tone and subject-area draws must not shift any claim, other-bin or package byte. The test goes in Task 2: `configs/samples.yaml`, `configs/other-bin.yaml` and `configs/foreign-panning.yaml` give identical non-correspondence rows on the base branch and this one.
2. **Damage must not relabel.** At T4 and Q5, `relabel` must not turn either field into `pending_annotation` or `unreadable`, or the Hub import would count them as unlabeled. The test goes in Task 3.
3. **Scoring with the extra fields.** dojo must score a truth that carries 13 fields as 1.0. The scored subset must still equal `scoring.yaml`, so a dojo change cannot hide. The test goes in Task 1, and the perfect-score test in Task 3.
4. **Held-out layouts.** A forwarded email (held-out only) prints the tone sentence in its own body, before the forwarded block. The cue must come from the email's own part. The test goes in Task 2.

---

### Task 1: The fields and their pins

**Files:**
- Modify: `icm/classes/registry.py` (`ClassSpec.scored`, the two fields, `TOPICS`, `SENTIMENTS`, vocabularies)
- Modify: `icm/noise/text.py`, so it never relabels `content_topic` or `sentiment_label` (find how it already spares `claim_type` and `intent`, and extend that)
- Modify: `tests/test_mailroom_dojo.py`, in the correspondence pin tests at lines ~351–360
- Test: `tests/test_topic_sentiment.py` (new)

**Interfaces:**
- Produces:
  - `registry.TOPICS` and `registry.SENTIMENTS` (tuples, in the order in Decisions);
  - `ClassSpec.scored: frozenset[str]`;
  - `CORRESPONDENCE.field_types` with 13 entries;
  - `CORRESPONDENCE.vocabularies["content_topic"]` and `["sentiment_label"]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_correspondence_labels_topic_and_sentiment_but_scores_eleven():
    assert len(CORRESPONDENCE.field_types) == 13
    assert set(CORRESPONDENCE.field_types) - CORRESPONDENCE.scored == {"content_topic", "sentiment_label"}
    assert CORRESPONDENCE.vocabularies["content_topic"] == TOPICS and len(TOPICS) == 11
    assert CORRESPONDENCE.vocabularies["sentiment_label"] == SENTIMENTS == ("neutral", "positive", "negative")

def test_other_classes_score_every_field():
    assert INSURANCE_CLAIM.scored == set(INSURANCE_CLAIM.field_types) and OTHER.scored == set(OTHER.field_types)
```

In `tests/test_mailroom_dojo.py`:
- the scoring-profile test compares `profile.field_types("correspondence")` with `{n: t for n, t in CORRESPONDENCE.field_types.items() if n in CORRESPONDENCE.scored}`;
- the vocabulary test iterates the scored fields only;
- add `test_correspondence_fields_match_the_client_profile`: `profile.yaml` `classes.correspondence.fields`, names and types, equals all 13;
- add `test_topics_and_sentiments_are_the_datasets`: the set of `content_topic` and `sentiment_label` values on the snapshot's correspondence rows equals `TOPICS` and `SENTIMENTS` (skip if the snapshot is absent).

- [ ] **Step 2: Run the tests and confirm they fail**

Run `pytest tests/test_topic_sentiment.py tests/test_mailroom_dojo.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement**

The registry and the text-noise exemption. Until Task 2 supplies values, correspondence rows label both fields `schema_documented_absence`.

- [ ] **Step 4: Run the tests and confirm they pass**

Run the same tests, then `ruff check icm tests scripts`, then the full suite. Every pass is expected. Some tests assert exact correspondence `gt_fields` keys; update them to the 13 fields.

- [ ] **Step 5: Commit and push**

Message: `Correspondence: register content_topic and sentiment_label (profile fields, unscored)`.

### Task 2: Topics and tones, labelled by construction

**Files:**
- Create: `icm/mail/topics.py`
- Modify: `icm/mail/correspondence.py` (`_tone`, the single-scenario subject areas, `generate_correspondence`)
- Modify: `icm/mail/handwritten.py` (`_tone` calls)
- Modify: `icm/mail/boundary.py` (fixed labels and evidence)
- Modify: `icm/mail/matter.py` (`MailDocument.evidence`)
- Modify: `icm/export/mail.py` (extended `label_evidence`)
- Test: `tests/test_topic_sentiment.py`

**Interfaces:**
- Consumes: Task 1's `TOPICS` and `SENTIMENTS`.
- Produces, in `icm/mail/topics.py`:
  - `TONE_LINES: dict[str, tuple[str, ...]]`:
    - positive: "We appreciate your help with this.", "Thank you for your continued partnership.", "We are pleased with the progress so far.";
    - negative: "We are disappointed by how this has been handled.", "This delay has caused us real difficulty.", "We are concerned that this has not been resolved.";
  - `def tones_for(scenario: str, subclass: str) -> tuple[str, ...] | None`. It returns `None` for `other`, whose template decides;
  - `def topic_of(scenario: str, subclass: str, variant: str, facts: dict, doc_text: str) -> tuple[str, str]`, which returns `(topic, cue)` and asserts that the cue is in `doc_text`;
  - `SUBJECT_AREAS = {"single_memo": ("finance_earnings", "energy_market", "it_systems"), "single_notice": ("general_business", "it_systems", "energy_market", "regulatory")}`.
- In `correspondence.py`: `def _tone(d: Doc, t: Thread) -> None` prints `t.facts["tone_sentence"]` when one is set.

**Allowed tones** (`tones_for`):
- `vendor_dispute`: all subclasses `("negative",)`;
- `demand` and `attorney_demand`, in any scenario: `("negative",)`;
- `press_release`, and `email` in `kickoff` or `launch`: `("positive", "neutral")`;
- everything else, except `other`: `("neutral", "positive", "negative")`.

**Topic table** (`topic_of`; each cue is a phrase the document prints):

| Scenario | Subclass / variant | Topic | Cue |
|---|---|---|---|
| vendor_dispute | email / forwarded_email | general_business | `has not arrived` |
| vendor_dispute | letter | legal_contracts | `do not match the order` |
| vendor_dispute | handwritten_letter | general_business | `still have not` |
| vendor_dispute, single_demand | demand / handwritten_demand | finance_earnings | `Demand for payment` (typed) / `owed on` or `I paid` (handwritten, whichever is printed) |
| vendor_dispute, single_attorney_demand | attorney_demand | legal_contracts | `file suit` |
| kickoff | memo / memo_reply | general_business | `Project {project}` |
| kickoff | meeting_request, email | scheduling | `kickoff meeting` / `Book the follow-up review` |
| policy_change | memo, notice, memo_reply | by policy: remote work → hr_personnel; travel and expense → travel_logistics; building access → general_business; records retention → regulatory | the policy's name |
| launch | email | marketing_clients | `press release` |
| launch, single_press | press_release | announcements | `today announced` |
| courtesy | other / notecard | thanks → general_business; condolence → hr_personnel; out-of-office → scheduling | `hospitality` or `host us` / `loss` / `out of the office` |
| single_letter | letter / handwritten_letter | legal_contracts (renewal) / scheduling (visit) | `service agreement` / `visit` |
| single_memo | memo | the drawn area (below) | the area's cue |
| single_meeting | meeting_request | scheduling | `MEETING REQUEST` |
| single_notice | notice | the drawn area (below) | the area's cue |

**Single-scenario subject areas.** `finance_earnings` (memo) and `general_business` (notice) keep the existing bodies, with cues `purchasing` and `building maintenance`. The new bodies, with subject, body and cue:
- memo, `energy_market`: subject "Winter natural gas supply contract"; body "Our natural gas supply contract renews in November. Wholesale prices have risen, and the renewal options are compared below."; cue `natural gas supply contract`.
- memo, `it_systems`: subject "Move to the new email system"; body "All staff move to the new email system next month. Accounts are migrated over the weekend."; cue `new email system`.
- notice, `it_systems`: subject `Notice of scheduled network outage on {date}`; body `The office network and phone system will be offline for an upgrade on {date}.`; cue `network outage`.
- notice, `energy_market`: subject "Notice of electricity rate change"; body `Our electricity supplier will change its rates on {date}. Building energy charges will be updated.`; cue `electricity rate`.
- notice, `regulatory`: subject `Notice of fire safety inspection on {date}`; body `The city fire marshal will inspect {t.ours} on {date}, as the fire code requires.`; cue `fire safety inspection`.

`{date}` is the notice's existing `effective` date. The area is drawn before the template runs, and the template reads it from `t.facts["area"]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_every_correspondence_document_is_labelled_with_printed_evidence(rows):
    for gt, ext, text in rows:            # correspondence rows of a T0 dataset with handwriting and boundary mail
        v = decode_fields(gt["gt_fields"], dict(CORRESPONDENCE.field_types))
        assert v["content_topic"] in TOPICS and v["sentiment_label"] in SENTIMENTS
        ev = ext["label_evidence"]
        assert ev["content_topic"]["cue"] in text
        sentence = ev["sentiment_label"]["sentence"]
        assert (sentence is None) == (v["sentiment_label"] == "neutral")
        if sentence:
            assert sentence in text

def test_tone_lines_follow_the_tone(rows):
    # positive/negative typed or handwritten non-other docs print exactly one TONE_LINES[tone] sentence and none
    # of the other tone's; neutral prints none
def test_demands_and_disputes_are_negative(rows): ...
def test_every_topic_and_sentiment_is_reached(): ...      # configs/correspondence.yaml at n_matters 240: all 11 topics, all 3 sentiments
def test_forwarded_email_cue_is_in_its_own_part(rows): ...  # cue and tone sentence index < the "Forwarded message" index
def test_other_streams_are_untouched(tmp_path): ...
    # base-branch sha256 per file of non-correspondence rows for samples, other-bin, foreign-panning,
    # recorded in tests/data/stack20-unchanged.json in this step before implementing; equal after
```

- [ ] **Step 2: Record the fixture, then run the tests and confirm they fail**

Record the fixture on the base tree. Run `pytest tests/test_topic_sentiment.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement the catalogue, the template changes and the export key**

- [ ] **Step 4: Run the tests and confirm they pass**

Run `pytest tests/test_topic_sentiment.py tests/test_correspondence.py tests/test_handwritten.py tests/test_other_bin.py tests/test_foreign_panning.py -q`, then lint and the full suite. Expected: PASS.

- [ ] **Step 5: Commit and push**

Message: `Correspondence: topic and tone by construction, with printed evidence`.

### Task 3: Audit, dojo conformance, checks, docs and PR

**Files:**
- Modify: `icm/audit/contract.py` (the evidence check on correspondence rows)
- Modify: `tests/test_mailroom_dojo.py`, `tests/test_topic_sentiment.py`
- Modify: `scripts/check.sh` (only if the correspondence stage needs a new assertion)
- Modify: `README.md` (correspondence section), `docs/handoff/mailroom-dojo-requirements.md` (ask dojo to admit both fields when it chooses; the generator already labels them)

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces: `_evidence_findings(row, ext, text) -> list[str]`.
  - Both fields must be populated, unless the row is from a T1–T4 grade.
  - The cue must be in the text it was printed in: `doc_text` at T0/Q1, or the scan rendition's `clean_text` at Q2–Q5. At T1–T4 the check is skipped, because no clean text is kept.
  - A non-neutral label needs its sentence printed there; a neutral label needs none.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("breakage, finding", [
    (lambda gt, ext: _set(gt, "content_topic", "weather"), "content_topic"),
    (lambda gt, ext: ext["label_evidence"]["content_topic"].update(cue="no such phrase"), "cue is not in the text"),
    (lambda gt, ext: _set(gt, "sentiment_label", "neutral"), "sentiment_label 'neutral' disagrees with its evidence"),
])
def test_audit_catches_broken_topic_or_sentiment(dataset, tmp_path, breakage, finding): ...

@pytest.mark.parametrize("grade", [{"text_grade": "T4"}, {"image_grade": "Q5", "renditions": ["text", "pdf", "png"]}])
def test_damage_never_relabels_topic_or_sentiment(tmp_path, grade): ...
    # small correspondence set at T0 and at the grade: equal values, presence populated on every row
```

In `tests/test_mailroom_dojo.py`:
- the correspondence perfect-score test feeds all 13 fields as truth and asserts `overall == 1.0` and `verified_precision == 1.0` per subclass;
- the Hub import test asserts that both fields import as `populated` with the generated value.

- [ ] **Step 2: Run the tests and confirm they fail**

Run them. Expected: the breakage cases FAIL.

- [ ] **Step 3: Implement the audit check, then update the docs**

- [ ] **Step 4: Verify**

- `scripts/check.sh` passes end to end: lint, the suite, and every stage deterministic and conforming;
- `icm audit` on `configs/correspondence.yaml` and `configs/mailroom-balance.yaml` outputs reports 0 findings;
- `icm coverage` on the balance set lists both fields, with `dominant` below 0.9.

- [ ] **Step 5: Commit, push and open the draft PR**

Commit, push, and open a draft PR titled "Stack 20: content topic and sentiment on correspondence", base `claude/icm-19-dataset-release`. The body follows the stack's PR style: What, Evidence, Stack. It ends with the generic Claude Code footer only, with no session link. Read the body back after creating it.
