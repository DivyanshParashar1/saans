# Saans Check — features, architecture decisions and app workflow

Status as of **Thu Dec 17, 2026** (day 1 of the WeMakeDevs × AWS Winter Hacks build window, which closes Sun Dec 20 at midnight IST; we aim to submit by 9:00 PM that day).
This document merges the Dec 14 master brief, the 13-screen UI prototype and the decisions made on Dec 17.
Where they disagree, the newer decision wins. Each item is marked **Built**, **Running**, **Planned** or **Open**.

---

## 1. What Saans Check is

A village nurse (ANM) has a coughing child under 5, a pulse oximeter, a phone or laptop, and no doctor on site.
Saans Check helps her decide **in about a minute** whether the child needs **urgent referral, treatment or home care**,
and then explains that decision to a mother who speaks Hindi and may not read.

**Core principle: rules decide, AI explains.**
A fixed protocol engine (ICMR + SAANS rules) makes every clinical call. MedGemma only writes the words: the nurse's
explanation, the Medical Officer's note and the Hindi instructions for the family. No model ever picks the class.

**Two agents, both MedGemma** (decided Dec 17):

| | Agent 1: Intake | Agent 2: Assessment |
|---|---|---|
| Job | Gathers information only. Frames questions, asks the mother (via Saans Didi, in Hindi) and turns her answers into structured findings. Decides nothing | Gets the full report (every measurement + confirmed answers + history), applies the protocol, explains severity, writes the slip and the care advice |
| Decides? | No. Its findings are suggestions the health worker confirms | The **class comes from the rules engine** (its `run_rules` tool). Agent 2 can only **escalate** on top (e.g. "discuss with Medical Officer", "recheck breath count"), never lower a referral |
| "Diagnosis" | — | The protocol's own condition name for the class (e.g. "Severe pneumonia or very severe disease"), supplied by code |
| Remedies | — | Non-drug care only, chosen from a vetted IMNCI/SAANS list: warmth, feeding, clearing the nose, holding upright, keeping away from smoke, what to do on the way, when to come back. **Never a medicine**: any treatment is "first dose as per IMNCI chart", given by the health worker |
| Fine-tuned task | T1 (complaint → 10 labels) | T2 (facts → nurse explanation, MO note, family lines, care steps) |

**Users**

| Who | What they do |
|---|---|
| Health worker (ANM, doctor, other staff) | Holds the device, runs the exam, confirms every finding |
| Mother | Speaks the complaint in Hindi, answers voice questions by tap, hears instructions back |
| Medical Officer at the PHC | Receives the referral, sees today's cases board, marks "Received" |

**Scope:** children aged 0–59 months with cough or difficult breathing. Anyone older gets a clear refusal ("use your usual protocol"), never a guess.

---

## 2. Feature list

### Core (must ship by hour 48)

| # | Feature | What it does | Main AWS pieces | Status |
|---|---|---|---|---|
| F1 | Guided exam flow + 60 s breath counter | One question per screen (count, number, picture yes/no, ask mother). Tap once per breath; timer auto-stops at 60 s. Device readings: "Read from device (mock)" or big number pad | Amplify Hosting, Cognito | Planned (UI prototype done) |
| F2 | Intake agent: mother speaks, agent asks | Hindi transcript of each spoken answer (shown to the nurse); Saans Didi speaks each question (Polly); the intake agent asks follow-up questions for any protocol fact still missing; possible signs appear as yellow chips the nurse confirms or dismisses. **Chips never decide.** | IndicConformer on SageMaker (speech to text), Polly (questions), Cognito identity pool, API Gateway, Lambda, SageMaker (fine-tuned MedGemma, task T1) | Planned |
| F3 | Rules engine decides | 8 ordered rules → one class + every rule that fired, in plain words. No model, no network, deterministic | Runs inside the agent Lambda | **Built** (`datagen/rules/`, boundary-tested) |
| F4 | Patient memory | Find children by mother's phone; known conditions (premature, heart disease, past pneumonia admission, severe malnutrition) can only add caution, never lower a referral | DynamoDB (`patients`, `visits`), Lambda | Planned (caution logic **Built**) |
| F5 | Assessment agent: explanation, referral slip, family instructions, care advice | Protocol condition + class (from rules), nurse explanation (2 lines EN), Medical Officer note (EN), 4–6 simple Hindi lines, 2–4 Hindi care steps (non-drug, from a vetted list). Never doses: "first dose as per IMNCI chart" | SageMaker (fine-tuned MedGemma, task T2), Bedrock Guardrails, Strands Agents | Planned (prompts + care list **Built**) |
| F6 | Speaks to the family | Polly reads the Hindi aloud while Saans Didi animates; printable A4 slip with QR to audio + text (7-day link) | Polly (Kajal, hi-IN neural), S3 presigned URLs | Planned |

