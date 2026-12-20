# Saans Check product benchmark

20 December 2026 · Winter Hacks · synthetic cases only

## What the tests show

| Check | Observed result | Scope |
| --- | --- | --- |
| Backend | 814 passed | Includes the Hindi Diya referral and doctor review, version conflicts, access control and provider outages. |
| Rules and data generation | 174 passed | Local suite. |
| Web | 151 passed | TypeScript and production build passed. Includes direct links to unverified slips and interrupted playback. |
| Android | 11 passed | JUnit rerun against previously compiled policy classes. No new device test. |
| Protocol cases | 60/60 exact, 34/34 referrals, no extra referrals | Fake model and simulated worker. Six separate examples excluded. |
| Scripted conversation | 22/22, no false confirmations | Mocked transcripts, model outputs and playback events. |

The simulated worker supplies missing facts. Before that step the fake extractor recovered 59 of 92 expected facts, with no extra facts. It found all 25 positive warning signs. It missed 18 cough durations and 15 negative signs across 28 cases. These numbers measure this fixture set and do not establish clinical accuracy.

## Qwen3 235B on Bedrock

The final sample used the current Didi prompts and validators with Bedrock Converse in Sydney. Each row is one synthetic first turn. The test compared pending suggestions with the expected facts, checked the read-back and verified the turn did not automatically save a finding. Elapsed times sum model-reported latency for extraction and read-back. They exclude microphone, speech processing, network overhead, database calls and subsequent confirmation.

| Input | Expected suggestion | Result | Model time |
| --- | --- | --- | ---: |
| Hindi demo, two facts | Four days of cough and reported fits | Both captured | 1,807 ms |
| Hindi, previous night | Fits present | Pass | 1,207 ms |
| Hindi, duration | Four days of cough | Pass | 1,333 ms |
| Romanized Hindi | Fits present | Pass | 1,189 ms |
| English denial | Fits absent | Pass | 784 ms |
| English repetition | Three days of cough | Pass | 990 ms |
| Hindi, short report | Fits present | Pass | 1,298 ms |

Median model time was 1,207 ms. The referral, home-care and treatment slips passed local validation and the configured Bedrock Guardrail at 6,014, 5,089 and 5,077 ms respectively. These were isolated live model requests with local application logic. The production client streams replies, so this test does not establish end-to-end timing. An earlier prompt revision missed the fits in the combined example and failed three slip checks. Model selection alone cannot reproduce the final results.

## Web and Android

The production web build and Android source target the same API Gateway and Cognito app client. Both rely on the backend to select the chat and slip model. The nurse workflow covers sign-in, lookup or registration, consent, intake, exam, review, results, family view, QR, print and follow-up. The doctor workflow covers referral receipt, review and district analytics.

The web app checks the writer, guardrail, fallback flag and content before showing family text or a doctor note. It blocks direct links to unverified family and print views. Replay uses the last reply without sending a new turn. Interrupted playback cannot authorize a voice confirmation.

Android uses an installed recognizer and voice. The browser prefers supported local voices and recognition and can use the server audio path. A real phone, actual speech in a noisy room, live Gnani recognition and playback, and a full signed-in production visit still need separate verification. The protocol result remains separate from generated explanations and the MedGemma advisory.

## Reproduce the local checks

Run the following from the project root with dependencies installed.

```sh
(cd backend && .venv/bin/python -m pytest -q)
(cd datagen && .venv/bin/python -m pytest -q)
(cd frontend && npm run typecheck && npm test)
(cd backend && .venv/bin/python -m eval.run --model fake)
(cd backend && .venv/bin/python -m eval.talk_replay)
(cd mobile && ./gradlew :app:testDebugUnitTest)
```

For the video, demonstrate one complete synthetic handoff and show AWS handling it. Credit external APIs and AI coding tools in the writeup. Verify the repository and YouTube links while signed out.

[Winter Hacks criteria](https://www.wemakedevs.org/aws/winter) · [Official rules](https://www.wemakedevs.org/aws/winter/rules)
