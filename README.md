# Saans Check · साँस चेक

Decision support for India's auxiliary nurse-midwives (ANMs) when a child under 5 comes in with cough or difficult
breathing. The mother speaks to **Saans Didi** in Hindi; the nurse counts breaths and takes readings; the
**national childhood-pneumonia protocol (rules, not AI)** decides refer / treat / home care; **MedGemma** explains the
decision and writes simple Hindi lines and care steps for the family; the referral reaches the PHC doctor's board.

> Decision support only. The final decision is the health worker's or doctor's. All data in the demo is made up.

## Try it

**Live app:** https://main.d1m9a9f052fnm8.amplifyapp.com (works on a phone; Hindi first, English switch top right)

### Demo sign-in

Enter the 10-digit mobile number (no +91), tap आगे (Next), then the 4-digit PIN.

| Who | Role | Mobile number | PIN |
|---|---|---|---|
| Sister Sunita | ANM (nurse-midwife) at Rampur Sub-Centre | `9811111111` | `4746` |
| Dr Mehta | Medical Officer at Sadar PHC | `9822222222` | `9067` |

Demo family (no sign-in; the nurse searches for it): mother **Kavita**, phone **`9833333333`**, children
**Aarav** (3 years) and **Diya** (8 months).

These are demo accounts holding made-up data. Change the PINs (`infra/seed_demo.py` / Cognito) before showing the
app to anyone outside the team for long.

### A 3-minute walkthrough (the Diya case)

1. Sign in as **Sister Sunita**.
2. **Find child:** enter `9833333333` → **खोजें** (Search) → **जाँच शुरू करें** (Start check) for **Diya**.
3. **Mother speaks:** Saans Didi asks her first question aloud. Tap the mic and speak (Hindi), or type what the
   mother said in the box, e.g. `char din se khansi hai aur kal raat usko jhatke aaye the`
   ("cough for four days, she had fits last night"). Yellow **suggestion chips** appear (fits: yes; cough: 4 days),
   each quoting her words. Tap **सही है** (correct) to confirm each. Chips are only suggestions.
4. **Exam (4 steps):** count breaths for 60 s (or type `56`), take weight / temperature / SpO2 (the device is a
   clearly-labelled mock), chest indrawing yes/no, then every danger sign yes/no.
5. **Review → जाँचें (Check).** If anything is unanswered the check is refused and the missing questions are
   listed; answer them and press Check again. Unanswered is never treated as "no".
6. **Result:** *अभी अस्पताल भेजें / Refer now*, with the rules that fired and any warnings (e.g. "measure SpO2
   again"). Then **माँ को दिखाएँ** (Mother mode: large Hindi text + audio) and **पर्ची छापें** (printable referral
   slip with a QR code to the family's care page and audio).
7. Sign out, sign in as **Dr Mehta**: the case is on the PHC board. Mark it received, write a review
   (e.g. severe pneumonia, admitted). The child's record now carries that history for future visits.

### What is switched on

The two model endpoints on SageMaker cost money per hour, so they are **started only for demos and judging
windows**:

| Part | Where | When it is off |
|---|---|---|
| MedGemma (`saans-medgemma`) | SageMaker, ml.g6.xlarge | The slip uses vetted template text; intake suggests danger-sign chips from keywords only |
| Speech-to-text, IndicConformer (`saans-stt`) | SageMaker, ml.m5.xlarge | Recording shows "speech unavailable": type what the mother said |
| Everything else (web, API, sign-in, tables, Guardrail, Polly voice, data pipeline) | always on | — |

Start / stop (needs `aws login --profile saans --region ap-southeast-2`):

```bash
backend/.venv/bin/python infra/medgemma/endpoint.py start   # ~15-25 min; stop with: ... stop
backend/.venv/bin/python infra/stt/endpoint.py start         # ~10-15 min; stop with: ... stop
```

## How it works

```
mother's voice ──► IndicConformer (speech-to-text, SageMaker)
                      │
                      ▼
Intake agent (MedGemma) ──► suggestion chips ──► nurse confirms / dismisses
                                                     │
nurse's measurements and yes/no answers ─────────────┤
                                                     ▼
                               Rules engine (IMNCI / SAANS protocol) ──► class: refer / treat / home care
                                                     │
                                                     ▼
Assessment agent (MedGemma): explanation, Hindi family lines, care steps, MO note; may only ESCALATE
  └─► safety gates + Bedrock Guardrail ──► vetted template if anything fails
                                                     │
                     ┌───────────────────────────────┼──────────────────────────────┐
                     ▼                               ▼                              ▼
          Polly (Hindi audio)            referral → PHC board (MO)       de-identified, consented copy
          + family page (S3, QR)                                          → S3 data lake (Athena)
```

All on AWS, region ap-southeast-2 (Sydney): Amplify, API Gateway + Lambda, Cognito (phone + PIN), DynamoDB,
SageMaker, Bedrock Guardrails, Polly, S3, KMS, Secrets Manager, Athena. More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
[docs/DATA_MODEL.md](docs/DATA_MODEL.md), [docs/API.md](docs/API.md), [docs/MODEL_OUTPUT_MATRIX.md](docs/MODEL_OUTPUT_MATRIX.md).

## Run it locally (no AWS needed)

```bash
# backend: in-memory demo data, fake model and fake speech-to-text
cd backend && python3.11 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt   # once
PORT=8000 .venv/bin/python -m saans.api.local

# web app (second terminal)
cd frontend && npm install          # once
VITE_AUTH=dev npm run dev           # http://localhost:5173 — pick Sister Sunita or Dr Mehta, no PIN locally
```

Tests: `cd backend && .venv/bin/python -m pytest -q` · `cd frontend && npm test` · `cd datagen && .venv/bin/python -m pytest -q`

## Benchmark

Hand-written evaluation cases go in `backend/eval/cases/` (format: [docs/EVAL.md](docs/EVAL.md)).

```bash
cd backend
.venv/bin/python -m eval.run --model fake                              # no AWS
.venv/bin/python -m eval.run --model endpoint --endpoint saans-medgemma  # real MedGemma (endpoint must be running)
```

The run fails if a single expected referral is missed.

## Deploy

See [infra/README.md](infra/README.md): `infra/deploy.sh` (API + Guardrail), `infra/seed_demo.py` (demo data and
sign-in users), `infra/deploy-web.sh` (Amplify), `infra/use-model.sh` (swap in a fine-tuned MedGemma).

## Repository

| Folder | What |
|---|---|
| `frontend/` | React + TypeScript web app (13 screens) |
| `backend/` | API, agents, rules hookup, data access, speech, outputs; `backend/eval/` benchmark |
| `datagen/` | Rules engine, prompts, safety filters, synthetic training-data generation on Bedrock |
| `infra/` | CloudFormation / SAM, deploy scripts, SageMaker endpoint scripts, Athena |
| `docs/` | Architecture, data model, API, model-output safety matrix, evaluation |
