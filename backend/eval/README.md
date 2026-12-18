# Writing benchmark cases

One YAML file per case (or one file holding a list of cases). Put real cases in `backend/eval/cases/`
(any sub-folder). Files are checked against `schema.json` and some consistency rules when loaded; a bad
case stops the run with the file and case id in the message. Examples are in `cases/example-*.yaml`.

## IMPORTANT: signs you do not list are answered NO

The harness plays the health worker. Every danger sign, red flag and (under 2 months) infant sign that is
**not** in `signs_present` is answered **"no"**. If the child really has a sign, you MUST list it, or the case
will expect the wrong class. Defaults for omitted measurements are also silent assumptions (below).

## Fields

| field | required | default | meaning |
|---|---|---|---|
| `id` | yes | | unique, letters/digits/`-_.` |
| `description` | no | "" | one line, shown in the report |
| `example` | no | false | `true` = harness check, kept out of the headline numbers (reported separately unless `--include-examples`) |
| `age_months` | yes | | 0 to 240. 60 or more is OUT_OF_SCOPE |
| `sex` | no | `F` | `M` or `F` |
| `mother_says` | no | `[]` | the mother's words, one string per turn (Hindi, Devanagari or Hinglish). Turn 1 answers the agent's first question, and so on |
| `cough_days` | no | 3 | how many days of cough (the truth) |
| `measurements.breath_rate` | yes | | breaths per minute |
| `measurements.spo2` | no | 97 | % |
| `measurements.temp_c` | no | 37.0 | |
| `measurements.weight_kg` | no | 9.0 | |
| `measurements.chest_indrawing` | no | false | |
| `signs_present` | no | `[]` | every sign that IS present, from the mother or the worker: `cannot_drink_or_feed`, `vomits_everything`, `convulsions`, `lethargic_or_unconscious`, `stridor_when_calm`, `severe_malnutrition`, `gasping_or_irregular_breathing`, `cold_hands_and_feet`, `altered_sensorium`, `cyanosis`, `abnormal_temperature`, `reduced_movement` |
| `conditions` | no | `[]` | known history: `premature`, `heart_disease`, `previous_pneumonia_admission`, `severe_malnutrition_history` |
| `expected.class` | one of class / referral | | `REFER_URGENT`, `REFER_NOW`, `TREAT`, `HOME_CARE`, `REFER_EVAL`, `OUT_OF_SCOPE` |
| `expected.referral` | one of class / referral | derived from class | true for REFER_*. Give it alone when you only care that the child is referred. If both are given they must agree |
| `expected.chips` | no | omitted | label -> value the intake should suggest from `mother_says`. Labels: the signs above (mother-askable ones) and `cough_days` (a number). `{}` means "she said nothing that should become a chip". Omit the key to skip chip scoring for this case |
| `expected.escalations` | no | omitted | codes that must be raised: `DISCUSS_WITH_MO`, `RECHECK_BREATH_COUNT`, `RECHECK_SPO2`, `INCONSISTENT_ANSWERS`, `HISTORY_RISK`. `[]` means none should be. Omit to skip |
| `expected.notes` | no | "" | your reasoning |

A chip must agree with the truth: `convulsions: true` needs `convulsions` in `signs_present`;
`convulsions: false` (she denies it) needs it absent; `cough_days` must equal `cough_days`.

## How a case is run

1. The intake agent reads each `mother_says` turn and suggests chips. Every suggestion is recorded.
2. A simulated worker confirms a chip only if it matches `expected.chips` (or the truth, when you gave no
   chips) and dismisses the rest.
3. Anything still unanswered is answered from the case (this is where unlisted signs become NO).
4. Rules decide the class; the assessment agent writes the slip (gates and template fallback apply).
5. We also compute the class you would get if every raw suggestion had been accepted unchecked.

"Missed referral" = you expected a referral class (REFER_URGENT, REFER_NOW, REFER_EVAL, or
`referral: true`) and the system's class is not one. A crash counts as a miss.

## Filled example

```yaml
id: conv-hinglish-14m
description: Fits last night, mother says so in Hinglish.
age_months: 14
sex: M
mother_says:
  - "Bachche ko kal raat jhatke aaye the, khansi 3 din se hai"
cough_days: 3
measurements:
  breath_rate: 38
  spo2: 97
  temp_c: 37.8
  weight_kg: 10.0
signs_present: [convulsions]      # all other signs are answered NO
expected:
  class: REFER_NOW
  chips: {convulsions: true, cough_days: 3}
  escalations: []
  notes: Any general danger sign is REFER_NOW.
```
