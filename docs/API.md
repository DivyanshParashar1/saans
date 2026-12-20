# Saans Check — backend contract (Dec 17, 2026)

Region **ap-southeast-2**. One HTTP API (API Gateway v2) → one Python Lambda (`saans.api.app.handler`),
Cognito JWT authorizer on every route. Shared code: `backend/rules` and `backend/datagen` are symlinks to
the rules engine and the training prompts, so serving uses the same prompts as training.

## Routes (JSON, camelCase, errors as `{"error": {"code", "message"}}`)

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/me` | | the signed-in health worker + facility |
| GET | `/facilities/{facilityId}` | | facility |
| GET | `/children` | `?phone=` | `[{caregiver, children[]}]` (Find child) |
| GET | `/caregivers/{caregiverId}` | | caregiver (`name`, `nameHi`, `phone`, `relation`, `place`); local facility or its referral MO; 404 if missing |
| POST | `/caregivers` | caregiver fields | caregiver |
| POST | `/children` | child fields | child |
| GET | `/children/{childId}` | | child (with historySummary) |
| GET | `/children/{childId}/visits` | `?limit=5` | visits, newest first |
| POST | `/consents` | consent fields | consent |
| POST | `/visits` | `{childId, consentId?, requestId?}` | visit (status INTAKE) |
| GET | `/visits/{visitId}` | | local visit or receiving doctor's referral detail |
| GET | `/visits/{visitId}/events` | `?type=` | events |
| POST | `/visits/{visitId}/talk` | `{text?, audioBase64?, language?, interrupted?, heardEventId?, replyAudio?}` (none of the first two starts the conversation) | the talking-agent turn, see below |
| POST | `/visits/{visitId}/talk/voice` | Same turn contract, cloud mode | Gnani Prisma for audio input, Amazon Polly for reply audio |
| POST | `/voice/polly` | `{text, language}`, 1–2900 characters, `hi` or `en` | Authenticated read-aloud or replay, `{audioBase64}` MP3, no visit write |
| POST | `/visits/{visitId}/suggestions/{eventId}` | `{decision: CONFIRMED\|DISMISSED}` | visit (confirmed value copied into findings, source `AGENT_SUGGESTED_CONFIRMED`) |
| PATCH | `/visits/{visitId}/findings` | `{field, value, source}` e.g. `breathRate`, `dangerSigns.convulsions` | visit |
| POST | `/visits/{visitId}/assess` | | visit with rules, assessment, outputs, referral, followUp. **400** with `error.missing` (protocol labels such as `danger_signs.convulsions`) until every measurement and sign is answered. The rules class is always saved. The slip (nurse explanation, MO note, family and care lines) is written only by the chat model (`assessment.writerModelId`) and checked; there is **no template text**. `assessment.slipStatus` is `ok`, `failed` (all slip text empty, `slipError` says why) or `not_applicable` (child outside the protocol). `clinicalStatus` is `ok` (`clinicalOpinion` present), `not_connected` (no `MEDGEMMA_ENDPOINT`) or `failed` (`clinicalError`). `outputsError` says why the family audio and QR page are missing |
| POST | `/visits/{visitId}/slip` | `{expectedVersion?}` | visit. Writes a failed slip, or failed family audio and page, again for an `ASSESSED` visit. The class never changes (**409** if the saved findings no longer give the same class) |
| POST | `/visits/{visitId}/status` | `{status}` | visit |
| GET | `/board` | `?facilityId=&date=` | referral summaries for the signed-in MO's facility |
| POST | `/visits/{visitId}/received` | | visit |
| POST | `/visits/{visitId}/mo-review` | `{diagnosis, disposition, note?}` | visit |
| GET | `/follow-ups` | `?facilityId=&date=` | facility-scoped summaries of open follow-ups due by date, defaulting to today in India |
| POST | `/visits/{visitId}/follow-up` | `{outcome, expectedVersion?}` | `{visitId, version, followUp: {dueDate, doneAt, outcome}}` |

**Android synchronization**

Visit mutations accept an optional positive integer `expectedVersion`. Android sends the last acknowledged visit version. On HTTP 409 reload the visit and reconcile changed answers before retrying. The API checks scope against the originating facility for intake and the destination facility for referral actions. Board and follow-up listings are facility scoped. Only a completed assessment can be closed. Closed assessments retain their referral and follow-up actions.

Starting a visit requires the latest active care-record consent covering that child. The API returns HTTP 400 with `error.consentRequired=true` if it is absent, withdrawn or superseded. The Android client collects a new consent in that case. Audio storage remains off for Android registration.

**Referral routing and access**

- If the originating facility or its configured destination is missing, or the destination points to the origin, assessment still returns the rule result and family instructions. The saved visit has `referralRouting: "UNRESOLVED"` with no `referral` or board entry. Both clients should warn the worker to confirm the receiving facility and arrange referral directly. Reloading or closing the visit preserves this warning.
- `GET /board` returns a list of summaries. Each includes `visitId`, `version`, `ageMonths`, `display` (available `childName`, `childNameHi`, `fromFacilityName`), `rules.riskClass` when known, `referral` (`status`, `referredAt`, optional `receivedAt`) and, once reviewed, `moReview.reviewedAt`. The list omits free text, findings, family links and review details.
- Open a summary with `GET /visits/{visitId}`. Only a doctor at the receiving facility can read a cross-facility referral, and only once assessed or closed. This permission excludes intake events and edits. The receiving detail, receipt and review responses include the handover note, findings and current review but omit `complaint`, `outputs`, `consentId` and `trainingUse`.

**Follow-up summaries** include `visitId`, `version`, `ageMonths`, `visitDate`, `display` (available `childName`, `childNameHi` and `fromFacilityName`), `rules.riskClass` when known, and `followUp.dueDate`. Both listing and saving outcomes omit transcripts, findings, notes and family links.

**Local visit responses** (`GET /visits/{id}` and assess) add two read-only extras that are never stored:

- `display`: `{childName, childNameHi, workerName, workerNameHi, workerTitle, fromFacilityName, toFacilityName}` (keys omitted when unknown), so screens show names instead of ids.
- `outputs.familyPageUrl` and `outputs.audioUrl`: presigned HTTPS S3 links for the family page and Polly audio, present only when `OUTPUT_BUCKET` is set and the keys exist. Valid for 7 days (the SigV4 maximum) or until `outputs.qrExpiresAt`, whichever is sooner. When the API runs on temporary role credentials (Lambda), S3 stops honouring a link when those credentials expire, so in practice it can be shorter; fetching the visit again returns a fresh link. Locally (no bucket) they are absent.

**Assessment extras** (inside `assessment`, camelCase; absent when null, so old stored visits still load):

- `writerModelId` identifies the slip writer. The same value appears in `modelId`. The bilingual writer prompt version is `inference-v3-bilingual-care-v2`.
- New slips have matching `familyHi` and `familyEn` sentences. Each approved `careHi` action has a paired `careEn` action. On the signed family page, append `#en` after the query string for English. Historical Hindi-only slips require regeneration before English playback.
- The API returns `slipStatus` as `ok`, `failed` or `not_applicable`. Failed and historical fallback slips have empty text and no family links. For open assessments, POST to `/visits/{visit_id}/slip` with the visit's `expectedVersion` to retry.
- `clinicalOpinion` contains advisory information when available. The rules always determine the class. If `consistentWithRules` is false, clients show a disagreement warning and the handover states that the protocol result stands.