### Stretch (only after all six core features work)

| # | Feature | Status |
|---|---|---|
| S1 | Medical Officer's "Today's cases" board; "Received — ready" shows ✓ on the mother screen | Planned (prototype done) |
| S2 | Oximeter device stub, clearly labelled "mock" | Planned |
| ~~S3~~ | ~~Fine-tuned GLiNER sign extractor~~ | **Replaced** by the MedGemma fine-tune (section 4.2) |

### Product guardrails (always on)

- Banner on every screen and slip, Hindi + English: *"Decision support only. Final decision by the health worker or doctor."*
- Out-of-scope ages refused clearly.
- All demo data synthetic; no real patient data in repo, logs or video.
- Any model or guardrail failure, or a 15 s timeout, still returns the rules result plus a template slip.
- Saans Didi is labelled "AI helper · computer voice", never presented as a doctor or a real person.

---

## 3. App workflow (one visit, end to end)

### 3.1 Screen flow

```mermaid
flowchart TD
    A[1 Sign-in<br/>phone + 4-digit PIN] --> B[2 Find child<br/>mother's phone number]
    B -->|child found| D
    B -->|first visit| C[3 Register child<br/>names, DOB, known risks]
    C --> D[Consent<br/>Hindi voice + pictures<br/>'no' path stores nothing]
    D --> E[4 Mother speaks<br/>live transcript + yellow chips]
    E --> F[5–8 Guided exam steps<br/>count · number · picture · ask mother]
    F --> G[9 Review<br/>tap any tile to redo]
    G -->|Check| H[10 Result<br/>class banner + rules fired<br/>+ AI explanation]
    H --> I[11 Mother mode<br/>Saans Didi speaks Hindi<br/>pictograms, doctor's name]
    H --> J[12 Referral slip<br/>A4, bilingual, QR]
    H --> K[13 PHC board<br/>MO marks Received]
    K -.->|✓ Doctor has seen the report| I
```

| Step | Screen | Who acts | What happens |
|---|---|---|---|
| 1 | Sign-in | Health worker | Phone + PIN on a big number pad; greeted by name and role ("Sister Sunita · ANM") |
| 2 | Find child | Health worker, then mother | Mother's phone loads all her children; the mother taps hers |
| 3 | Register child | Health worker | First visit only: names, date of birth, tap-to-select risks |
| — | Consent | Mother | Required before anything is stored for training (DPDP Act 2023); "no" = visit runs, nothing kept |
| 4 | Mother speaks | Mother | Taps mic, speaks Hindi; transcript saved as the complaint; chips suggested |
| 5–8 | Exam steps | Health worker (+ mother by voice) | Breath count, SpO2/pulse/temperature/weight, chest indrawing picture, danger-sign questions asked by Saans Didi |
| 9 | Review | Health worker | All findings as tiles; redo any; press **Check** |
| 10 | Result | Health worker | Class in colour + icon + word, every fired rule, history caution, MedGemma explanation labelled "explains only" |
| 11 | Mother mode | Mother | Large Saans Didi speaks the Hindi instructions; pictograms; real MO name/photo |
| 12 | Slip | Health worker | Print or share; QR opens audio + text on the family's phone, no login |
| 13 | PHC board | Medical Officer | Sees referrals arriving; taps "Received — ready" |

### 3.2 Backend flow behind "Check"

