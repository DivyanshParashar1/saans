# What the pipeline lets through (model output matrix, Dec 17, 2026)

The production configuration uses Bedrock Qwen3 235B for conversation and slip writing.
MedGemma supplies an optional advisory opinion. The offline tests exercise each output boundary
with scripted replies. Live model evaluations are separate.

## Invariants (checked on every case)

1. The class always comes from the rules engine. A model reply that names another class changes nothing.
2. The model never writes a finding. It can only propose chips (suggestions) with whitelisted labels and typed
   values. Each proposal needs explicit worker or caregiver confirmation.
3. No drug name or dose reaches the final slip.
4. Care advice is always one of the vetted Hindi lines for the class and age.
5. A failed Didi turn saves nothing. A failed slip preserves the rule result and returns an error.
   The worker can retry or continue the manual examination.

## Mobile intake

The mobile client uses the talk route. Proposed findings require a typed value and supporting
evidence from the original caregiver turn. Spoken confirmation requires the matching, uninterrupted
read-back. A rejected question or read-back gets one model retry. No fixed reply is substituted.

## Legacy extraction tests

The cases below exercise the separate extraction helper. The mobile talk route does not use it.

| Model reply | What reaches the worker |
|---|---|
| Correct JSON, or JSON inside code fences and chatter | The chips |
| Not JSON, timeout, 200 KB of junk | No model chips; the next question is asked |
| Wrong types (`"four"`, `"yes"`, `1`), cough days < 0 or > 365 | Dropped |
| Worker measurements (`fast_breathing`, `breath_rate`, `chest_indrawing`, `fever`) or injected keys (`risk_class`, `diagnosis`) | Ignored |
| **"No" for a sign she never mentioned** | **Dropped** (needs her words to say no; the question stays open) |
| "No" when she said no ("jhatke kabhi nahi aaye") | "No" chip |
| **Model misses a sign she named** ("kal raat jhatke aaye the", "होंठ नीले पड़ गए") | A pending suggestion when the full clause supports it, even with the model down |
| "Yes" against her "no" | Rejected. The worker must clarify the answer |
| Bare "नहीं" / "haan ji" | Tied to the question just asked |
| Coughing fits, खाँसी के दौरे, or whistling while playing | No convulsions or noisy-breathing suggestion from these phrases |
| Duration without supporting transcript evidence | Rejected |
| A fact already recorded | No duplicate chip |

## Assessment: the slip

A slip is published only after every check passes. When an early draft fails a family-language check,
the hosted writer can generate one replacement from the original facts if less than nine seconds have
elapsed. It discards the rejected wording and checks the new draft from scratch. A guardrail block
or provider failure stops the attempt. On failure the API keeps the protocol result,
marks the slip failed, and withholds generated text, family audio and QR links. A retry generates
a fresh slip from the saved findings. Historical template slips cannot be displayed or signed again.

| Model output | Result |
|---|---|
| Complete valid slip for an eligible class | Release after guardrail approval |
| Incomplete stream, malformed JSON, duplicate or unexpected keys | Reject |
| Wrong class, conflicting referral, missing destination or missing conditional return advice | Reject |
| Unsupported reading, swapped measurement, drug or dose | Reject |
| Unapproved, altered or duplicate care line | Reject without substituting text |
| Missing or blocked hosted guardrail | Reject before speech or QR generation |
| Child outside the protocol | Skip generation |

## Assessment: MedGemma's clinical opinion (advisory)

MedGemma gives an opinion on a JSON case built by code from stored findings (each with its source), history and
the rules result. The family writer receives recorded findings, history and the rule result. The advisory opinion is kept separate. Tests:
`backend/tests/agents/test_clinical.py`, `backend/tests/agents/test_chat_adapter.py`.

| MedGemma reply | Result |
|---|---|
| Valid JSON with the three keys | Opinion stored on the assessment and excluded from the slip prompt |
| Not JSON, missing key, wrong type, model error, endpoint not set | No opinion (`clinicalOpinion` absent); the assessment continues |
| Precaution naming a medicine or giving a dose | That precaution is dropped |
| Medicine or dose in the condition or reasoning | No opinion |
| More than 4 precautions, over-long text | Cut to 4 and shortened |
| **Plays down a referral class** ("common cold", "no pneumonia", "mild", "nothing serious", "viral upper respiratory") on REFER_URGENT, REFER_NOW or REFER_EVAL | **Kept, `consistentWithRules: false`; MO note says the protocol class stands** |
| Any opinion at all | The advisory text cannot change the protocol class, escalations or writer prompt |
| Chat model (slip writer) error, junk or unsafe slip | The slip fails. The advisory record is retained |

## Seen on the live endpoint (base MedGemma 2 E4B, Dec 17)

Missed "jhatke aaye the" (convulsions) in Hinglish → now caught by the keyword net. TREAT slip said "आपको तुरंत
डॉक्टर के पास जाना चाहिए" → now rejected (`family_overrefers`). Paraphrased care lines → now replaced with
the vetted lines. Dec 18: the gate is now per sentence (a conditional sentence no longer excuses an
unconditional one beside it) and also catches "डॉक्टर के पास जाना" and "जल्दी"; the slip prompt
(`inference-v3`) states per class what the family may and must not be told (`FAMILY_GUIDE`).
