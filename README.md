# Saans · साँस

Decision support for India's auxiliary nurse-midwives (ANMs) when a child under 5 comes in with cough or difficult
breathing. The mother speaks to **Saans Didi** in Hindi; the nurse counts breaths and takes readings; the
protocol engine assigns referral, treatment or home care. The configured chat model writes Hindi and English family instructions. MedGemma can provide an advisory opinion. Referrals appear on the PHC doctor’s board.

> Decision support only. The final decision is the health worker's or doctor's. All data in the demo is made up.

## Try it

**Android** · [Kotlin client and device checklist](mobile/README.md). Use Android 12+ with offline Hindi speech packs. The source targets the production API in Sydney.

**Web fallback** · https://main.d2wkfa7n9aq2s.amplifyapp.com

**Local regression** · [60 synthetic cases](backend/eval/results.md) with a simulated worker and fake model. Live endpoint and device verification are separate.

### Demo sign-in

These shared accounts are public. Use only synthetic data. Anyone with these details can view and change demo records.

| Sign in as | Role | Mobile number | PIN |
|---|---|---|---|
| Sister Sunita | Nurse (ANM), Rampur Sub-Centre | `9811111111` | `1460` |
| Dr Mehta | Doctor (MO), Sadar PHC | `9822222222` | `4501` |

Start as the nurse. On **Find child**, enter **`9833333333`** to find Kavita and her children Aarav and Diya.
This is a family lookup number. No family PIN is needed. Sign out and use the doctor account to review referrals.

Disable these accounts or rotate their PINs after judging. Remove the demo hints before using any real records.

### A 3-minute walkthrough (the Diya case)

1. Sign in as Sunita. Find `9833333333`, check the caregiver and select Diya.
2. Tap Speak and say “चार दिन से खाँसी है और कल रात झटके आए थे।” Confirm only accurate suggestions. Use the text box if needed.
3. Complete the exam using the synthetic Diya readings. Review highlights unanswered questions. Check each answer before sync.
4. Show the server classification, fired rules and warnings. Open mother mode and play the Hindi voice. Show the QR and the Android print preview. Finish the visit so history updates.
5. Sign in as Dr Mehta. Match the referral, confirm arrival and submit the simulated review.

### What is switched on

Both Android and web save two independent preferences under **Voice settings**. New installations start with on-device speech recognition and playback. Enable **Gnani** to send spoken answers for cloud transcription. Enable **Amazon Polly** to have Kajal read replies aloud. Either switch works on its own. If a provider is unavailable, the app reports the issue. You can type or change the setting.

Select **New family** immediately after nurse sign-in, or enter a mobile number to find an existing family. **Show to mother** uses the selected language for text and playback.

The fine-tuned MedGemma endpoint receives a compact record of measurements, confirmed signs and known conditions. The protocol result is withheld. The API compares the prediction with the protocol and flags disagreements for the worker. The protocol remains authoritative. Verify live status before a demo and stop paid endpoints after use.

## How it works

The phone sends the transcript to the talking agent and saves exam answers in an encrypted draft. Didi reads back one transcript-supported finding at a time. The API records a voice confirmation only after matching playback and a clear answer. Nurses can also confirm or dismiss each suggestion. The API stores confirmed findings in DynamoDB. The Python rules engine assigns the class. The production configuration uses Qwen3 235B on Bedrock for Didi and the slip. The model writes the nurse explanation, doctor note and family instructions from the recorded facts. A rejected slip stays empty until a successful retry. The protocol result remains available. The doctor sees referrals on the board. A private S3 family page can include Polly audio. The consented de-identified pipeline feeds the S3 data lake and Athena.

All on AWS, region ap-southeast-2 (Sydney): Amplify, API Gateway + Lambda, Cognito (phone + PIN), DynamoDB,
SageMaker, Bedrock Guardrails, Polly, S3, KMS, Secrets Manager, Athena. More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
[docs/DATA_MODEL.md](docs/DATA_MODEL.md), [docs/API.md](docs/API.md), [docs/MODEL_OUTPUT_MATRIX.md](docs/MODEL_OUTPUT_MATRIX.md).

Run `cd backend && .venv/bin/python -m eval.talk_replay` to reproduce the [scripted conversation checks](backend/eval/talk-results.md). These use synthetic transcripts and mocked providers.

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
| `mobile/` | Android client in Kotlin and Jetpack Compose, on-device speech and encrypted drafts |
| `frontend/` | React + TypeScript web app (13 screens) |
| `backend/` | API, agents, rules hookup, data access, speech, outputs; `backend/eval/` benchmark |
| `datagen/` | Rules engine, prompts, safety filters, synthetic training-data generation on Bedrock |
| `infra/` | CloudFormation / SAM, deploy scripts, SageMaker endpoint scripts, Athena |
| `docs/` | Architecture, data model, API, model-output safety matrix, evaluation |
