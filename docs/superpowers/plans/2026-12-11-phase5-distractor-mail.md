# Phase 5, part 3: unrelated mail in the stream — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Interleave unrelated mail (mailroom-dojo class `correspondence`) with the claim files, labelled by construction against dojo's correspondence fields, so a dataset tests class routing and matter grouping as well as claim extraction.

**Architecture:** The generator becomes class-aware through one registry (`contract.CLASSES`), and the dataset keeps one row format with two classes. Each claim index may bring one piece of unrelated mail. The mail has its own world (`MailPiece`), its own templates and its own single-document matter, and it runs through the same text, scan, export and audit paths, which look up the field contract by `DocumentLabel.doc_class`. A new `streams.jsonl` lays the inbound documents of several matters out in arrival order, one stream per split, as the ground truth for grouping. Claims, packages and every existing output are byte-identical whether or not mail is turned on.

**Tech Stack:** Python 3.13, pydantic 2, pytest; Playwright/Chromium, pypdf, tesseract (render and scan extras); pyarrow (Hub export); a mailroom-dojo checkout via `ICM_MAILROOM_DOJO_SRC`.

**Spec:** `docs/superpowers/specs/2026-12-03-claims-generation-suite-design.md`:
- section 7, the "Claim file shape" axis ("stream mixed with unrelated mail");
- section 9, layer 4 ("unrelated mail interleaved"; labelled with `matter_id`, `group_role` and `related_document_ids`);
- section 10, the outputs;
- section 12, invented names only;
- section 13, phase 5 ("streams with distractors"; "grouping and review expectations scored").

The correspondence contract is read from mailroom-dojo at the commit pinned in `icm/schema/contract.py` (`MAILROOM_DOJO_COMMIT`):
- `config/clients/mailroom-dataset/scoring.yaml`, class `correspondence`;
- `config/clients/mailroom-dataset/extraction-schema/correspondence/core.v3.yaml`;
- `packages/dictionaries/.../communication_type.yaml`, `urgency.yaml` and `correspondence_intent.yaml`.

## Global Constraints

- No GitHub Actions. Verify locally with `scripts/check.sh` and the full suite (`ICM_MAILROOM_DOJO_SRC=/home/user/exios66/mailroom-dojo`, from `.venv`).
- Deterministic bytes per config: the same config writes the same files.
- With `distractor_rate: 0` (the default), every output file is byte-identical to the current branch, except `manifest.json`. It gains the config key `distractor_rate` and the coverage axis `doc_class`.
- With `distractor_rate > 0`, every claim row, package and rendition stays byte-identical to the same config at 0. Mail only adds rows, files and the new stream file.
- Every populated `id`/`name`/`date` label is verbatim in `doc_text`, and every `money` label is printed as `$1,234.56`.
- The ground truth fed back scores 1.0 under dojo's scorer, with verified precision 1.0.
- `icm audit` reports 0 findings.
- dojo's Hub importer accepts every row: `unparseable_gt_fields == []`, and every text is verified.
- All people, firms, agencies and products are invented (spec section 12). No real names, seals or form numbers.
- Commits end with the session trailers (`Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_013HpAdNtAUJzw3au6SkkvFn`). No model identifiers in the repository.
- Branch `claude/icm-10-distractor-mail`, stacked on `claude/icm-09-file-defects`. Push after every task, as a stacked draft PR.

## Decisions (the executor cannot make these alone)