```mermaid
sequenceDiagram
    participant W as Web app (Amplify)
    participant T as IndicConformer STT (SageMaker)
    participant G as API Gateway (JWT)
    participant A as Agent Lambda (Strands)
    participant M as SageMaker MedGemma (fine-tuned)
    participant R as Bedrock Guardrails
    participant P as Polly + S3
    participant D as DynamoDB

    Note over W,M: Agent 1 — Intake (gathers, never decides)
    W->>T: mic audio (Cognito identity-pool creds)
    T-->>W: live transcript
    W->>G: POST /intake {transcript, findings so far}
    G->>M: T1 extraction + "which protocol facts are still missing?"
    M-->>W: 10 labels → yellow chips + next question for Saans Didi
    Note over W: loop until every protocol fact is known or measured, then the nurse reviews
    Note over W,M: Agent 2 — Assessment (rules decide, agent explains and may only escalate)
    W->>G: POST /visits {patientId, confirmed findings, transcript}
    G->>A: run assessment agent
    A->>D: get_history (last 5 visits, conditions)
    A->>A: run_rules → class + fired rules (no model)
    A->>A: apply_history_caution (can only raise)
    A->>M: write_slip (T2: class fixed, protocol condition, care_options)
    A->>A: class-match check → regenerate once → template
    A->>R: ApplyGuardrail on every text → template if blocked
    A->>P: speak: Hindi MP3 + family page → presigned URLs
    A->>D: save_visit
    A-->>W: class, rules, nurse text, MO note, Hindi lines, audio URL, QR URL, fallbackUsed
```

The assessment agent's tool order is fixed: `get_history → run_rules → write_slip → check_guardrail → speak → save_visit`.
The intake agent's question order is driven by code (which protocol facts are still missing); MedGemma only phrases each question in simple Hindi and parses the answer.
The rules engine is the only step that decides, and it calls no model and no network.

---

## 4. Architecture decisions

### 4.1 Decision log