Optimistic-lock conflicts return **409**; missing items **404**; validation **400**; wrong role **403**
(MO-only: `/board`, `/received`, `/mo-review`).

Registration accepts a separate UUIDv4 `requestId` on each of `POST /caregivers`, `POST /children`
and `POST /consents`. Reuse it only for the same operation and payload. An identical retry returns
the registered record. Changed payloads and superseded consent return 409. Registration and its
retry marker are committed together.

Invalid numeric findings return 400 with `error.field` and `error.missing` before any write.
Review also flags old records with invalid oxygen saturation or weight. Visit edits, suggestion
decisions and their audit events are written in one DynamoDB transaction. Family pages and audio
use private, unique keys for each assessment attempt. Only the winning attempt's keys are published
in the saved visit.

For a new visit, generate one UUIDv4 `requestId` and reuse it if the response is lost. The server
rechecks active consent and returns the current visit with status 201 on replay. Keys are scoped to
the worker. Reusing a key for a different child or consent returns 409 after authorization checks.
Unkeyed starts create separate visits. Repeating a saved finding with the same worker, value and
source preserves its timestamp and version. Refresh a stale visit before sending changed answers.

## Environment variables

| Name | Used by | Meaning |
|---|---|---|
| `SAANS_STAGE` | all | table prefix `saans-{stage}-` (default `dev`) |
| `MEDGEMMA_ENDPOINT` | agents | SageMaker endpoint name; set → MedGemma gives the advisory clinical opinion at assess. Unset → no advisory opinion |
| `CHAT_PROVIDER`, `CHAT_MODEL` | assess, talk | Production defaults to Bedrock and Qwen3 235B. Lambda rejects the fake and local CLI providers. Failed calls produce no substitute text. |
| `GUARDRAIL_ID`, `GUARDRAIL_VERSION` | assessment | Bedrock Guardrail; unset → skipped |
| `OUTPUT_BUCKET` | assessment | S3 bucket for Polly audio and the family page |
| `POLLY_VOICE` | assessment | default `Kajal` (neural, hi-IN) |
| `DATA_BUCKET` | pipeline | S3 data lake (`training/deidentified/…`) |
| `HMAC_SECRET_ARN` | pipeline | Secrets Manager secret for de-identification keys |

