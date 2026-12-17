# Saans Check web app

React + TypeScript + Vite. Built from the 13-screen prototype in `ui/*.dc.html` (kept out of git; same look,
strings and layout). Talks to the backend in `backend/` (contract: `docs/API.md`).

```bash
cd backend && PORT=8000 .venv/bin/python -m saans.api.local   # local API with demo data (in-memory)
cd frontend && npm install && npm run dev                       # http://localhost:5173
npm test        # vitest
npm run build   # typecheck + production build
```

Demo sign-in: **Sister Sunita (ANM)** for the visit flow, **Dr Mehta (MO)** for the PHC board. Demo mother's
phone: **9833333333** (children Aarav and Diya).

## Shared code (the shell): use it, don't fork it

| File | What |
|---|---|
| `src/api/client.ts` | `api.*` for every route; throws `ApiError` (`.status`, `.code`, `.missing`) |
| `src/api/types.ts` | Types of the backend's JSON. Real responses in `src/api/fixtures/*.json` |
| `src/i18n.tsx` | `useT(S)` with per-screen `S = { hi: {...}, en: {...} }`, `useLang()`, `fmt()` |
| `src/labels.ts` | Hindi/English names for every protocol fact (`FACTS`), `findingFor()`, `CLASS_INFO` colours |
| `src/components/Layout.tsx` | Top bar + content column + safety banner; `aside` prop for the Didi panel; `ErrorBox` |
| `src/components/Didi.tsx` | Saans Didi panel; speaks Polly audio from a URL, else the browser's Hindi voice; `useSpeech()` |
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
