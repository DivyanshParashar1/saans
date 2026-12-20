# Voice mode: Saans Didi as a talking agent

Updated 20 December 2026.

## Decisions

- **Talking agent.** The chat provider proposes structured notes and writes conversational questions.
  Code validates notes against the latest transcript and renders each confirmation from one typed value.
- **MedGemma review.** The model trained on 1,500 cases receives the measured and confirmed facts without the protocol result or conversation. The server checks its predicted class, evidence and recheck codes. It flags disagreement for the worker.
- **The rules engine still decides** refer / treat / home care. Nothing the talking agent or MedGemma says can
  change or lower the class.
- **Code owns the facts.** The talking agent proposes a finding through a tool; it becomes a finding only after
  a fully played read-back receives a clear yes on the next turn or the nurse explicitly accepts it. Code builds MedGemma's JSON from stored findings only.
- **Language:** English by default, Hindi by switch, one language at a time (no Hinglish yet). The language is
  stored on the visit and drives speech-to-text, the chat replies and the voice.
- **Native by default.** Both clients save recognition and playback independently in Voice settings. A previously enabled combined cloud setting enables both choices until the user changes them.
- **Recognition.** The Gnani switch sends 16 kHz mono WAV clips up to 30 seconds to the authenticated `/visits/{visitId}/talk/voice` route for transcription. A missing key or speech failure leaves the visit unchanged. Typed input remains available.
- **Playback.** The Amazon Polly switch enables Kajal in Indian English or Hindi. Recorded replies can use the phone voice, and text or locally recognized speech can use Polly. Replays and family readouts use `/voice/polly` when Polly is selected.
- **Turn-taking in the browser:** voice-activity detection (Silero VAD) ends a turn after a pause; if the mother
  speaks while Didi talks, playback stops at once (barge-in) and the server is told how much was heard.

## The conversation turn: `POST /visits/{visitId}/talk`

Request (JSON, all fields optional):

```json
{
  "text": "typed words (instead of audio)",
  "audioBase64": "16 kHz mono 16-bit WAV, max 30 s",
  "language": "en | hi (switches the visit's language from this turn on)",
  "interrupted": {"eventId": "<Didi's last TURN event id>", "playedChars": 42}
}
```

In native mode both clients send `replyAudio: false`. After completed playback in the foreground,
send `heardEventId` with the next spoken answer. An interruption overrides this acknowledgement.
A missing, stale or wrong-language acknowledgement leaves the suggestion pending.