| # | Decision | Why | Date |
|---|---|---|---|
| D1 | **Rules decide, AI explains.** Deterministic engine sets the class; MedGemma only writes text | A confident model is dangerous at a referral decision; MedGemma's model card says outputs must not directly inform clinical decisions | Dec 14 |
| D2 | Four safety layers in fixed order: nurse confirms → rules decide → model explains → guardrail checks | Each layer catches a different failure | Dec 14 |
| D3 | History can only **raise** caution (TREAT + condition → "discuss with Medical Officer"), never lower a Refer; labelled on screen as a product rule | Safe asymmetry | Dec 14 |
| D4 | Cut-offs use "or more" where ICMR and SAANS differ; chest indrawing → Refer now (stricter source) | Refers more children, not fewer | Dec 14 |
| D5 | Web app at laptop size (1440 × 900), Hindi default with EN toggle, voice always Hindi, touch targets ≥ 56 px, colour always paired with icon + word | Low-literacy users; tablet/Android later reuse the same screens | Dec 14 |
| D6 | Guided one-question-per-screen exam instead of one big form | The device leads; the worker acts; the mother answers by voice | Dec 14 |
| D7 | **Data generation comes first**, before app code | The fine-tune needs data and training time; it is the long pole | Dec 17 |
| D8 | **Fine-tune MedGemma 2 E4B with QLoRA** (reverses the brief's "don't fine-tune") as a parallel track. Base MedGemma stays on the shipping path; the fine-tune swaps in **only if it beats base** on held-out data | Gives the writeup a measured model result without risking the demo | Dec 17 |
| D9 | The fine-tune covers **two text tasks only**: T1 complaint → 10 labels; T2 findings + rules result + history → slip JSON. The class in T2 must equal the rules class; never doses | Keeps the model in the "explain" role (D1) | Dec 17 |
| D10 | The fine-tuned MedGemma **replaces the planned GLiNER extractor** (S3): one model, one endpoint, two tasks | Less to deploy and serve | Dec 17 (recommended; confirm) |
| D11 | **Labels come from code, never from a model**: the case sampler draws structured findings, the rules engine labels them, LLMs only write text | No label noise from generators; no leakage of the answer into the text | Dec 17 |
| D12 | **Split by generator family**: training text from one family, synthetic test text from a family the fine-tune never saw; no `case_id` crosses splits. The team's **60 hand-written cases are the real test**, written before anyone reads generated data | An honest benchmark | Dec 17 |
| D13 | **Synthetic data via AWS Bedrock only** (on-demand Converse API, small thread pool, not batch). No direct Anthropic API, no OpenRouter | "Built on AWS"; one bill; one set of credentials | Dec 17 |
| D14 | **Nova Pro writes all training data; Kimi K3.1 writes the test set; gpt-oss-120b judges Nova's rows** (Nova or gpt-oss judge Kimi's). Judge is always a different family from the generator | Free-tier account: Claude 5.x, GPT-5.x/6.x and Grok are "not available"; Claude 4.x needs the Anthropic use-case form; Haiku via Claude Code was dropped to save the subscription's usage; Gemma wrote poor complaints | Dec 17 |
| D15 | Filters drop rows on: bad JSON/schema, wrong script, judge disagreeing on any danger sign (strict: null ≠ false), < 80 % label agreement, slip judge score < 4, any drug name or dose pattern, missing/foreign class phrase, non-Devanagari family lines, near-duplicates | Bad rows teach wrong labels; rejecting is cheaper than fixing | Dec 17 |
| D16 | Training prompts = inference prompts (`datagen/prompts/inference.py` is imported by both the SFT export and the app) | Training and serving can't drift | Dec 17 |
| D17 | Bedrock region **ap-south-1 (Mumbai)**, India (`in.`) cross-Region profiles where they exist; CLI auth via `aws login` (console sign-in, temporary credentials, no access keys on disk) | Data residency; no long-lived secrets | Dec 17 |
| D18 | Repo created Dec 17; `ui/`, `HANDOFF.md` and the brief are git-ignored local references | Repo history must start inside the window | Dec 17 |
| D22 | **The app runs in ap-southeast-2 (Sydney).** The account's AWS Organization blocks DynamoDB, Lambda, SageMaker, Cognito, etc. in ap-south-1 with a service control policy; Sydney allows them. Bedrock data generation stays in ap-south-1 (allowed there) | Only Region where the app's services are permitted | Dec 17 |
| D23 | **Amazon Transcribe is blocked by the org policy in every Region tested.** Hindi speech-to-text needs a replacement | SCP, not fixable from inside the account | Dec 17 |
| D24 | **Speech to text: AI4Bharat IndicConformer (600M, MIT) on a SageMaker CPU endpoint; Gnani's hosted API as the fallback if it underperforms.** The app records 16 kHz mono WAV; `POST /visits/{id}/intake/audio` transcribes it and runs the same intake turn as typed text. A transcript only ever produces chips the nurse confirms; a speech failure asks the mother to repeat and never changes the visit. Recordings are kept only with audio consent | Open weights trained on Indian speech, stays on AWS, cheap CPU instance. Gnani Prisma has no downloadable weights (audio would leave AWS) | Dec 17 |
| D25 | **Calendar days are India days** (visit date, the MO's board, follow-up due dates), whatever the server clock. A referral at 00:30 IST belongs to that morning's board | Lambda runs in UTC; IST is 5½ hours ahead | Dec 18 |
| D19 | **Two MedGemma agents** (Strands): Intake gathers and asks, Assessment explains and writes. Intake → report → Assessment | Matches the visit; a clear multi-agent story on AWS | Dec 17 |
| D20 | Assessment agent **uses the rules engine as a tool for severity** and may only escalate, never lower a referral | Keeps D1; the "MedGemma alone missed N referrals, Saans Check 0" result stays valid | Dec 17 |
| D21 | "Diagnosis" = the protocol's condition name for the class, supplied by code; "remedies" = non-drug care from a vetted IMNCI/SAANS list per class and age (`care_hi`). A filter rejects steam, oil, cold baths, herbal/faith remedies, honey under 1 year, medicines, and any delay on a referral; the judge scores `care_safety` | Medicines need a doctor; folk remedies can harm; delay kills | Dec 17 |

### 4.2 Fine-tuning track (MedGemma 2 E4B, QLoRA)

```mermaid
flowchart LR
    S[1 Sampler - code<br/>structured cases<br/>stratified by class<br/>~30% boundary] --> RE[2 Rules engine<br/>class + rules fired<br/>= labels]
    RE --> GEN[3 Bedrock generators<br/>Nova Pro: train text<br/>Kimi K3.1: test text]
    GEN --> J[4 Cross-family judge<br/>gpt-oss-120b / Nova]
    J --> F[5 Filters<br/>schema · script · signs<br/>no-dose · Devanagari · dedup]
    F --> SP[6 Split by generator<br/>train + 5% val / test_synthetic]
    SP --> Q[7 QLoRA on SageMaker<br/>both tasks, one run]
    Q --> B[8 Benchmark<br/>base vs fine-tuned vs zero-shot<br/>on test_synthetic + 60 hand-written]
    B -->|beats base| SHIP[Swap in fine-tune]
    B -->|doesn't| KEEP[Keep base MedGemma<br/>report honestly]
```

| Item | Value |
|---|---|
| Base model | MedGemma 2 E4B (fallback MedGemma 1.5 4B) |
| Method | QLoRA, SageMaker training job, both tasks in one run, chat format |
| Cases | 4,000 (3,680 train / 320 test); 776 per class × 5 classes + 120 out-of-scope |
| Expected kept training rows | ~4,000 (Nova keeps ~57 % after filters in pilots) |
| T1 metrics | per-label F1, **danger-sign recall** |
| T2 metrics | class-match rate, Guardrails block rate, dose leaks = 0, unsafe care advice = 0, Hindi quality (judge + human spot check) |
| Provenance on every row | model id, prompt version, temperature, seed, timestamp, tokens |
| Status | Pipeline **Built** (154 tests); full generation **Running**; training **Planned** |

### 4.3 Rules engine (F3)

| Order | If | Then |
|---|---|---|
| — | Age ≥ 60 months | OUT_OF_SCOPE |
| 1 | Any red flag (gasping/irregular breathing, cold hands and feet, altered sensorium, cyanosis) | REFER_URGENT |
| 2 | Age < 2 months + any of: breathing ≥ 60, severe indrawing, abnormal temperature, not feeding, convulsions, reduced movement | REFER_NOW |
| 3 | Any general danger sign (cannot drink/feed, vomits everything, convulsions, lethargic/unconscious, stridor when calm, severe malnutrition) | REFER_NOW |
| 4 | Chest indrawing | REFER_NOW |
| 5 | SpO2 ≤ 92 % | REFER_NOW |
| 6 | Fast breathing: ≥ 50 at 2–11 months, ≥ 40 at 12–59 months | TREAT |
| 7 | Otherwise, cough < 14 days | HOME_CARE |
| 8 | Otherwise, cough ≥ 14 days | REFER_EVAL |
| + | TREAT + listed condition in history | TREAT, discuss with Medical Officer (never lowers a Refer) |

All rules are evaluated; the lowest matching order sets the class; every match is shown. Assumptions to confirm with someone clinical:
infants < 2 months use `abnormal_temperature` = ≥ 37.5 °C or < 35.9 °C; infants < 2 months with breathing 50–59 and nothing else → HOME_CARE (young-infant cut-off is 60). The table is **not clinically validated**, and the writeup says so.

### 4.4 System architecture (AWS)

```mermaid
flowchart TB
    subgraph Browser["Web app · AWS Amplify Hosting (React + Vite)"]
        NS[Health-worker screens<br/>F1, F3, F5]
        MS[Mother screens<br/>F2, F6]
        BD[PHC board · S1]
    end
    NS & MS & BD -->|sign-in| COG[Amazon Cognito<br/>user pool + identity pool]
    MS -->|speech| TR[IndicConformer STT<br/>SageMaker CPU endpoint]
    NS & MS & BD -->|REST, JWT| API[API Gateway HTTP API]
    API --> L1[Lambdas: patients, extract,<br/>board, device-mock, health]
    API --> AG[Agent Lambda<br/>Strands Agents, Python]
    AG --> RU[Rules engine ★ decides<br/>no model, no network]
    AG <--> DDB[(DynamoDB<br/>patients, visits)]
    L1 <--> DDB
    AG <--> SM[SageMaker endpoint<br/>MedGemma 2 E4B ± LoRA<br/>ml.g6.xlarge, L4 24 GB]
    L1 <--> SM
    AG --> GR[Bedrock Guardrails<br/>ApplyGuardrail]
    AG --> PO[Amazon Polly<br/>Kajal, hi-IN neural]
    PO --> S3[(Amazon S3<br/>audio, family page,<br/>models, eval)]
    NB[Bedrock: Nova Pro, Kimi K3.1,<br/>gpt-oss-120b] -.->|offline: training data| S3
    TJ[SageMaker training job<br/>QLoRA] -.-> SM
```

**API** (HTTP API, Cognito JWT on every route)

| Route | Lambda | Returns |
|---|---|---|
| `GET /patients?phone=` | patients | children + last 5 visits |
| `POST /patients` | patients | patientId |
| `POST /intake` | intake agent (MedGemma T1) | 10 labels with quote and confidence + the next question to ask |
| `POST /visits` | agent (Strands) | class, firedRules, nurseText, noteEn, familyHi, audioUrl, qrUrl, guardrail, fallbackUsed |
| `GET /visits/today` | board (S1) | today's visits by class |
| `GET /device/oximeter` | device-mock (S2) | spo2, pulse, `mock: true` |
| `GET /health` | health | ok, endpoint status |

**Data model** (DynamoDB, on-demand)

| Table | Key | Fields | Index |
|---|---|---|---|
| `patients` | `patientId` | name, motherName, motherPhone, dateOfBirth, conditions[], createdAt | GSI `byPhone` |
| `visits` | `patientId` + `visitTime` | findings, transcript, confirmedSigns, firedRules, class, texts, audioKey, guardrailResult, fallbackUsed, consent, visitDate | GSI `byDate` (S1) |

**S3 layout:** `audio/{visitId}.mp3`, `family/{visitId}.html`, `models/`, `eval/`, plus `training/identified/` and `training/deidentified/` for the data flywheel. Public access blocked; presigned URLs only.

**AWS services:** SageMaker endpoint + training job, Strands Agents, Transcribe, Polly, Bedrock (generation) + Guardrails, Lambda, API Gateway, DynamoDB, S3, Cognito, Amplify Hosting, SAM, CloudWatch + Budgets.
Not used on purpose: Step Functions, SNS SMS, Amazon Connect.

### 4.5 Safety layers

| Layer | Mechanism | Where |
|---|---|---|
| 1 Nurse confirms | Only nurse-entered or nurse-confirmed values reach the rules; voice signs are suggestions | Web app (F1, F2) |
| 2 Rules decide | Deterministic table; same input → same answer | Agent Lambda (F3) |
| 3 Model explains | Class passed as a fixed fact; code checks the class word; mismatch → regenerate once → template | `write_slip` (F5) |
| 4 Guardrail | ApplyGuardrail on every output: denied topics (doses, other diagnoses, delaying referral), grounding check against findings, PII masking in logs | `check_guardrail` (F5) |
| Training-time | Dose/drug-name filters, class-phrase checks and a cross-family judge keep bad slips out of the fine-tune | `datagen` filters |

### 4.6 Data flywheel (pitch + minimal build)

Each consented visit yields labelled Hindi data: complaint transcript ↔ signs the nurse confirmed; findings + rules class ↔ the MO's diagnosis; follow-up outcome (better / same / worse).
Two stores (identified vs de-identified), retraining never deploys automatically (must pass the safety test set with 0 missed referrals), and the health system owns the data.
**Build for the hackathon:** consent screen, MO diagnosis pick-list, de-identified S3 prefix. **Describe only:** the retraining pipeline.

### 4.7 AWS access (checked Dec 17 with the `saans` profile)

| Service | ap-south-1 (Mumbai) | ap-southeast-2 (Sydney) | Notes |
|---|---|---|---|
| Bedrock runtime (Nova, Kimi, gpt-oss) | Allowed | Allowed (86 models) | Data generation runs in Mumbai |
| Bedrock Guardrails | — | Allowed | Hindi support in Sydney still to check |
| DynamoDB, Lambda, API Gateway, Cognito, S3, CloudFormation, KMS, Glue, Athena, CloudWatch Logs, Amplify | **Blocked (SCP)** | Allowed | |
| SageMaker | **Blocked (SCP)** | Allowed | Quotas: 1 × ml.g6.xlarge endpoint, 1 × ml.g6e.xlarge endpoint, 1 × ml.g5.xlarge endpoint, 1 × g6/g5 training; g4dn = 0 |
| Polly | **Blocked (SCP)** | Allowed | Kajal (neural, hi-IN) synthesised successfully |
| Transcribe | Blocked | **Blocked** (also us-east-1, ap-southeast-1, eu-west-1) | Replaced by IndicConformer on SageMaker (D24) |
| MedGemma 2 in SageMaker JumpStart | — | **Not listed** | Deploy from Hugging Face (needs a HF token with the HAI-DEF terms accepted). Gemma 4 E4B and Whisper large-v3-turbo **are** in JumpStart |
| Budgets | | | One existing budget: "My Monthly Cost Budget", $100 |

---

## 5. Evaluation

| Metric | Target |
|---|---|
| Missed referrals (expected Refer, system says Treat/Home care) on 60 hand-written cases | **0** for Saans Check; MedGemma-alone baseline reported as measured |
| Rules class agreement | 100 % |
| Slip faithfulness (class word matches, grounding passes) | 60 / 60 |
| Dose text reaching the screen | 0 |
| Hindi quality (native speaker, 10 outputs, 1–5) | ≥ 4 average |
| Fine-tune: T1 danger-sign recall, T2 class-match | Fine-tuned ≥ base, or keep base |
| End-to-end time (warm endpoint, median of 20) | < 10 s |

The 60 cases: 15 boundary, 15 danger-sign, 10 red-flag, 10 plain cough/cold (incl. ≥ 14 days), 10 history-raises-caution.

How to write the cases and run the benchmark: [EVAL.md](EVAL.md).

---

## 6. Where things stand (Dec 17)

| Workstream | Status |
|---|---|
| Git repo, ignores | **Built** |
| Rules engine + boundary tests | **Built** (in `datagen/rules/`; the app imports it) |
| Data-generation pipeline (sampler, prompts, Bedrock client, judges, filters, split, SFT export) | **Built**, 154 tests, ruff clean |
| AWS CLI access (`aws login --profile saans`) + Bedrock model access | **Done** (free-tier limits noted in D14) |
| Full synthetic data run (4,000 cases, Nova Pro / Kimi K3.1 / gpt-oss-120b) | **Running** (~2.5–3 h) |
| 60 hand-written eval cases | **Open**: must be written before reading generated data |
| QLoRA training job + benchmark | Planned (Day 2) |
| SageMaker GPU quota (g6.xlarge training + endpoint) | **Open**: confirm |
| Budget alarms at $50 / $120 | **Open**: confirm |
| Bedrock Guardrail (Hindi, Standard tier) | Planned (`guardrail: null` in datagen config) |
| Web app, API, agent, DynamoDB, Polly, Transcribe | Planned (UI prototype done: 13 screens in `ui/`) |

### Open decisions

0. Agent 2's escalation flags (recheck breath count, inconsistent answers) start as a base-MedGemma prompt; train for them only if time allows.
1. Confirm D10: the fine-tuned MedGemma replaces the GLiNER extractor.
2. Confirm SageMaker GPU quota in ap-south-1, or pick the fallback (MedGemma 1.5 4B, or a notebook/EC2 GPU).
3. Whether to submit the Anthropic use-case form later to add Claude 4.x as a second training family (more variety).
4. Scope of the MO board (S1): the prototype's "Doctor has seen the report ✓" promotes it toward core.
5. Clinical review of the two infant assumptions in section 4.3.