| Question | Decision |
|---|---|
| Correspondence fields | All 13 fields of the dojo profile's `correspondence` class, labelled on every row. **Scored today (11, `scoring.yaml`):** `sender` name, `recipient` name, `additional_recipients` entity_list, `communication_type` label, `communication_date` date, `demand_amount` money, `action_items` entity_list, `urgency` label, `intent` label, `subject_matter` free_text, `keywords` entity_list:name. **Labelled for future targeting (2, profile only):** `content_topic` label, `sentiment_label` label. `ClassContract.field_types` holds all 13; `ClassContract.scored` names the 11, so a later schema change only moves names between the two. dojo's scorer already scores both when a label carries them, and ground truth fed back stays 1.0 (checked against the pinned checkout, 2026-12-11). |
| `content_topic` values | The 11 topics of the mailroom dataset's correspondence labels (dojo snapshot `labels/hub-ccd040f6`): general_business, energy_market, hr_personnel, marketing_clients, scheduling, legal_contracts, regulatory, it_systems, finance_earnings, travel_logistics, announcements. |
| `sentiment_label` values | neutral, positive, negative (same snapshot). |
| How the generator assigns them | **By construction, never by guessing.** Each mail kind has scenarios, and each scenario fixes the topic and carries a topic cue: a phrase printed in the body that states the topic (for example "the open enrollment window for benefits" for hr_personnel). The sentiment comes from a tone drawn per piece from the scenario's allowed tones. A positive or negative tone prints one tone sentence from `TONE_LINES[tone]`; neutral prints none. The sidecar (`extended.jsonl`, `label_evidence`) records `{"content_topic": {"scenario", "cue"}, "sentiment_label": {"tone_sentence"}}`, and the cue and sentence are verbatim in the text. |
| Core | `("sender", "recipient", "communication_date")`, from `core.v3`. The audit requires `sender` and `communication_date` on every correspondence row. A press release has no recipient. |
| Vocabularies | `communication_type`: email, memo, letter, notice, demand, attorney_demand, press_release, meeting_request, other. `urgency`: routine, time-sensitive, urgent, critical. `intent`: payment_demand, notice, analysis, request, update, meeting_invite, press_communication, other. |
| Subclass | `expected_subclass` = `communication_type` (dojo's subclass tokens are the communication types). |
| Routing columns | `expected` `correspondence`; `expected_specialist` `correspondence_specialist`; `group_role` `standalone`; `thread_position` 1; `thread_size` 1; `related_document_ids` `[]`; `expected_stage` `archived`, unless text or scan noise loses a core field. |
| Kinds (8; every type except `other`) | See the table in Task 2. |
| How much mail | `distractor_rate` (0–1, default 0) is the chance that claim index *i* brings one piece of mail. It is drawn from `substream(seed, "mail", i)`, never from a claim stream. |
| Identity | `mail_id` `ICM-MAIL-{index:06d}`; matter `ICM-MAIL-s{seed}-{index:06d}`; filename stem `icm-s{seed}-{index:06d}-mail-{kind}` (with `_` → `-`), salted to its matter's split like claim files. |
| Noise | Mail takes the dataset's text grade and scan grade. It gets no content noise, fill noise or file defects, because those are claimant and claim-file layers. |
| Packages | Packages stay claims only. Mail is never in a package. |
| Streams | `streams.jsonl`, written whenever `distractor_rate > 0`. Build one stream per split and per block of `STREAM_CLAIMS = 5` consecutive claims of that split, taken in index order. A stream holds those claims' inbound documents (their `claim_submission` members, including strays and duplicates) plus the mail of the same indices. The arrival order is a random merge (`substream(seed, "stream", split, block)`) that keeps each matter's own order. |

## Review Focus

1. **Hub export of a mixed dataset.** `export/hub.py::_schema` types the columns from the first row only. Mail metadata has different keys, so a mail row first or a claim row first must both export, with every row's metadata kept. The test goes in Task 7.
2. **Text and scan grades on mail.** `noise/text.py::relabel` uses the claim class's `CORE_FIELDS` and `LIST_FIELDS`. Under T3/T4 or Q5, a mail row must route to review with `reporting_incomplete` only when it loses `sender`, `recipient` or `communication_date`. The test goes in Task 4.
3. **Turning mail on must not shift a claim.** Substream leakage or filename collisions could change claim rows. Claim rows, packages and PDFs must be byte-identical at rates 0 and 0.5. The test goes in Task 3, and the PDF check in Task 7's `check.sh` stage.
4. **Manifest label completeness.** `_label_completeness` counts the claim fields on every row, so mail would show 17 "missing" codes per row. Each row must be counted on its own class's fields, with `needs_annotation == 0`. The test goes in Task 4.
5. **Topic and sentiment under damage.** At T4 or Q5 the cue or tone sentence may be garbled, but `content_topic` and `sentiment_label` must keep their generated values (they are never relabelled `unreadable`, like `claim_type` and `intent` on claims). The test goes in Task 4: after `apply_grade(..., "T4")`, both values equal the T0 ones on every mail row.
6. **Split leakage through streams.** A stream must never mix train and test documents. Every mail filename's split must equal its matter's split. The test goes in Task 6.

---

### Task 1: Class contracts

**Files:**
- Modify: `icm/schema/contract.py`
- Modify: `icm/schema/extraction.py`
- Modify: `icm/schema/labels.py`
- Test: `tests/test_contract_classes.py` (new)
- Test: `tests/test_mailroom_dojo.py`

**Interfaces:**
- Produces:
  - In `contract`:
    - `@dataclass(frozen=True) class ClassContract`, with members `doc_type: str`, `specialist: str`, `field_types: dict[str, str]`, `core_fields: tuple[str, ...]`, `required: tuple[str, ...]`, `subclasses: tuple[str, ...]`, and the property `list_fields -> frozenset[str]`;
    - `INSURANCE_CLAIM: ClassContract`, built from the existing constants. The module-level names (`DOC_TYPE`, `FIELD_TYPES`, `LIST_FIELDS`, `CORE_FIELDS`, `SPECIALIST`) stay as they are, as aliases;
    - `CORRESPONDENCE: ClassContract`;
    - `CLASSES: dict[str, ClassContract]`;
    - `def for_class(doc_class: str) -> ClassContract` (raises `KeyError` naming the known classes);
    - `COMMUNICATION_TYPES`, `URGENCIES`, `CORRESPONDENCE_INTENTS`, `TOPICS`, `SENTIMENTS` (tuples, in the order given in Decisions);
    - `ClassContract.scored: frozenset[str]`, the fields dojo scores today (all 17 for insurance_claim; the 11 for correspondence).
  - In `extraction`:
    - `class CorrespondenceExtraction(BaseModel)`: the 13 fields, with an empty scalar `None` and an empty list `[]`. Validators check the five vocabularies (adding `TOPICS` and `SENTIMENTS`) and `demand_amount >= 0`;
    - `MODELS: dict[str, type[BaseModel]] = {"insurance_claim": ClaimExtraction, "correspondence": CorrespondenceExtraction}`.
  - In `labels`: `DocumentLabel.doc_class: str = "insurance_claim"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_registry_holds_both_classes():
    assert set(contract.CLASSES) == {"insurance_claim", "correspondence"}
    c = contract.for_class("correspondence")
    assert c.core_fields == ("sender", "recipient", "communication_date") and c.required == ("sender", "communication_date")
    assert len(c.field_types) == 13 and c.scored == set(c.field_types) - {"content_topic", "sentiment_label"}
    assert c.list_fields == {"additional_recipients", "action_items", "keywords"}
    assert contract.for_class("insurance_claim").field_types is contract.FIELD_TYPES

def test_unknown_class_names_the_known_ones():
    with pytest.raises(KeyError, match="correspondence"):
        contract.for_class("memo")

def test_correspondence_vocabularies_are_enforced():
    with pytest.raises(ValidationError):
        CorrespondenceExtraction(communication_type="fax")
    with pytest.raises(ValidationError):
        CorrespondenceExtraction(urgency="asap")
    with pytest.raises(ValidationError):
        CorrespondenceExtraction(content_topic="weather")
    with pytest.raises(ValidationError):
        CorrespondenceExtraction(sentiment_label="mixed")
    assert CorrespondenceExtraction(intent="payment_demand", demand_amount=10.0).demand_amount == 10.0
```

In `tests/test_mailroom_dojo.py`, add pin checks next to the existing insurance ones:

```python
def test_correspondence_fields_match_the_scoring_profile(profile): ...
    # scoring.yaml correspondence fields and types == {n: t for n, t in field_types.items() if n in scored}
def test_correspondence_fields_match_the_client_profile(): ...
    # profile.yaml classes.correspondence.fields: names and types == contract.CORRESPONDENCE.field_types (all 13)
def test_correspondence_vocabularies_and_core_match_dojo(): ...
    # urgency, communication_type and intent tokens equal ours; core.v3 field names == core_fields
```

- [ ] **Step 2:** Run `pytest tests/test_contract_classes.py -q`. Expected: it fails on import (`CLASSES` is undefined).
- [ ] **Step 3:** Implement the interfaces above. Keep every existing name's value unchanged.
- [ ] **Step 4:** Run `pytest tests/test_contract_classes.py tests/test_mailroom_dojo.py -q`. Expected: pass. Then run the full suite: unchanged.
- [ ] **Step 5:** Commit with the message "Class contracts: correspondence beside insurance_claim, pinned to dojo" and push.

### Task 2: The mail world, templates and labels

**Files:**
- Modify: `icm/schema/world.py` (add `MailPiece`)
- Create: `icm/templates/mail_topics.py` (scenarios and tone lines: data only)
- Create: `icm/world/mail.py`
- Create: `icm/templates/mail.py`
- Modify: `icm/render/text.py` (`label_mail`; `_label` takes the class contract)
- Modify: `icm/render/to_html.py:24` (look up a run's field type in either class)
- Test: `tests/test_mail.py` (new)

**Interfaces:**
- Consumes: Task 1 (`contract.CORRESPONDENCE`, `MODELS["correspondence"]`).
- Produces:
  - `class MailPiece(_Model)`, with `mail_id: str`, `index: int`, `kind: str`, `scenario: str`, `tone: str`, `date: date`, `sender: Party`, `recipient: Party | None`, `cc: list[str]`, `amount_cents: int | None`, `details: dict[str, str]`.
  - In `icm/templates/mail_topics.py`:
    - `@dataclass(frozen=True) class Scenario`, with `key: str`, `kinds: tuple[str, ...]`, `topic: str`, `cue: str`, `body: str` (a format string over the piece's details), `tones: tuple[str, ...]`, and `action: str | None`;
    - `SCENARIOS: dict[str, Scenario]`;
    - `TONE_LINES: dict[str, tuple[str, ...]]`, keyed `"positive"` and `"negative"`.

    Every topic in `contract.TOPICS` has at least one scenario, and every kind has at least two scenarios. The tones follow the kind: demands and attorney demands are only negative; press releases are positive or neutral; the other kinds allow all three.
  - `def sample_mail(rng: random.Random, index: int, kind: str, as_of: date) -> MailPiece`, in `icm/world/mail.py`. It draws the scenario uniformly from those listing `kind`, then the tone uniformly from the scenario's `tones`. The date is `as_of - randint(1, 60)` days. Names come from `world.sampler._person`, `ref.BUSINESSES`, `ref.LAW_FIRMS`, `ref.AGENCIES` and `ref.CARRIERS`.
  - `KINDS: dict[str, float]`, in `icm/templates/mail.py`: equal weights over the 8 kinds below.
  - `TEMPLATES: dict[str, Callable[[MailPiece], tuple[Doc, DocumentLabel]]]`, in the same file.
  - `def label_mail(doc: Doc, mail_id: str, kind: str, values: dict) -> DocumentLabel`, in `icm/render/text.py`. It returns `doc_class="correspondence"` and `group_role="standalone"`, and labels only the fields in `values`. Every other field is `schema_documented_absence`.

| Kind | Sender → recipient | Intent | Urgency | Prints and labels, beyond sender, recipient and date |
|---|---|---|---|---|
| `email` | an agency producer → a carrier underwriter | request | routine | cc (`additional_recipients`), one `action_items` entry |
| `memo` | a carrier facilities manager → "All Claims Staff" | update | routine | — |
| `letter` | a policyholder → the carrier's customer service | update | routine | — (a change of address) |
| `notice` | a building manager → the carrier's office | notice | time-sensitive | one `action_items` entry |
| `meeting_request` | a vendor account manager → a claims manager | meeting_invite | routine | one or two `action_items` entries |
| `demand` | a supplier → the carrier's accounts payable | payment_demand | time-sensitive | `demand_amount` |
| `attorney_demand` | a law firm (`ref.LAW_FIRMS`) → the carrier | payment_demand | urgent | `demand_amount`, cc |
| `press_release` | an invented company → no recipient | press_communication | routine | `recipient` absent |

`communication_type` = kind. `content_topic` = the scenario's topic. `sentiment_label` = the piece's tone. The body prints the scenario's `cue`, plus one `TONE_LINES[tone]` sentence when the tone is positive or negative. Templates set `Doc.entities["label_evidence"]` to the evidence named in Decisions, and the export copies it to the extended row. `subject_matter` is a generated sentence that is not checked verbatim, as on claims. `keywords` are names printed in the text, at most 8.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("kind", sorted(mail_templates.KINDS))
def test_each_kind_renders_and_labels_what_it_prints(kind):
    piece = sample_mail(random.Random(3), 7, kind, date(2026, 12, 1))
    doc, label = mail_templates.TEMPLATES[kind](piece)
    assert label.doc_class == "correspondence" and label.group_role == "standalone"
    assert render_text(doc).text() == label.doc_text
    for name, f in label.fields.items():
        if f.presence == "populated" and contract.CORRESPONDENCE.field_types[name] in ("name", "date", "id"):
            assert str(f.value) in label.doc_text, name
        for (s, e), p in zip(f.spans, f.as_printed):
            assert label.doc_text[s:e] == p
    assert label.fields["communication_type"].value == kind
    MODELS["correspondence"].model_validate({n: f.value for n, f in label.fields.items()})

def test_required_fields_are_always_stated(): ...   # sender and communication_date populated for every kind; recipient for all but press_release

def test_topic_and_sentiment_are_labelled_from_what_is_printed():
    # over 400 draws: every piece labels content_topic and sentiment_label (populated, in vocabulary);
    # the topic equals SCENARIOS[piece.scenario].topic and its cue is in doc_text;
    # positive or negative tone: exactly one TONE_LINES[tone] sentence is in doc_text and none of the other tone's;
    # neutral: no TONE_LINES sentence at all
def test_every_topic_and_sentiment_is_reached(): ...  # 400 draws over the 8 kinds reach all 11 topics and all 3 sentiments
def test_scenarios_cover_topics_and_kinds(): ...      # each topic has a scenario; each kind has >= 2; demand tones == ("negative",)
def test_demands_state_their_amount(): ...          # demand and attorney_demand: demand_amount populated and printed as $x,xxx.xx
def test_same_draw_same_mail(): ...                  # sample_mail with equal seeds gives equal MailPiece and doc_text
```

- [ ] **Step 2:** Run `pytest tests/test_mail.py -q`. Expected: it fails on import.
- [ ] **Step 3:** Implement. Use the `design` value `letter` for letter, memo, notice, demand and attorney_demand; `report` for press_release; and `form` for email and meeting_request (a header block). Set `Doc.issuer` to the sender's name.
- [ ] **Step 4:** Run `pytest tests/test_mail.py tests/test_render.py -q`. Expected: pass.
- [ ] **Step 5:** Commit with the message "Unrelated mail: eight correspondence kinds, labelled by construction" and push.

### Task 3: Generation and config

**Files:**
- Modify: `icm/config.py`
- Modify: `icm/cli.py`
- Modify: `icm/generate.py`
- Test: `tests/test_mail.py`

**Interfaces:**
- Consumes: Task 2 (`sample_mail`, `TEMPLATES`, `KINDS`).
- Produces:
  - `GenConfig.distractor_rate: float = Field(0.0, ge=0, le=1)`;
  - the CLI flag `--distractor-rate`;
  - `@dataclass class GeneratedMail`, with `mail: MailPiece`, `document: DocumentLabel` and `layout: Doc`;
  - `def generate_mail(cfg: GenConfig, index: int) -> GeneratedMail | None`. It draws `substream(cfg.seed, "mail", index)` for the chance and the kind, and `substream(cfg.seed, "mail-piece", index)` for the piece.

- [ ] **Step 1: Write the failing tests**

```python
def test_mail_never_touches_a_claim():
    base = GenConfig(n_claims=12, seed=5)
    with_mail = base.model_copy(update={"distractor_rate": 0.8})
    for i in range(12):
        assert generate_claim(with_mail, i) == generate_claim(base, i)

def test_rate_sets_how_often_mail_comes():
    cfg = GenConfig(n_claims=400, seed=5, distractor_rate=0.5)
    n = sum(generate_mail(cfg, i) is not None for i in range(400))
    assert 160 < n < 240 and all(generate_mail(cfg.model_copy(update={"distractor_rate": 0.0}), i) is None for i in range(50))

def test_every_kind_comes_eventually(): ...   # 400 indices at rate 1.0 reach all 8 kinds
```

- [ ] **Step 2:** Run the tests. Expected: they fail.
- [ ] **Step 3:** Implement the interfaces above.
- [ ] **Step 4:** Run the tests. Expected: pass.
- [ ] **Step 5:** Commit and push.

### Task 4: Export rows, noise and renditions for mail

**Files:**
- Modify: `icm/export/mailroom.py`
- Modify: `icm/noise/text.py`
- Test: `tests/test_mail.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces, all in `icm/export/mailroom.py` unless noted:
  - `def mail_matter_of(cfg, index) -> str`;
  - `def filename_for(stem: str, matter: str) -> str`, the salt loop factored out of `filename_of` (which then calls it);
  - `encode_gt_fields(doc)` and `decode_gt_fields(gt, doc_class="insurance_claim")`, both class-aware through `contract.for_class`;
  - `def mail_rows_for(cfg, mail: GeneratedMail, record: dict | None) -> dict[str, dict]`, which returns `{"default", "ground_truth", "extended"}` with the Decisions' routing columns.
    - The metadata holds `intake_channel`, `record_id` (`"{mail_id}:{kind}"`), `source_dataset`, `icm_mail_id`, `icm_doc_kind` and `icm_quality_grade`.
    - The extended row holds `document_id`, `filename`, `mail_id`, `doc_kind`, `doc_class`, `quality_grade` and `fields`, plus `text_noise` or `scan_noise` as on claims;
  - `write_renditions` is split so its per-document body (`_render_document(cfg, layout, label, row, renderer, out, skin_key: tuple[str, int, str], fill: dict | None) -> dict`) serves claims and mail alike. Mail gets no fill;
  - `_label_completeness` counts each row on `contract.for_class(row["expected"]).field_types`;
  - the coverage axis `doc_class` (open), counted for every document;
  - `noise/text.py::_relabel_field` and `relabel` take the list and core fields from `contract.for_class(doc.doc_class)`;
  - `_generate_into` calls `generate_mail(cfg, gen.claim.index)` after each claim. Mail goes through the text grade, then renditions, then the scan grade (when `image_grade != "Q1"`), then `mail_rows_for`. Its rows are appended after that claim's rows.

- [ ] **Step 1: Write the failing tests**

```python
def test_mail_rows_are_correspondence(tmp_path):
    write_dataset(GenConfig(n_claims=30, seed=9, distractor_rate=0.6), tmp_path)
    rows = [json.loads(l) for l in (tmp_path / "ground_truth.jsonl").read_text().splitlines()]
    mail = [r for r in rows if r["expected"] == "correspondence"]
    assert mail and all(r["expected_specialist"] == "correspondence_specialist" and r["group_role"] == "standalone"
                        and r["related_document_ids"] == [] and r["split"] == matter_split(r["matter_id"]) for r in mail)
    assert set(json.loads(mail[0]["gt_fields"]["gt_presence"])) == set(contract.CORRESPONDENCE.field_types)

def test_claim_rows_are_unchanged_by_mail(tmp_path): ...
    # default/ground_truth/extended rows whose expected is insurance_claim, and bundles_*, byte-equal to rate 0

def test_label_completeness_counts_each_class_on_its_own_fields(tmp_path): ...
    # manifest label_completeness: needs_annotation == 0, and field_labels == 17*claims + 13*mail

def test_heavy_text_noise_routes_mail_only_on_its_own_core(tmp_path): ...
    # text_grade T4: a mail row is in review with reporting_incomplete iff sender, recipient or communication_date is unreadable

def test_topic_and_sentiment_survive_damage(tmp_path): ...  # T4 and T0 sets of one config: every mail row's content_topic and sentiment_label are equal and populated
def test_mail_renders_to_pdf(tmp_path): ...   # skip without Chromium; renditions.jsonl has a pdf for every mail row; the PDF text equals doc_text
```

- [ ] **Step 2:** Run the tests. Expected: they fail.
- [ ] **Step 3:** Implement the interfaces above.
- [ ] **Step 4:** Run `pytest tests/test_mail.py tests/test_text_noise.py tests/test_claim_files.py -q`. Expected: pass. Then run the full suite: pass.
- [ ] **Step 5:** Commit and push.

### Task 5: Class-aware audit

**Files:**
- Modify: `icm/audit/contract.py`
- Test: `tests/test_mail.py`

**Interfaces:**
- Consumes: Task 1 (`for_class`, `MODELS`) and Task 4 (`decode_gt_fields(gt, doc_class)`).
- Produces: `_audit_rows` resolves each row's contract from `row["expected"]`. Its checks become:
  - an unknown class is a finding;
  - the subclass must be in that class's tokens;
  - validation uses `MODELS[class]`;
  - verbatim checks (`id`/`name`/`date` in the text; money as `$x,xxx.xx`) iterate that class's field types;
  - the entity-list verbatim check covers the claim fields it covers today, plus `action_items` and `additional_recipients` on correspondence;
  - the insurance core check applies to `CLAIM_LEVEL_ROLES` only;
  - a correspondence row must have every `required` field populated, unless that field is unreadable;
  - a lost core field must route to review, as now, per class;
  - a correspondence matter must hold exactly one document;
  - on correspondence, `content_topic` and `sentiment_label` must be populated. The extended row's `label_evidence` must back them:
    - the cue is in the text it was printed in. That is `doc_text` at T0/Q1; at a scan grade, the rendition's `clean_text`. At T1–T4 no clean text is stored, so the evidence check is skipped and the labels stay as generated: the topic and tone belong to the document, and damage to the text does not change them;
    - a positive or negative label has its tone sentence there;
    - a neutral label has no tone sentence.

- [ ] **Step 1: Write the failing tests** (copy a dataset, break one thing, and expect one named finding)

```python
@pytest.mark.parametrize("breakage, finding", [
    (lambda r: r.update(expected="memo"), "unknown class 'memo'"),
    (lambda r: r.update(expected_subclass="fax"), "unknown subclass 'fax'"),
    (lambda r: _set_gt(r, "sender", "Nobody Atall"), "sender value 'Nobody Atall' is not in the text verbatim"),
    (lambda r: _set_gt(r, "urgency", "asap"), "labels break the extraction schema"),
    (lambda r: _drop(r, "communication_date"), "correspondence lacks required fields: ['communication_date']"),
    (lambda r: _set_gt(r, "content_topic", "weather"), "labels break the extraction schema"),
    (lambda r: _drop(r, "sentiment_label"), "fields without a decided label: ['sentiment_label']"),
    (lambda r: _set_evidence(r, "content_topic", cue="no such phrase"), "content_topic cue is not in the text"),
    (lambda r: _set_gt(r, "sentiment_label", "negative"), "sentiment_label 'negative' disagrees with its evidence"),
])
def test_audit_catches_broken_mail(mail_dataset, tmp_path, breakage, finding): ...

def test_a_clean_mixed_dataset_passes(mail_dataset):
    assert audit(mail_dataset) == []
```

- [ ] **Step 2:** Run the tests. Expected: the breakage cases fail (there are no such findings yet), and the clean dataset gives class findings.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest tests/test_mail.py tests/test_audit*.py -q` and the full suite. Expected: pass.
- [ ] **Step 5:** Commit and push.

### Task 6: Streams, the grouping truth

**Files:**
- Create: `icm/export/streams.py`
- Modify: `icm/export/mailroom.py` (write `streams.jsonl` and list it in the manifest)
- Modify: `icm/audit/contract.py` (`audit_streams`)
- Test: `tests/test_streams.py` (new)

**Interfaces:**
- Consumes: Task 4's rows, and `bundles.members("claim_submission", ...)`.
- Produces:
  - `STREAM_CLAIMS = 5`;
  - `def build_streams(cfg, inbound: list[tuple[int, str, list[dict]]]) -> list[dict]`. Each input is `(claim_index, split, entries)`: one claim's inbound entries, followed by its mail. Each entry is `{"document_id", "filename", "matter_id", "doc_class", "group_role"}`. The function returns records `{"stream_id": "ICM-STREAM-s{seed}-{split}-{block:04d}", "split", "claims": [indices], "documents": [entries]}`;
  - `def audit_streams(root, truth_by_id) -> list[str]`.

The merge that keeps each matter's order, the one algorithm the signature leaves open:

```python
def _merge(sequences: list[list[dict]], rng: random.Random) -> list[dict]:
    queues = [list(s) for s in sequences if s]
    out = []
    while queues:
        weights = [len(q) for q in queues]          # uniform over all interleavings
        q = rng.choices(queues, weights=weights)[0]
        out.append(q.pop(0))
        queues = [x for x in queues if x]
    return out
```

- [ ] **Step 1: Write the failing tests**

```python
def test_every_inbound_document_is_in_exactly_one_stream(dataset): ...   # submission members + mail; no carrier letter
def test_a_stream_never_mixes_splits(dataset): ...                       # every entry's split == the stream's split
def test_each_matter_keeps_its_own_order(dataset): ...                   # per matter, entries in thread_position order
def test_streams_interleave(dataset): ...                                # at least one stream where two matters alternate
def test_entries_carry_their_rows_matter(dataset): ...                   # entry matter_id == ground_truth matter_id
def test_no_streams_without_mail(tmp_path): ...                          # rate 0: no streams.jsonl, manifest unchanged
def test_audit_catches_a_stream_out_of_order(dataset, tmp_path): ...     # swap two entries of one matter -> a finding
```

- [ ] **Step 2:** Run the tests. Expected: they fail.
- [ ] **Step 3:** Implement. `write_dataset` collects the inbound entries per claim and writes the streams after generation. `audit()` calls `audit_streams` when `streams.jsonl` exists.
- [ ] **Step 4:** Run `pytest tests/test_streams.py -q` and the full suite. Expected: pass.
- [ ] **Step 5:** Commit and push.

### Task 7: Hub export, dojo scoring, checks and docs

**Files:**
- Modify: `icm/export/hub.py` (`_schema`)
- Modify: `tests/test_mailroom_dojo.py`
- Modify: `scripts/check.sh`
- Modify: `README.md`
- Modify: the spec's phase 5 line and its section 10 file list
- Modify: `docs/handoff/mailroom-dojo-requirements.md` (note that rows of both classes now ship)

**Interfaces:**
- Consumes: everything above.
- Produces: `_schema(rows, config)` types every column from the union of keys across all rows. A dict column becomes a struct of the union of its keys, and a row missing a key exports it as null.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("first", ["mail", "claim"])
def test_mixed_rows_export_whatever_comes_first(tmp_path, first): ...
    # reorder rows so a mail row (or a claim row) is first; export_hub; read back the parquet: every row's metadata keys kept

def test_correspondence_scores_perfectly_under_dojo(profile, tmp_path):
    # write_dataset(distractor_rate=0.8); for each correspondence row:
    # score_extraction(profile, "correspondence", truth, truth, doc_text=..., subclass=row["expected_subclass"]) -> overall 1.0, verified_precision 1.0
    # with all 13 fields in truth: content_topic and sentiment_label are in result.field_scores (dojo scores them when present)
```

Extend `test_hub_export_imports_cleanly_into_dojo` with the parameter `distractor_rate` [0.0, 0.6]:
- assert each imported row's `doc_class` equals the row's `expected`, and its subclass;
- assert no correspondence field is counted as presence-without-value (read the tally's key name in `mailroom_labels/importers/hub.py`);
- assert every imported correspondence row carries `content_topic` and `sentiment_label` as `populated`, with the generated value.

- [ ] **Step 2:** Run the tests. Expected: the export fails with the current first-row schema, and the scoring test fails until rows exist.
- [ ] **Step 3:** Implement `_schema`.
- [ ] **Step 4:** Add a `check.sh` stage, `== unrelated mail in the stream: deterministic, conform`:
  - `twice mail --config configs/phase3.yaml --n-claims 60 --distractor-rate 0.5`;
  - plus a scanned Q3 run at 3 claims with renditions `text,pdf,png`.

  Add a step that diffs the claim rows of the rate-0.5 run against a rate-0 run (filter on `expected == insurance_claim`).
- [ ] **Step 5:** Docs:
  - in the README, an "Unrelated mail and streams" section (rate, kinds table, routing, `streams.jsonl`), plus a Config line;
  - in the spec, mark phase 5 built;
  - in the handoff note, record correspondence rows with `group_role: standalone`.
- [ ] **Step 6:** Verify:
  - the full suite passes;
  - every `scripts/check.sh` stage passes (run the slow scan stages on their own if the run passes 10 minutes);
  - `icm audit` on a 120-claim rate-0.5 set reports 0 findings.
- [ ] **Step 7:** Commit and push, then open draft PR 10 (base `claude/icm-09-file-defects`).
