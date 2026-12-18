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
| GET | `/caregivers/{caregiverId}` | | caregiver (`name`, `nameHi`, `phone`, `relation`, `place`); any signed-in worker; 404 if missing |
| POST | `/caregivers` | caregiver fields | caregiver |
| POST | `/children` | child fields | child |
| GET | `/children/{childId}` | | child (with historySummary) |
| GET | `/children/{childId}/visits` | `?limit=5` | visits, newest first |
| POST | `/consents` | consent fields | consent |
| POST | `/visits` | `{childId, consentId?}` | visit (status INTAKE) |
| GET | `/visits/{visitId}` | | visit |
| GET | `/visits/{visitId}/events` | `?type=` | events |
| POST | `/visits/{visitId}/intake` | `{text?}` (omit to start) | `{visit, questionHi, questionAudioUrl, targetFact, suggestions[], done}`; `questionAudioUrl` is a 1-hour link to Saans Didi's Polly audio, or null |
| POST | `/visits/{visitId}/intake/audio` | `{audioBase64}`: 16 kHz mono 16-bit WAV, 0.3–30 s | the intake response plus `transcript`, `heard: true`, `sttProvider`; or `{transcript: "", heard: false}` (nothing heard) or `{transcript: null, heard: false, error: "speech_unavailable"}` (ask again; the visit is unchanged) |
| POST | `/visits/{visitId}/suggestions/{eventId}` | `{decision: CONFIRMED\|DISMISSED}` | visit (confirmed value copied into findings, source `AGENT_SUGGESTED_CONFIRMED`) |
| PATCH | `/visits/{visitId}/findings` | `{field, value, source}` e.g. `breathRate`, `dangerSigns.convulsions` | visit |
| POST | `/visits/{visitId}/assess` | | visit with rules, assessment, outputs, referral, followUp. **400** with `error.missing` (protocol labels such as `danger_signs.convulsions`) until every measurement and sign is answered. The slip is written by the talking agent's chat model (`assessment.writerModelId`); `assessment.clinicalOpinion` is MedGemma's advisory opinion or absent (see below) |
| POST | `/visits/{visitId}/status` | `{status}` | visit |
| GET | `/board` | `?facilityId=&date=` | referred visits for the MO |
| POST | `/visits/{visitId}/received` | | visit |
| POST | `/visits/{visitId}/mo-review` | `{diagnosis, disposition, note?}` | visit |
| GET | `/follow-ups` | `?facilityId=&date=` | visits with open follow-ups due by date |
| POST | `/visits/{visitId}/follow-up` | `{outcome}` | visit |

**Visit responses** (`GET /visits/{id}`, assess, `/board`, `/follow-ups`, received, mo-review) add two read-only extras that are never stored:

- `display`: `{childName, childNameHi, workerName, workerNameHi, workerTitle, fromFacilityName, toFacilityName}` (keys omitted when unknown), so screens show names instead of ids.
- `outputs.familyPageUrl` and `outputs.audioUrl`: presigned HTTPS S3 links for the family page and Polly audio, present only when `OUTPUT_BUCKET` is set and the keys exist. Valid for 7 days (the SigV4 maximum) or until `outputs.qrExpiresAt`, whichever is sooner. When the API runs on temporary role credentials (Lambda), S3 stops honouring a link when those credentials expire, so in practice it can be shorter; fetching the visit again returns a fresh link. Locally (no bucket) they are absent.

**Assessment extras** (inside `assessment`, camelCase; absent when null, so old stored visits still load):

- `writerModelId`: the model that wrote the slip (`modelId` carries the same value). `promptVersion` is `inference-v4`.
- `clinicalOpinion`: `{probableCondition, reasoning, precautions[], consistentWithRules, modelId, latencyMs}`, only when `MEDGEMMA_ENDPOINT` is set and the call succeeded. It is advisory: the class always comes from the rules. `consistentWithRules: false` means the opinion plays down a referral class; the UI shows it as "MedGemma's view (advisory, the protocol decides)" and the MO note says the protocol class stands.

Optimistic-lock conflicts return **409**; missing items **404**; validation **400**; wrong role **403**
(MO-only: `/board`, `/received`, `/mo-review`).

## Environment variables

| Name | Used by | Meaning |
|---|---|---|
| `SAANS_STAGE` | all | table prefix `saans-{stage}-` (default `dev`) |
| `MEDGEMMA_ENDPOINT` | agents | SageMaker endpoint name; set → MedGemma gives the advisory clinical opinion at assess. Unset → no opinion (and the fake model writes the slip when no chat model is configured, dev only) |
| `CHAT_PROVIDER`, `CHAT_MODEL` | assess, talk | the chat model that writes the slip; unset or `fake` → the MedGemma/fake model writes it instead |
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