No `text` and no `audioBase64` starts the conversation (Didi's opening) or, if already started, repeats
nothing and returns the current state.

Response (200):

```json
{
  "visit": { ... the visit, as other routes return it ... },
  "language": "en",
  "transcript": "what was heard, or null",
  "heard": true,
  "reply": {"eventId": "01...", "text": "The child has had a cough for 4 days. Is that right?"},
  "replyAudioBase64": "<mp3>",            // null when the voice is off or failed: the app shows text only
  "understood": [
    {"fact": "cough_days", "value": 4, "quote": "four days", "status": "PENDING" | "CONFIRMED" | "DENIED",
     "eventId": "01..."}
  ],
  "missing": ["danger_signs.convulsions", "..."],   // askable facts still unknown
  "done": false,                                    // true: Didi has finished; visit moved to EXAM
  "timings": {"sttMs": 520, "chatMs": 900, "ttsMs": 850, "totalMs": 2400},
  "error": null | "speech_unavailable" | "chat_unavailable"
}
```

- `speech_unavailable`: transcription failed; nothing else changed; the app asks the mother to repeat or type.
- `chat_unavailable`: the chat model failed twice; the reply is the next question-bank question
  (`saans.agents.questions`), so the visit never stalls.
- Visit must be in `INTAKE` (same check as today's intake). Only the visit's own worker can call it.
- The existing `/intake` and `/intake/audio` routes stay working (old screen, tests) but the app moves to `/talk`.

## The talking agent (backend, `saans/agents/talk.py`)

Each turn:

1. If `interrupted` is given, remember that only the first `playedChars` of that Didi turn were heard
   (stored in `visit.intake`; used when rebuilding history: "…" after the cut).
2. Record the mother's turn (TurnEvent, speaker CAREGIVER; text in `text_en` or `text_hi` by language).
3. Build the system prompt from code state: role and rules; language; mother's and child's names and age;
   the child's history summary; askable facts still unknown; facts PENDING read-back; facts CONFIRMED.
4. Rebuild the chat history from TURN events only (text, not tool calls).
5. Accept note proposals only on the first model response to a substantive caregiver turn. The evidence
   check requires a contiguous transcript span supporting the value, including negation or duration.
   Wording retries cannot propose notes. When notes are pending, discard model wording and read one
   validated fact at a time. Bind that reply to the suggestion ID and fact in the stored turn.
6. Gate the reply (below). Record it (TurnEvent, speaker AGENT). Synthesize it with Polly.

Tools (the model's only way to touch state):

| Tool | Arguments | Code does |
|---|---|---|
| `note_finding` | `fact` (enum of askable facts), `value` (bool, or int days for `cough_days`), `quote` | Creates a SuggestionEvent, status SUGGESTED (PENDING). The reply must read it back. |
| `finish_conversation` | none | Accepted only when no askable fact is missing and nothing is PENDING; then Didi says goodbye, the visit moves to EXAM, `done: true`. |

Rules the code enforces regardless of the model:

- Only the server settles a voice confirmation. It matches the immediately preceding turn, exact rendered
  statement, original evidence, pending suggestion and a clear whole-answer yes or no. A denial dismisses
  that suggestion and leaves the fact unanswered. The nurse can also decide individual suggestions manually.
- Measurements (breath rate, SpO2, temperature, weight, chest indrawing, malnutrition) are never askable.
- Danger signs need an explicit confirmed yes or no; unanswered is never "no" (`MissingFindings` stays).
- At most ~12 mother turns; after that Didi hands over to the nurse with the remaining questions listed on
  Review (`done: true`).

**Reply gate** (`check_reply`): strip markdown, newlines and bracketed asides; at most 2 sentences (otherwise
keep the first sentence and the last question); at most one question; no disease names, no severity talk
("serious", "worried", "dangerous", Hindi equivalents), no medicine or remedy words unless refusing; reply in
the visit language (Devanagari share for Hindi, Latin for English). On failure: one retry with the problem
named; then the question-bank question for the next missing fact. Every gate decision is logged in the
AGENT_RUN event.

## Assessment through the talking agent (`run_assessment`)

When the nurse taps Check (route unchanged: `POST /visits/{id}/assess`):

1. Rules engine → class and fired rules (unchanged; refuses on missing findings).
2. **MedGemma tool** (`saans/agents/clinical.py`): input JSON built by code
   `{age_months, sex, findings: {name: {value, source}}, history: [...], rules: {class, fired: [...]}}`;
   output JSON `{probable_condition, reasoning, precautions: [...]}`. Checked: valid JSON, no medicine or dose
   words, and `consistent_with_rules` = false when the opinion plays down a refer class (e.g. "common cold"
   for REFER_NOW). Missing endpoint or any failure → opinion is null; assessment continues.
3. Qwen3 235B writes the nurse explanation, doctor note and Hindi instructions from confirmed
   findings, history and rules. MedGemma's opinion stays separate. The server validates the JSON,
   checks measurements and class consistency, and verifies each chosen care line against the Hindi
   options for that age and class. The hosted API requires Bedrock guardrail approval before release.
   Failure keeps the protocol result and clears any slip, family audio and page links. An open
   assessment can request another generation through the slip endpoint.
4. New `Assessment` fields: `clinical_opinion` (`probable_condition`, `reasoning`, `precautions`,
   `consistent_with_rules`, `model_id`, `latency_ms`) or null, and `writer_model_id`.
5. The Result screen shows the opinion in a box labelled "MedGemma's view (advisory — the protocol decides)".
   Family lines stay Hindi as today.

## Screen: Talk to Didi (replaces Speak)

- One tap "Start" (browsers need a tap for mic and sound). Then hands-free.
- Large Didi circle showing listening / thinking / speaking; live captions of both sides; the
  "What Didi understood" list (PENDING shown as "checking…", CONFIRMED with a tick and the quote).
- Language switch EN / हिं (sends `language` on the next turn).
- Buttons: pause / resume, type instead, end conversation (go to exam; remaining questions show on Review).
- Barge-in: VAD speech start while Didi's audio plays → stop audio immediately, compute `playedChars`
  from playback progress, send as `interrupted` with the next turn.
- Mic constraints: echo cancellation, noise suppression and auto gain ON.
- No confirm buttons. Review shows "What Didi understood" (confirmed findings with quotes) above the existing
  findings, editable as today.

## Out of scope for phase 1

Hinglish; streaming tokens into streaming speech; WebSocket / AgentCore hosting; Nova Sonic.
