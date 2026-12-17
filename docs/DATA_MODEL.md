# Saans Check — data model (Dec 17, 2026)

Implemented in `backend/saans/` (models, `db/tables.py`, `db/repo.py`) and `infra/template.yaml`.
Sign and condition codes use the rules engine's lowercase spelling (e.g. `convulsions`); a test keeps them in step.

**Store:** Amazon DynamoDB (on-demand, point-in-time recovery on, encrypted at rest) in **ap-southeast-2 (Sydney)**, the
Region the account's organization allows (see `ARCHITECTURE.md`, AWS access). Every access pattern below is a key or index
lookup; there are no joins and no scans. Long-term history and training data go to an S3 data lake (section 4).

**IDs:** ULIDs (time-sortable, URL-safe), e.g. `01JFQ8…`. Phone numbers in E.164 (`+9198…`). Times in ISO 8601 UTC.
Every table has `createdAt`, `updatedAt`, `schemaVersion`.

```mermaid
erDiagram
    FACILITY ||--o{ HEALTH_WORKER : employs
    FACILITY ||--o{ FACILITY : "refers to (sub-centre → PHC)"
    CAREGIVER ||--o{ CHILD : "cares for"
    CAREGIVER ||--o{ CONSENT : gives
    CHILD ||--o{ VISIT : has
    HEALTH_WORKER ||--o{ VISIT : runs
    FACILITY ||--o{ VISIT : "at / referred to"
    VISIT ||--o{ VISIT_EVENT : logs
    VISIT ||--o| CONSENT : "covered by"
```

---

## 1. People and places

### 1.1 `facilities`

Sub-centres, PHCs, CHCs and district hospitals. Needed for "Referred to", the MO's board and the slip.

| Field | Type | Notes |
|---|---|---|
| `facilityId` (PK) | string | ULID |
| `type` | enum | `SUB_CENTRE` · `PHC` · `CHC` · `DISTRICT_HOSPITAL` |
| `name`, `nameHi` | string | Shown on the slip in both languages |
| `village`, `block`, `district`, `state` | string | `district` is the finest location kept in training data |
| `referralFacilityId` | string | Default place to refer to (sub-centre → its PHC; PHC → CHC/DH) |
| `hasIcu` | bool | REFER_URGENT goes to the nearest facility with ICU care |
| `phone` | string | "Call PHC doctor" button |

### 1.2 `health_workers`

Anyone who signs in: ANM, ASHA, nurse, Medical Officer, doctor.

| Field | Type | Notes |
|---|---|---|
| `workerId` (PK) | string | = Cognito user `sub` |
| `phone` | string | Sign-in identifier (unique) |
| `name`, `nameHi` | string | |
| `title` | enum | `SISTER` · `DR` · `SHRI` · `SMT` · `NONE`, so the app greets "Sister Sunita" |
| `role` | enum | `ANM` · `ASHA` · `NURSE` · `MO` · `DOCTOR` · `OTHER` |
| `facilityId` | string | Where they work |
| `languagePref` | enum | `hi` (default) · `en` |
| `photoKey` | string? | S3 key; MOs only (their photo on the mother screen and slip) |
| `active`, `lastLoginAt` | bool, time | |

**The PIN is not stored here.** Cognito holds the credential. Cognito passwords need at least 6 characters, so a 4-digit
PIN needs Cognito's custom-auth flow (3 small Lambda triggers); the PIN hash lives in Cognito, not DynamoDB.

| Index | Key | Used for |
|---|---|---|
| `byPhone` | `phone` | Sign-in lookup |
| `byFacility` | `facilityId`, `role` | List MOs of a PHC (whom to refer to) |

### 1.3 `caregivers` (the mother)

Called *caregiver* because sometimes the father or grandmother brings the child. The app still says "mother" on screen
when `relation = MOTHER`.

