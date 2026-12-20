<p align="center">
  <img src="frontend/public/saans.svg" width="88" height="88" alt="Saans logo">
</p>

# Saans · साँस

**Hindi and English decision support for nurses assessing children under five with a cough or difficulty breathing.**

At a village sub-centre, a caregiver describes what happened overnight. The nurse counts breaths, takes readings and checks each reported sign. If the visit results in a referral, the medical officer at the primary health centre (PHC) can see the findings, acknowledge arrival and record the outcome. The family can hear the instructions in their own language.

Saans connects those steps in one visit. **A Python rules engine assigns the protocol category.** Saans Didi helps collect the history, and the nurse can see which rules fired and where each finding came from.

[Try the web demo](https://main.d2wkfa7n9aq2s.amplifyapp.com/) · [Android builds](#android-builds) · [Demo sign-in](#demo-sign-in) · [Architecture](#architecture) · [Run locally](#run-locally) · [Evaluation](#evaluation)

> **Prototype for WeMakeDevs × AWS Winter Hacks.** Use synthetic data only. The demo accounts are shared, and other users can view or change their records. The results below measure software behavior on synthetic cases. Clinical decisions remain with the health worker or doctor.

## Android builds

Both signed APKs require Android 12 or newer. They have separate package IDs, so you can install both on the same phone. On GitHub, open the APK link and choose **Download raw file**.

| Build | Package | When to use it |
| --- | --- | --- |
| [Saans Demo](apks/Saans-1.0-Demo-Recording.apk) | `org.saans.check.demo` | Try the sample visit or record a walkthrough. The app displays the demo sign-in details and allows screen capture. |
| [Saans 1.0 production](apks/Saans-1.0-release.apk) | `org.saans.check` | Use the standard release with screen capture blocked and demo credentials hidden. |

The production label identifies the Android build configuration. Both builds use the hosted service. The demo package does **not** isolate records in a separate database.

## Demo sign-in

Use these accounts in the hosted [web app](https://main.d2wkfa7n9aq2s.amplifyapp.com/) or Android demo. Start with the nurse.

| Account | Facility | Mobile number | PIN |
| --- | --- | --- | --- |
| Sister Sunita · Auxiliary nurse-midwife (ANM) | Rampur Sub-Centre | `9811111111` | `1460` |
| Dr Mehta · Medical officer (MO) | Sadar PHC | `9822222222` | `4501` |

**Family lookup** — Enter `9833333333` on **Find child** to find Kavita and her children, Aarav and Diya. This number needs no PIN.

### Walk through Diya’s referral

This [automated visit test](backend/tests/api/test_android_workflow.py) supplies the example observations and expected result.

1. **Find Diya.** Sign in as Sunita, search for Kavita and select eight-month-old Diya. Check the child’s identity and the consent screen before starting.
2. **Tell Didi what happened.** Tap **Speak** or type “चार दिन से खाँसी है और कल रात झटके आए थे।” The caregiver reports four days of coughing and an episode of fits last night. Review each suggestion. Confirm only what the caregiver said and fill in anything Didi missed.
3. **Record the simulated exam.** Use 56 breaths in one minute, SpO₂ of 93%, temperature of 38.4 °C and weight of 7.4 kg. In this example, convulsions are present, chest indrawing is absent and all remaining signs are absent. Answer each question explicitly.
4. **Review and sync.** Select **Sync and assess**. Expect `REFER_NOW`. Both the danger-sign and fast-breathing rules fire. The result shows which rule took priority.
5. **Explain the result.** When the verified slip is ready, open **Show to mother**, play the Hindi instructions, and inspect the QR code and print preview. Finish the visit to update the child’s history.
6. **Check the handoff.** Sign out, sign in as Dr Mehta and find Diya on today’s board. Open the referral, acknowledge arrival and submit a simulated review. The doctor’s outcome becomes part of Diya’s history.

### Voice and connectivity

Open **Voice settings** to choose recognition and playback independently. Both cloud switches start off on a fresh installation.

| Setting | Default | Cloud option |
| --- | --- | --- |
| Speech recognition | Device or browser recognition | Gnani Prisma transcribes audio sent through the API |
| Read aloud | Installed voice | Amazon Polly reads the reply using Kajal |

For Android, install matching Hindi or English speech and voice packs. If recognition fails, type the reply. Local recognition still sends the transcript to the API for Didi’s next turn. Enable cloud speech only with permission.

**If the connection drops mid-exam**, Android keeps an encrypted draft on the phone. Reconnect, review the pending answers and sync. If another device changed the visit, compare both versions before continuing. Sign-in, lookup, Didi turns, assessment and the referral board require connectivity.

## Architecture

The Kotlin and React clients share one API. The AWS deployment targets Sydney (`ap-southeast-2`). The API checks the worker’s role and facility before returning visit data.

```mermaid
flowchart TD
    A["Android · Kotlin and Compose"] --> G["API Gateway"]
    W["Web · React on Amplify"] --> G
    C["Cognito · phone and PIN"] -->|JWT validation| G
    G --> L["Python API on Lambda"]
    L --> R["Protocol rules in Lambda"]
    L <-->|Visits and events| D[("DynamoDB")]
    L --> M["Bedrock and SageMaker"]
    L --> V["Gnani and Polly"]
    L --> F["Private S3 family pages"]
    D -->|Streams| P["Consent check and de-identification"]
    P --> S["S3 training copies"]
    S --> Q["Athena"]
```

### How a conversation becomes a referral

A caregiver’s sentence can contain several observations. Saans keeps the original words, proposed findings and confirmed answers separate. Only confirmed answers and recorded measurements enter the protocol.

```mermaid
flowchart TD
    T["Caregiver speech or text"] --> I["Didi · Qwen3 on Bedrock"]
    I --> P["Suggestion with supporting words"]
    P --> H{"Confirmed?"}
    H -->|No or unclear| U["Dismiss, clarify or answer manually"]
    H -->|Yes| F["Confirmed findings"]
    U -->|Explicit answer| F
    E["Nurse measurements"] --> F
    F --> R["Python rules engine"]
    F --> B["MedGemma on SageMaker"]
    R --> K["Saved category and fired rules"]
    K -->|Referral indicated| D["Receiving PHC board"]
    K --> S["Qwen3 slip writer and validation"]
    K --> X["Compare for worker review"]
    B --> X
    S -->|Accepted| A["Family instructions and doctor note"]
```

| Component | Responsibility | Boundary |
| --- | --- | --- |
| [Saans Didi](backend/saans/agents/talk.py) | Qwen3 235B on Amazon Bedrock asks follow-up questions and proposes findings with evidence from the transcript. | A voice confirmation requires a matching completed read-back and an unambiguous answer. An interrupted question stays pending. |
| [Protocol engine](datagen/rules/engine.py) | Evaluates ordered rules and records every match. The highest-priority match sets the category. | Missing required answers block assessment. History can add a caution without lowering the category. |
| [MedGemma advisory](backend/saans/agents/triage.py) | A fine-tuned MedGemma model receives structured observations and known conditions. It predicts a category, supporting fields and checks for review. | The prompt excludes identifiers and the protocol decision. A disagreement flags the case for review. The model cannot change the referral. |
| [Slip writer](backend/saans/agents/assessment.py) | Qwen3 drafts the nurse explanation, doctor note and bilingual family instructions. Application validators and Bedrock Guardrails check the output. | A rejected slip stays unavailable. The nurse can retry it while the saved protocol result remains visible. |
| [Referral workflow](backend/saans/api/routes.py) | Routes eligible visits to the configured facility and records receipt, review and follow-up. | An unresolved destination is flagged. The API only reports a sent referral when it can identify the receiving facility. |

### Records and consent

- **Visit record.** DynamoDB stores workers, facilities, families, consents, visits and events. Findings retain their source, such as a breath count, a manual reading or a confirmed suggestion. Version checks prevent silent overwrites.
- **Family copy.** The [output service](backend/saans/outputs/speech.py) can publish a private S3 page with bilingual text and audio. The QR code carries a time-limited link. Anyone holding a valid link can open it.
- **Training copy.** A [separate Lambda](backend/saans/pipeline/deidentify.py) processes changes to visits, events and consent. It checks permission for training before writing a de-identified copy to S3. Withdrawal removes the current copy from queries. Older object versions follow the bucket retention policy.

See the [data model](docs/DATA_MODEL.md), [API routes](backend/saans/api/routes.py), [exam guides](docs/EXAM_GUIDES.md) and [infrastructure definitions](infra/api.yaml). The [original architecture brief](docs/ARCHITECTURE.md) records early design choices. The diagrams above describe the implemented model roles and failure behavior.

## Run locally

Use Python 3.11, Node.js 22.12 or newer and npm. Start both terminals in the repository root. The local web workflow uses an in-memory database and a scripted chat provider. It needs no AWS account.

**Terminal 1 — API**

```bash
cd backend
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
CHAT_PROVIDER=fake MEDGEMMA_ENDPOINT= MEDGEMMA_OLLAMA_MODEL= PORT=8000 .venv/bin/python -m saans.api.local
```

**Terminal 2 — web client**

```bash
cd frontend
npm ci
VITE_AUTH=dev VITE_API_URL=http://localhost:8000 npm run dev
```

Open [localhost:5173](http://localhost:5173) and choose Sunita or Dr Mehta without a PIN. Use the same family lookup number. Restarting the API resets the sample data. The scripted provider is useful for navigation and manual exam entry. Live speech services, model quality and verified cloud slips need separate testing.

### Build Android from source

Use JDK 17 and Android SDK 35 with Build Tools 35.0.0. Set `ANDROID_HOME` to your SDK path. The repository includes a Gradle bootstrap script for macOS and Linux.

```bash
cd mobile
./gradlew :app:testDebugUnitTest :app:assembleDebug
```

The debug APK appears in `mobile/app/build/outputs/apk/debug/`. The [Android API client](mobile/app/src/main/java/org/saans/check/Api.kt) points to the hosted service independently of the web environment. See the [device checklist](mobile/README.md#physical-phone-acceptance-checklist) and [signed APK installer](mobile/phone/README.md).

## Evaluation

The three checks answer different questions. All use synthetic data.

| Question | Result | What the test covers |
| --- | --- | --- |
| [Does the protocol return the expected category?](backend/eval/results.md) | **60/60** exact, including **34/34** referrals | A simulated worker supplies missing observations. The fake extractor found 59 of 92 expected facts before that step. |
| [Can a conversation save an unsupported finding?](backend/eval/talk-results.md) | **22/22** scripted cases passed, **0** false confirmations | Mocked transcripts, playback interruptions, ambiguous replies and deliberately incorrect model suggestions. |
| [How often did MedGemma agree with the protocol?](infra/README.md#medgemma-review-for-the-1500-case-run) | **192/200** categories matched (96%), including **120/120** referral cases | The SageMaker evaluation used a separate synthetic holdout after fine-tuning on 1,500 cases. Evidence matched in 188 cases and review checks in 155. |

**How to read the scores.** In the 60-case local run, validators rejected four fake-model slips for mismatched readings. The classifications still matched. Check the per-case warnings in `results.jsonl` for rejected slips because the summary’s “model slip used” count includes them. The MedGemma comparison measures agreement with the software rules. None of these tests establishes clinical accuracy or real-world speech performance.

### Reproduce the local checks

Run from the repository root after the local setup. The first test follows Diya from Hindi intake through the doctor’s review.

```bash
(cd backend && .venv/bin/python -m pytest -q tests/api/test_android_workflow.py)
(cd backend && .venv/bin/python -m eval.run --model fake)
(cd backend && .venv/bin/python -m eval.talk_replay)
(cd backend && .venv/bin/python -m pytest -q)
(cd frontend && npm run typecheck && npm test)
(cd datagen && python3.11 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt && .venv/bin/python -m pytest -q)
```

The protocol runner writes results to `backend/eval/out/` and fails on a missed expected referral. See the [evaluation guide](docs/EVAL.md), [Winter Hacks benchmark](docs/WINTER_HACKS_BENCHMARK.md) and [MedGemma holdout evaluator](training/medgemma_ft/triage/eval_blind.py) for methodology and limitations.

## Deploy on AWS

Follow the [deployment runbook](infra/README.md) with credentials for the intended account and stage. The local commands above do not deploy infrastructure.

1. Create the [data stack](infra/template.yaml) and obtain the Amplify origin for the web client.
2. Deploy the guardrail and API with [deploy.sh](infra/deploy.sh). Configure Bedrock access, the allowed web origin and the Gnani secret in Secrets Manager. The production chat configuration uses `bedrock` and `qwen3-235b`.
3. For the independent advisory, configure the SageMaker endpoint through `MedgemmaEndpointName`. Verify it against the holdout before routing traffic. Running GPU endpoints incur charges.
4. [Seed synthetic accounts](infra/seed_demo.py) only in a new demo environment. [Publish the web build](infra/deploy-web.sh) using that stage’s API and Cognito outputs. Point Android at the same deployment before building your own APK.
5. Verify login for both roles, referral routing, speech settings, slip rejection and recovery, and all three DynamoDB stream mappings.

Keep credentials, signing keys and model weights outside Git. Disable shared accounts and remove demo hints before any non-demo deployment. Review clinical governance, privacy, retention and device controls separately before considering use with real records.

## Repository guide

| Path | Contents |
| --- | --- |
| [apks/](apks/) | Signed production and recording-enabled demo builds |
| [mobile/](mobile/) | Kotlin, Jetpack Compose, encrypted drafts and phone checks |
| [frontend/](frontend/) | React, TypeScript, Vite and browser speech controls |
| [backend/](backend/) | Python API, agents, authentication, storage, outputs and evaluation |
| [datagen/](datagen/) | Shared rules engine, prompts, validators and synthetic case generation |
| [training/medgemma_ft/](training/medgemma_ft/) | SageMaker fine-tuning, model merging and evaluation |
| [infra/](infra/) | CloudFormation, SAM, model deployment and Athena queries |
| [docs/](docs/) | Design notes, data contracts, exam illustrations and benchmarks |

## About me

I’m **[Divyansh Parashar](https://github.com/DivyanshParashar1)**. I built Saans for WeMakeDevs × AWS Winter Hacks, from the Android and web clients to the AWS backend and MedGemma fine-tuning.

My work on voice interfaces spans two projects. In Saans, I focused on helping nurses catch misunderstandings before an answer becomes part of a child’s record. For Lenskart’s Vision Hack, I built **Buddy**, a voice assistant prototype for B by Lenskart smart glasses that works both online and offline.

## License

Released under the [MIT License](LICENSE). Saans is a prototype for synthetic data only and is not a medical device.