## Module ownership (parallel work)

| Owner | Files |
|---|---|
| API | `backend/saans/api/**`, `backend/tests/api/**` |
| Agents | `backend/saans/agents/**` (except `__init__.py` contract), `backend/saans/llm/**`, `backend/saans/outputs/**`, `backend/tests/agents/**` |
| Infra | `infra/api.yaml`, `infra/medgemma/**`, `backend/saans/auth/**`, `backend/tests/auth/**`, `infra/README.md` |
| Pipeline | `backend/saans/pipeline/**`, `backend/tests/pipeline/**` |


## Talking agent: `POST /visits/{visitId}/talk`

One conversation turn with Saans Didi (design: `docs/VOICE_MODE.md`). The visit must be in `INTAKE`.

Request (all fields optional):

```json
{
  "text": "typed words (used instead of audio)",
  "audioBase64": "16 kHz mono 16-bit WAV, 0.3-30 s",
  "language": "en | hi",
  "replyAudio": false,
  "interrupted": {"eventId": "<Didi's last TURN event id>", "playedChars": 42}
}
```

* Choose Gnani recognition and Amazon Polly playback independently. Use `/talk/voice` with `audioBase64` for Gnani or with text for device recognition and Polly playback. Set `replyAudio` to request Polly or leave it false for device playback. For device recognition and playback together use `/talk` with text and `replyAudio: false`. A missing Gnani key on a spoken cloud turn returns `speech_unavailable` without changing the visit.
* No `text` and no `audioBase64`: Didi's opening (a greeting and an open question). If the conversation has
  already started it says nothing new and returns the current state.
* `language` switches the visit's language (`visit.intake.language`) from this turn on; it picks the
  speech-to-text model, the reply language and the Polly voice language (`en-IN` / `hi-IN`).
* Send `heardEventId` once with the next spoken answer after the corresponding `reply.eventId` finishes
  playback in the foreground. Omit it on failed playback, interruption, typed input or resume.
  Only a clear yes or no to the immediately preceding server-rendered read-back in the same language
  can settle its single pending suggestion. A denial leaves the fact unanswered. An unmatched ID
  leaves the suggestion pending. Older clients can still use the nurse decision route.
* `interrupted` overrides any playback acknowledgement. Only the first `playedChars` characters of that Didi turn were heard. It is stored in
  `visit.intake.interrupted` and the turn is cut there (with "...") when the chat history is rebuilt.
  A 400 if it is malformed; an unknown `eventId` is ignored.

Response (200):

```json
{
  "visit": {"...": "as GET /visits/{id}"},
  "language": "en",
  "transcript": "what was heard, or null for typed text",
  "heard": true,
  "reply": {"eventId": "01...", "text": "So the cough started four days ago, is that right?"},
  "replyAudioBase64": "<mp3 or null>",
  "understood": [{"fact": "cough_days", "value": 4, "quote": "four days", "status": "PENDING", "eventId": "01..."}],
  "missing": ["danger_signs.convulsions"],
  "done": false,
  "timings": {"sttMs": 520, "chatMs": 900, "ttsMs": 850, "totalMs": 2400},
  "error": null
}
```

