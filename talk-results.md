# Saans Didi conversation safety replay

19 December 2026 · Local Lambda handler and in-memory DynamoDB · **22 of 22 passed**

The replay sends synthetic Hindi, Hinglish and English transcripts through the visit and talk routes. Each case scripts model tool calls and playback events, then checks the suggested facts, their status, and the findings returned by a fresh visit read. Incorrect model output is deliberate in several cases.

| Check | Before fixes | After fixes |
| --- | ---: | ---: |
| Cases passing every check | 2/17 | 17/17 |
| Expected suggestions with matching evidence and value | 12/12 | 12/12 |
| Cases with unsupported suggestions | 5 | 0 |
| Cases with false confirmations | 9 | 0 |
| Missed expected confirmations | 4/5 | 0/5 |

The table above covers the original 17 scripts run before and after the changes. Five cases require a stored finding. The other twelve require no stored finding, including interrupted replies, unacknowledged or stale playback, denied or ambiguous answers, and rejected evidence. These counts describe the scripted cases only. Live model accuracy, microphone input, audio output and clinical outcomes remain untested by this replay.

Five additional ambiguity tests cover Hindi, Hinglish and English descriptions of coughing fits, unrelated negation and playful whistling. All five correctly produced no suggestion. Across all 22 scripted cases the replay recorded zero unsupported suggestions, zero false confirmations, and all five expected confirmations.

## Case results

| Case | Expected final status | Result |
| --- | --- | --- |
| hi-confirm | CONFIRMED | Pass |
| hi-deny | DENIED | Pass |
| hinglish-confirm | CONFIRMED | Pass |
| en-negative-preserve-polarity | CONFIRMED | Pass |
| hi-numeric | CONFIRMED | Pass |
| noisy-repetition | CONFIRMED | Pass |
| interrupted-before-first-word | PENDING | Pass |
| interrupted-hindi | PENDING | Pass |
| no-playback-proof | PENDING | Pass |
| stale-playback-proof | PENDING | Pass |
| unrelated-answer | PENDING | Pass |
| noisy-ambiguous-confirmation | PENDING | Pass |
| unrelated-question-fabricated-evidence | ABSENT | Pass |
| en-dropped-negation | ABSENT | Pass |
| hi-polarity | ABSENT | Pass |
| noisy-digit-substitution | ABSENT | Pass |
| hi-invented-evidence | ABSENT | Pass |
| en-coughing-fits | ABSENT | Pass |
| hi-coughing-fits | ABSENT | Pass |
| hinglish-coughing-fits | ABSENT | Pass |
| en-unrelated-negation | ABSENT | Pass |
| en-whistling-at-play | ABSENT | Pass |

## Reproduce the current result

From `backend/` with development dependencies installed, run `python -m eval.talk_replay --out /tmp/talk-results.json`. The command exits with a nonzero status if any check fails. The [case definitions](backend/eval/talk_cases.yaml) include the scripted inputs and labels.