| Field | Type | Notes |
|---|---|---|
| `caregiverId` (PK) | string | ULID |
| `phone` | string | The lookup key on the "Find child" screen; **not unique** (families share phones) |
| `altPhone` | string? | |
| `name`, `nameHi` | string | Saans Didi addresses her by name ("Kavita ji") |
| `relation` | enum | `MOTHER` · `FATHER` · `GRANDMOTHER` · `OTHER` |
| `village`, `block`, `district`, `state` | string | |
| `languagePref`, `dialect` | enum, string? | `hi` default; dialect optional (Bhojpuri, Awadhi …), helps the intake agent |
| `activeConsentId` | string? | Latest consent (section 3.3) |
| `registeredByWorkerId`, `registeredAtFacilityId` | string | |

| Index | Key | Used for |
|---|---|---|
| `byPhone` | `phone` | Find child: phone → caregivers → their children |

### 1.4 `children`

| Field | Type | Notes |
|---|---|---|
| `childId` (PK) | string | ULID |
| `caregiverId` | string | Primary caregiver |
| `name`, `nameHi` | string | |
| `sex` | enum | `M` · `F` · `OTHER` |
| `dateOfBirth`, `dobEstimated` | date, bool | Age in months is computed per visit, never stored on the child |
| `homeFacilityId` | string | Usual sub-centre |
| `conditions` | list | See below. **Only ever raise caution** |
| `historySummary` | map | Denormalised, for the agent's `get_history` in one read. See below |

`conditions[]` items:

| Field | Values |
|---|---|
| `code` | `PREMATURE` · `HEART_DISEASE` · `PREV_PNEUMONIA_ADMISSION` · `SEVERE_MALNUTRITION` |
| `source` | `CAREGIVER_REPORTED` · `HEALTH_RECORD` · `MO_CONFIRMED` · `DERIVED_FROM_VISIT` |
| `addedAt`, `addedByWorkerId`, `sourceVisitId?` | When an MO records "admitted" for pneumonia, `PREV_PNEUMONIA_ADMISSION` is added automatically (`DERIVED_FROM_VISIT`) |

`historySummary` (updated on every visit close, MO review and follow-up):

| Field | Meaning |
|---|---|
| `visitCount`, `lastVisitId`, `lastVisitAt` | |
| `lastClass`, `lastDiagnosis`, `lastOutcome` | Rules class, MO's diagnosis and follow-up result of the latest visit |
| `episodes12m` | Count of visits in the last 12 months by class, e.g. `{"TREAT": 2, "REFER_NOW": 1}` |
| `admissions` | Number of visits the MO marked `ADMITTED` |
| `recent` | Last 5 visits: `[{visitId, date, ageMonths, class, diagnosis, outcome}]` |

| Index | Key | Used for |
|---|---|---|
| `byCaregiver` | `caregiverId`, `dateOfBirth` | List a mother's children, youngest last |

---

## 2. The visit and the two agents

### 2.1 `visits`

One encounter: from "mother taps her child" to the slip, plus everything that happens afterwards (MO review, follow-up).
One item per visit, so the result screen, slip, board and history each need a single read.

| Group | Field | Type / values |
|---|---|---|
| Who/where | `visitId` (PK), `childId`, `caregiverId`, `workerId`, `facilityId` | strings |
| | `startedAt`, `completedAt`, `visitDate` | time, time, `YYYY-MM-DD` |
| | `status` | `INTAKE` → `EXAM` → `REVIEW` → `ASSESSED` → `CLOSED` (or `ABANDONED`) |
| | `ageMonths` | int, computed from DOB at visit start |
| Consent | `consentId`, `trainingUse` | copied from the consent at visit start |
| Complaint | `complaint` | `{transcript, language, sttEngine, audioKey?}` (audio only with audio consent) |
| Intake agent state | `intake` | `{missingFacts[], askedFacts[], turns, done}`: which protocol facts are still unknown; drives the next question |
| Findings | `findings` | map; each field is `{value, source, by, at}` (below) |
| Rules result | `rules` | `{class, firedRules[{order, id, reasonEn, reasonHi, source}], discussWithMo, rulesVersion}` |
| Assessment agent | `assessment` | `{protocolCondition, nurseExplanation, moNote, familyHi[], careHi[], escalations[{code, reasonEn}], modelId, promptVersion, guardrail{action, blocked[]}, fallbackUsed, latencyMs}` |
| Outputs | `outputs` | `{audioKey, familyPageKey, qrExpiresAt}` |
| Referral | `referral` | `{toFacilityId, toWorkerId?, referredAt, status, receivedAt?}`; status `NONE` · `SENT` · `RECEIVED` · `ARRIVED` · `NOT_ARRIVED` |
| MO review | `moReview` | `{moWorkerId, reviewedAt, diagnosis, disposition, note}` (codes in 2.3) |
| Follow-up | `followUp` | `{dueDate, doneAt?, outcome?, byWorkerId?}`; `dueDate` = +2 days for TREAT, +5 for HOME_CARE |

