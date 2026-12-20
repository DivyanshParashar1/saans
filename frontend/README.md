# Saans · साँस web app

React + TypeScript + Vite. Built from the 13-screen prototype in `ui/*.dc.html` (kept out of git; same look,
strings and layout). Talks to the backend in `backend/` (contract: `docs/API.md`).

```bash
cd backend && PORT=8000 .venv/bin/python -m saans.api.local   # local API with demo data (in-memory)
cd frontend && npm install && npm run dev                       # http://localhost:5173
npm test        # vitest
npm run build   # typecheck + production build
```

[Public demo sign-in details](../README.md#demo-sign-in) are also shown in the hosted app. Use **Sister Sunita (ANM)** for the visit flow, **Dr Mehta (MO)** for the PHC board. Demo mother's
phone: **9833333333** (children Aarav and Diya).

## Shared code (the shell): use it, don't fork it

| File | What |
|---|---|
| `src/api/client.ts` | `api.*` for every route; throws `ApiError` (`.status`, `.code`, `.missing`) |
| `src/api/types.ts` | Types of the backend's JSON. Real responses in `src/api/fixtures/*.json` |
| `src/i18n.tsx` | `useT(S)` with per-screen `S = { hi: {...}, en: {...} }`, `useLang()`, `fmt()` |
| `src/labels.ts` | Hindi/English names for every protocol fact (`FACTS`), `findingFor()`, `CLASS_INFO` colours |
| `src/components/Layout.tsx` | Top bar + content column + safety banner; `aside` prop for the Didi panel; `ErrorBox` |
| `src/components/Didi.tsx` | Saans Didi panel; plays the selected native voice or Amazon Polly; `useSpeech()` |
| `src/components/icons.tsx` | Logo, person, speaker, mic, Didi figure (from the prototype) |
| `src/audio/recorder.ts` | Mic to 16 kHz mono WAV base64 for `api.intakeAudio` |
| `src/useVisit.ts` | Load the visit from the `:visitId` route param; `childName()` |
| `src/App.tsx` | Routes and `PATHS` |
| `src/styles.css` | The prototype's classes: `.btn .pri .tl .sec .card .key .tag .bubble .hd`, plus shell classes |

## Rules every screen follows

- **Hindi first.** Every visible string in both `hi` and `en`, taken from the prototype's `D` dictionary where
  it has one. Hindi text that the mother hears or reads gets `lang="hi"`.
- **Big targets.** Buttons at least 56–60 px high, text 20 px or more, as in the prototype. Works on a 375 px
  phone and a 1366 px laptop.
- **The rules decide, not the app.** Never compute a risk class in the frontend; show `visit.rules` and
  `visit.assessment` as the backend returns them. Never show a drug name or dose.
- **Chips are suggestions.** Suggested values need the worker's tap (confirm/dismiss); never auto-confirm.
- **Every answer explicit.** A sign is answered yes or no by the worker; unanswered is shown as unanswered,
  never as "no". `api.assess` refuses (400, `error.missing`) until every fact is answered: show that list and
  let the worker answer each one there.
- **Errors visible.** Show `ApiError.message` in `ErrorBox`; keep the user's input.
- **Accessible.** Real `<button>`s, labels on inputs, `role="status"` for live text, focus outlines kept.
- **Tests.** Each screen gets at least one vitest + Testing Library test with `api` mocked from the fixtures.

## Backup workflow

Use the same API stage and Cognito pool as the phone. Update the API first. The doctor board now returns a short summary for each referral and loads the details on selection. The nurse can open history, resume visits, update consent, record follow-ups and correct answers before assessment. The doctor can compare 7-day and 30-day district reports.

- An open exam can continue through a connection loss. Saved answers and unsent typed replies use per-worker encrypted IndexedDB storage on this browser. Storage requires HTTPS or localhost and browser storage permission. The key is local to the browser profile. Use a trusted device and avoid opening the same draft in multiple tabs.
- Sign in again as the same worker to resume. The web app requires a connection for a cold start, sign-in, conversation, assessment and doctor actions. Local drafts do not transfer between devices. Check the warning strip if storage fails. Clearing browser data removes unsent work.
- On review, check each changed value against the server. Choose which value to keep for conflicting fields. A completed server visit cannot be overwritten. Discarding a local copy never deletes the server visit.
- Both clients sign out after five minutes idle or one minute away. Browser voice support depends on the installed language packs. Voice settings default to on-device recognition and playback. Turn on Gnani Prisma for speech recognition and Amazon Polly for playback independently. The browser remembers both switches. With Gnani off, the browser never uploads microphone recordings. Typing always remains an option.
- If the referral destination is unresolved, the result and handover explain that no referral was sent. The district report separates these visits from arrivals awaiting confirmation.

For a synthetic check, sign in as Sunita, open Diya, type a Hindi reply, switch to a different tab for a minute and sign in again. Resume the draft, clear or send the reply, start the exam and disconnect. Record a measurement and a negative finding. Restore connectivity, review, submit and confirm the result. Open the same referral as Dr Mehta, record arrival, and refresh district totals.