* `understood`: the latest suggestion per fact; `status` is `PENDING` (noted, waiting for her yes), `CONFIRMED`
  (caregiver confirmation or explicit nurse approval) or `DENIED`.
* `missing`: askable protocol facts still unknown (measurements are never listed).
* `done: true`: Didi has said goodbye and the visit moved to `EXAM` (all facts known, or about 12 mother turns).
* `replyAudioBase64` is null when the voice is off or failed; `replyAudioError` then says why (null when the
  client asked for no server audio). `POLLY_ENGINE` defaults to `neural`. The voice is Kajal.
* Every reply, including the opening, read-backs and the goodbye, is written by the chat model. There is no
  question bank fallback. A failed turn saves nothing and is an HTTP error the app shows, with the same words
  sent again to retry: **503 `CHAT_UNAVAILABLE`** (no model configured, or it failed twice),
  **502 `CHAT_REPLY_REJECTED`** (the reply failed the gate twice) or **502 `READBACK_REJECTED`**.
* Read-backs: the model phrases each one; the server accepts it only if it names exactly that fact, with the
  right yes/no or the exact number of days in digits, mentions no other fact and ends in one yes/no question
  (`saans/agents/readback.py`). A clear yes or no settles the fact only when it answers the read-back the
  caregiver heard in full, in her language.
* The chat model is swappable: `CHAT_PROVIDER` (`bedrock` or `openrouter`) and `CHAT_MODEL`. A deployed
  Lambda refuses the scripted `fake` provider, and has no fake MedGemma or speech-to-text either.
* Speech failure on audio input returns `{"transcript": null, "heard": false, "error": "speech_unavailable"}`
  and changes nothing; silence returns `{"transcript": "", "heard": false}`.
* Turns are stored as TURN events: `textEn` for English turns, `textHi` for Hindi turns (the other is empty).
  Each turn also writes an `AGENT_RUN` event (model id, tokens, latency, tool calls; `error` carries
  the reply-gate decisions such as `gate: retry: ...` / `gate: readback retry 1: ...`).

## District analytics

`GET /analytics/district?days=7` is available to signed-in MO and DOCTOR workers. It also accepts 30 days. The server derives both state and district from the worker's facility. Other filters, including district or facility overrides, return 400. Missing data sources return 503 rather than a partial total.

- The window includes today in India. Today is incomplete. `trend` includes zero days and counts indicated referrals by original visit date, including referrals without a resolved destination.
- `previousVisits` and `previousReferrals` cover the immediately preceding window of equal length. Compare `referrals / visits` with `previousReferrals / previousVisits` to see the share of assessed visits where referral was indicated. A period with no visits has no percentage. Older responses without `previousReferrals` cannot provide the prior share.
- `visits` counts ASSESSED and CLOSED encounters at district facilities. `children` counts distinct child records. `reportingFacilities` counts facilities with at least one such visit. `classes` groups encounters by the server's protocol result.
- `referrals` counts indicated referrals. This includes `unresolved`, where the protocol requires referral and the app has no routed referral record. Only routed referrals contribute to `arrived`, `pending` (arrival unconfirmed) and `reviewed`. Thus `referrals = unresolved + arrived + pending`. Older reports without `unresolved` count only recorded referrals, and the unresolved count is unknown.
- `followUpsDue` includes due dates through today, `followUpsDone` counts completions among those due, and `overdue` counts open items due before today. These counts exclude visits outside the window.
- `villages` groups by the caregiver's current recorded village and block in the same district. It shows up to ten groups ranked by distinct children, with a minimum of five distinct children per displayed group. `unmappedVisits` combines all remaining encounters. The report contains no patient IDs, contact details, notes, or raw visits. Counts reflect service use and cannot establish infection rates or transmission.
- The facility/date index is eventually consistent. Refresh after recent writes. At larger volumes, use precomputed summaries instead of performing the per-facility queries on each request.