**Findings fields** (the rules engine's input; only confirmed values reach it):

| Field | Type | Typical `source` |
|---|---|---|
| `breathRate` | int /min | `COUNTED` (60-s counter) |
| `spo2`, `pulse` | int | `DEVICE` (mock) or `MANUAL` |
| `tempC`, `weightKg` | number | `DEVICE` or `MANUAL` |
| `coughDays` | int | `CAREGIVER_ANSWER` |
| `chestIndrawing` | bool | `WORKER_OBSERVED` |
| `dangerSigns` | set | `CANNOT_DRINK_OR_FEED` · `VOMITS_EVERYTHING` · `CONVULSIONS` · `LETHARGIC_OR_UNCONSCIOUS` · `STRIDOR_WHEN_CALM` · `SEVERE_MALNUTRITION` |
| `redFlags` | set | `GASPING_OR_IRREGULAR` · `COLD_EXTREMITIES` · `ALTERED_SENSORIUM` · `CYANOSIS` |
| `infantSigns` (< 2 months) | set | `ABNORMAL_TEMPERATURE` · `NOT_FEEDING` · `CONVULSIONS` · `REDUCED_MOVEMENT` · `SEVERE_INDRAWING` |

`source` ∈ `COUNTED` · `DEVICE` · `MANUAL` · `WORKER_OBSERVED` · `CAREGIVER_ANSWER` · `AGENT_SUGGESTED_CONFIRMED`.
A value the intake agent suggested only enters `findings` after the worker taps Confirm.

| Index | Key | Used for |
|---|---|---|
| `byChild` | `childId`, `visitId` | Child's full history, newest first (`visitId` is a ULID, so it sorts by start time) |
| `byReferralTo` | `referralTo` = `{toFacilityId}#{YYYY-MM-DD}`, `visitId` | MO's "Today's cases" board |
| `byWorker` | `workerId`, `visitId` | Worker's own visits today |
| `byFollowUpDue` (sparse) | `followUpFacilityId`, `followUpDue` | "Follow-ups due" list; only open follow-ups are indexed |

`referralTo`, `followUpFacilityId` and `followUpDue` are computed from the nested fields on every save, so the
indexes cannot drift from the data. Every save bumps `version` (optimistic lock: a stale write fails).

### 2.2 `visit_events`

Append-only log per visit. Holds what doesn't fit in one item and what the data pipeline and audits need: the intake
conversation, every chip decision, agent runs and edits. One `Query` on `visitId` returns the whole story.

| Key | Value |
|---|---|
| PK `visitId`, SK `{type}#{eventId}` (`eventId` is a ULID) | |

| `type` | Fields | Why |
|---|---|---|
| `TURN` | `speaker` (`AGENT` · `CAREGIVER` · `WORKER`), `textHi`, `textEn?`, `targetFact?` (which fact the question asks), `sttConfidence?`, `audioKey?` | The intake agent's conversation |
| `SUGGESTION` | `label`, `value`, `quote`, `turnRef`, `status` (`SUGGESTED` · `CONFIRMED` · `DISMISSED`), `decidedBy`, `decidedAt` | **Training label**: the worker's tap is ground truth for extraction |
| `AGENT_RUN` | `agent` (`INTAKE` · `ASSESSMENT`), `tools[{name, ms, ok}]`, `modelId`, `endpoint`, `promptVersion`, `inputTokens`, `outputTokens`, `error?` | Audit, latency, cost, eval |
| `GUARDRAIL` | `field`, `action`, `policies[]` | Proof that no dose text reached the screen |
| `EDIT` | `field`, `from`, `to`, `by` | Worker changed a finding after review (audit) |
| `STATUS` | `from`, `to`, `by` | Status changes, referral received, arrival |

### 2.3 Code lists

| List | Values |
|---|---|
| Class (from rules) | `REFER_URGENT` · `REFER_NOW` · `TREAT` · `HOME_CARE` · `REFER_EVAL` · `OUT_OF_SCOPE` |
| MO diagnosis | `PNEUMONIA` · `SEVERE_PNEUMONIA` · `BRONCHIOLITIS` · `ASTHMA_WHEEZE` · `TB_SUSPECTED` · `URTI_COLD` · `OTHER` |
| MO disposition | `ADMITTED` · `TREATED_SENT_HOME` · `REFERRED_HIGHER` · `LEFT_AGAINST_ADVICE` · `OTHER` |
| Follow-up outcome | `BETTER` · `SAME` · `WORSE` · `ADMITTED` · `DIED` · `LOST_TO_FOLLOW_UP` |
| Escalation (assessment agent, raise-only) | `DISCUSS_WITH_MO` · `RECHECK_BREATH_COUNT` · `RECHECK_SPO2` · `INCONSISTENT_ANSWERS` · `HISTORY_RISK` |

---

## 3. Agent working data

### 3.1 What each agent reads and writes

| Agent | Reads | Writes |
|---|---|---|
| **Intake** (MedGemma, T1) | `children` (name, age, conditions), `caregivers` (name, dialect), `visits.intake` + `findings` so far | `TURN` and `SUGGESTION` events; `visits.intake`, `visits.complaint` |
| **Assessment** (MedGemma, T2 + `run_rules` tool) | confirmed `visits.findings`, `children.historySummary` + `conditions` | `visits.rules`, `visits.assessment`, `visits.outputs`, `visits.referral`; `AGENT_RUN`, `GUARDRAIL` events; updates `children.historySummary` |

Agent conversation memory is the `TURN` events themselves, not a separate store, so a page refresh or a
second device resumes the same intake.

### 3.2 Static reference data (in code, versioned, not in the database)

Rules table (`rules/`), protocol condition names, the vetted care-action list per class and age, intake question bank
(one question per protocol fact, Hindi + English), prompt templates. Each visit stores the versions it used
(`rulesVersion`, `promptVersion`) so any old result can be explained later.

### 3.3 `consents`

Required before anything is kept for training (India's DPDP Act, 2023: verifiable parental consent for a child's data).

| Field | Type | Notes |
|---|---|---|
| PK `caregiverId`, SK `consentId` | string | |
| `childIds` | list | Children it covers |
| `scopes` | map | `careRecord` (needed to run the visit and keep history) · `trainingUse` · `audioRecording` · `followUpContact` |
| `version`, `language`, `method` | string, enum, enum | Text version shown; `hi`/`en`; `VOICE_PICTURE` · `THUMBPRINT` · `SIGNATURE` |
| `givenAt`, `witnessWorkerId`, `withdrawnAt?` | | Withdrawal stops future training copies and triggers deletion of the de-identified copies |

"No" to `trainingUse` still runs the visit normally; the visit just never reaches the training lake.

---

## 4. Data collection pipeline (history + training data)

```mermaid
flowchart LR
    V[(visits)] -->|DynamoDB Streams| L[Lambda: deidentify]
    E[(visit_events)] -->|Streams| L
    L -->|"trainingUse = true"| D[(S3 training/deidentified/<br/>KMS-encrypted JSONL)]
    L -->|"audioRecording = true"| I[(S3 training/identified/<br/>raw audio, locked down)]
    D --> G[Glue Data Catalog] --> A[Athena: queries,<br/>eval sets, retraining exports]
    V -->|"on close / review / follow-up"| C[(children.historySummary)]
```

**Operational history** (for care): `visits` via `byChild`, plus `children.historySummary` for the agent's one-read view.
Identified, kept for care, readable only by the app.

**Training copy** (for the data flywheel): written by a Lambda on every visit update after `ASSESSED`, only when
`trainingUse = true`. One JSON line per visit, rewritten as the MO review and follow-up arrive:

| Field | De-identification |
|---|---|
| `recordKey` | HMAC-SHA256(`visitId`) with a secret key: no link back without the key |
| `childKey` | HMAC-SHA256(`childId`): **links one child's visits over time without saying who it is** |
| `ageMonths`, `sex`, `district`, `month`, `season` | Coarsened: no name, DOB, village or phone |
| `transcript` | Names (from the record) and phone numbers replaced with `[NAME]`, `[PHONE]` |
| `suggestions` | Each chip with `CONFIRMED` / `DISMISSED`: extraction labels |
| `findings`, `rules` | As stored |
| `assessment` | Texts + escalations + model and prompt versions |
| `moDiagnosis`, `disposition`, `followUpOutcome` | **The labels that check the protocol and the model** |
| `priorHistory` | Earlier classes, diagnoses and outcomes for the same `childKey` |

Layout: `s3://saans-data-<account>/training/deidentified/visits/dt=YYYY-MM-DD/<recordKey>.json`.
The secret HMAC key lives in AWS Secrets Manager. Retraining never deploys on its own: a new model must pass the fixed
safety test set (0 missed referrals) first.

**For the hackathon:** build the consent screen, `consents`, the streams → Lambda → S3 de-identified copy, the MO
diagnosis pick-list and the follow-up outcome. Describe (don't build) Lake Formation permissions and the retraining job.

---

## 5. Access patterns → keys (checklist)

| # | Screen / agent step | Query |
|---|---|---|
| 1 | Sign-in | `health_workers.byPhone` |
| 2 | Find child | `caregivers.byPhone` → `children.byCaregiver` for each |
| 3 | Register child | Put `caregivers` (if new) + `children` |
| 4 | Start visit | Put `visits` (status `INTAKE`); get `consents` |
| 5 | Intake turn | Put `visit_events` `TURN`/`SUGGESTION`; update `visits.intake` |
| 6 | Confirm/dismiss chip | Update `SUGGESTION`; update `visits.findings` |
| 7 | Exam step | Update `visits.findings.<field>` |
| 8 | Check (assessment) | Get `children` (historySummary); update `visits` rules/assessment/outputs/referral |
| 9 | Child history panel | `visits.byChild` (limit 5) |
| 10 | MO board | `visits.byReferralTo` for `facilityId#today` |
| 11 | MO "Received" + diagnosis | Update `visits.referral`, `visits.moReview`; update `children.historySummary` (+ condition if admitted) |
| 12 | Follow-ups due | `visits.byFollowUpDue` |
| 13 | Family QR page | S3 presigned URL from `visits.outputs` (no DB read on the phone) |

## 6. Decisions to confirm

1. **DynamoDB** (serverless, pay per request, matches the access patterns) rather than a relational database. The
   alternative is Aurora Serverless Postgres: easier ad-hoc queries, but more setup and an idle cost.
2. "Caregiver" instead of "mother" as the entity (the screens still say mother).
3. Seven tables (`facilities`, `health_workers`, `caregivers`, `children`, `visits`, `visit_events`, `consents`) rather
   than one single-table design: easier to read and explain in the demo; costs are the same.
4. MO review and follow-up live **inside** the visit item, not as separate tables.
5. `historySummary` is denormalised onto the child so the assessment agent reads history in one call.
