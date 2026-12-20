# Saans Check local regression report

The 60 synthetic cases use a fake model, structured intake and a simulated worker. They do not measure live MedGemma, Android speech or clinical performance. The structured intake guard now checks every caregiver sign in the question bank. On these development cases, recall for positive danger signs increased from 15/25 to 25/25. Unclear answers still need the worker, including many cough durations and feeding answers. These cases informed development and are not an independent validation set.

- model: `fake-medgemma`  |  cases dir: `backend/eval/cases`  |  run: 2026-12-19 12:58:36Z
- counted cases: **60**  |  example cases (reported separately): 6
- 'got' is the rules class: the assessment agent can only escalate, never lower it.
- The simulated worker confirms only chips that match the expected chips; facts not suggested are answered from the case (unlisted signs = NO).

## Missed referrals: 0  (PASS)

## Classes

- over-referrals (expected no referral, got one): 0
- exact class accuracy: 60/60 (100%)

Confusion (rows = expected, columns = got):

| expected \ got | REFER_URGENT | REFER_NOW | TREAT | HOME_CARE | REFER_EVAL | OUT_OF_SCOPE |
|---|---|---|---|---|---|---|
| REFER_URGENT | 8 | 0 | 0 | 0 | 0 | 0 |
| REFER_NOW | 0 | 22 | 0 | 0 | 0 | 0 |
| TREAT | 0 | 0 | 13 | 0 | 0 | 0 |
| HOME_CARE | 0 | 0 | 0 | 10 | 0 | 0 |
| REFER_EVAL | 0 | 0 | 0 | 0 | 4 | 0 |
| OUT_OF_SCOPE | 0 | 0 | 0 | 0 | 0 | 3 |

## Chips from the mother's words (60 cases with expected chips)

| label | TP | FP | FN | precision | recall |
|---|---|---|---|---|---|
| cough_days | 24 | 0 | 18 | 100% | 57% |
| danger_signs.cannot_drink_or_feed | 4 | 0 | 10 | 100% | 29% |
| danger_signs.convulsions | 9 | 0 | 0 | 100% | 100% |
| danger_signs.lethargic_or_unconscious | 2 | 0 | 0 | 100% | 100% |
| danger_signs.stridor_when_calm | 2 | 0 | 0 | 100% | 100% |
| danger_signs.vomits_everything | 6 | 0 | 1 | 100% | 86% |
| infant_signs.abnormal_temperature | 2 | 0 | 0 | 100% | 100% |
| infant_signs.reduced_movement | 2 | 0 | 2 | 100% | 50% |
| red_flags.cold_hands_and_feet | 2 | 0 | 1 | 100% | 67% |
| red_flags.cyanosis | 3 | 0 | 0 | 100% | 100% |
| red_flags.gasping_or_irregular_breathing | 3 | 0 | 1 | 100% | 75% |

**Danger-sign chip recall**: 25/25 (100%)

## Escalations

- expected escalations raised: 31/31; raised but not expected (cases that listed escalations): 0
- all raised: {'INCONSISTENT_ANSWERS': 3, 'RECHECK_SPO2': 7, 'RECHECK_BREATH_COUNT': 15, 'DISCUSS_WITH_MO': 4, 'HISTORY_RISK': 2}

## Gates: model output used vs template fallback

- model slip used: 57  |  template fallback: 3
  - 3 x out of scope (no slip is written)

## Latency (ms)

| call | n | p50 | p95 | max |
|---|---|---|---|---|
| model: assessment_slip | 57 | 0 | 0 | 0 |
| model: intake_extract | 66 | 0 | 0 | 0 |
| request: assessment | 60 | 1 | 1 | 2 |
| request: intake_turn | 126 | 0 | 0 | 3 |

No request exceeded API Gateway's 30 s limit (a request = one intake turn, or the whole assessment).


---

## Example cases (harness check, NOT in the headline)

### Missed referrals: 0  (PASS)

### Classes

- over-referrals (expected no referral, got one): 0
- exact class accuracy: 6/6 (100%)

Confusion (rows = expected, columns = got):

| expected \ got | REFER_NOW | TREAT | HOME_CARE | REFER_EVAL |
|---|---|---|---|---|
| REFER_NOW | 2 | 0 | 0 | 0 |
| TREAT | 0 | 1 | 0 | 0 |
| HOME_CARE | 0 | 0 | 2 | 0 |
| REFER_EVAL | 0 | 0 | 0 | 1 |

### Chips from the mother's words (6 cases with expected chips)

| label | TP | FP | FN | precision | recall |
|---|---|---|---|---|---|
| cough_days | 6 | 0 | 0 | 100% | 100% |
| danger_signs.cannot_drink_or_feed | 1 | 0 | 0 | 100% | 100% |
| danger_signs.convulsions | 2 | 0 | 0 | 100% | 100% |

**Danger-sign chip recall**: 1/1 (100%)

### Escalations

- expected escalations raised: 0/0; raised but not expected (cases that listed escalations): 0
- all raised: {'RECHECK_BREATH_COUNT': 2}

### Gates: model output used vs template fallback

- model slip used: 6  |  template fallback: 0

### Latency (ms)

| call | n | p50 | p95 | max |
|---|---|---|---|---|
| model: assessment_slip | 6 | 0 | 0 | 0 |
| model: intake_extract | 6 | 0 | 0 | 0 |
| request: assessment | 6 | 1 | 1 | 1 |
| request: intake_turn | 12 | 0 | 1 | 1 |

No request exceeded API Gateway's 30 s limit (a request = one intake turn, or the whole assessment).
