# saans-datagen

Synthetic-data pipeline for **Saans Check** (WeMakeDevs x AWS Winter Hacks). It produces SFT data for
MedGemma's two text jobs:

- **T1 extract**: a mother's Hindi/Hinglish complaint (as Amazon Transcribe hi-IN would write it) -> JSON of 10 sign labels.
- **T2 slip**: confirmed findings + rules output + history -> `{nurse_explanation, mo_note, family_hi}`.

The deterministic rules engine (`rules/`) is the only thing that decides the class. It is the same code the app will
run in production, and it labels every sampled case here. The LLMs only write words.

## What it does

```
sample ──> gen-complaints ──> gen-slips ──> judge ──> filter ──> split ──> export
 cases      Bedrock models      Bedrock       other-     rules +    by          chat JSONL
 (rules-    voice cases         models        family     dedupe     generator   + dataset card
 labelled)  (train/test)        write slips   judge                 role
```

1. **sample**: seeded, stratified cases (about equal across 5 classes, 3% out of scope, 30% boundary cases such as 49/50 at
   11 months, 39/40 at 12 months, 59/60 at 1 month, SpO2 92/93, cough 13/14 days, age 59/60). Each case is labelled by
   `rules.classify` and is assigned to a **train** or **test** pool up front.
2. **gen-complaints / gen-slips**: train generators only voice train-pool cases; the test generator only voices test-pool
   cases. So no `case_id` can cross splits.
3. **judge**: for every generated row a judge from a *different model family* is picked (complaints are re-extracted blind from
   the complaint alone; slips are scored 1-5 on four rubric items).
4. **filter**: JSON/schema, script check, jargon leakage, danger-label agreement, class phrase match, Hindi line rules,
   dose/drug regex, optional Bedrock Guardrail, judge threshold, then char-5-gram MinHash near-duplicate removal. Every drop
   records its reasons.
5. **split / export**: train + 5% val (carved out by case, stratified by class) from train generators; `test_synthetic` from
   the test generator. SFT examples use the exact inference prompts in `datagen/prompts/inference.py`.

## Setup

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q                      # 144 tests, all offline
ruff check .
```

## Run end to end in mock mode (no AWS)

```bash
python -m datagen all --mock --n-cases 200      # writes to data-mock/
python -m datagen stats --mock
```

`--mock` swaps in `MockClient`, which makes deterministic, schema-valid outputs and (6% by default, `--bad-rate`) deliberately
defective ones so you can watch the filters work. Mock output goes to `<output_dir>-mock`, never into your real `data/`.

## AWS expectations

Credentials come from the normal boto3 chain: `AWS_PROFILE` (or `aws_profile` in `config.yaml`), or
`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` / `AWS_SESSION_TOKEN`, or SSO. Region defaults to `ap-south-1`.

IAM actions needed:

| Action | Why |
|---|---|
| `bedrock:InvokeModel` | covers the `Converse` API |
| `bedrock:InvokeModelWithResponseStream` | optional (not used yet) |
| `bedrock:ApplyGuardrail` | only if a guardrail is configured |
| `bedrock:ListFoundationModels`, `bedrock:ListInferenceProfiles`, `bedrock:GetInferenceProfile` | `list-models` |

For an **inference profile** id (`in.*`, `apac.*`, `global.*`, `us.*`), `InvokeModel` must be allowed on **both** the
inference-profile ARN and the underlying foundation-model ARN(s) (cross-region profiles list several regions). Model access
must also be enabled in the Bedrock console for each model.

## Running against real Bedrock

```bash
export AWS_PROFILE=<your-profile>
python -m datagen list-models            # find real ids, then edit config.yaml (every TODO_* id)
python -m datagen smoke                  # one tiny Converse call per configured model -> OK/FAIL + latency
# pilot: 20 rows per generator, separate output dir
python -m datagen all --n-cases 40 --max-rows-per-generator 20 --out data/pilot
python -m datagen stats --out data/pilot
#   read data/pilot/raw/complaints.jsonl, data/pilot/raw/slips.jsonl and data/pilot/filtered/dropped.jsonl by eye
# full run (resumable: rerun the same command after any interruption)
python -m datagen all
python -m datagen stats
```

Individual steps (`sample`, `gen-complaints`, `gen-slips`, `judge`, `filter`, `split`, `export`) can be run one by one.
Real mode refuses to start while any model id still starts with `TODO`.

## Files

```
rules/engine.py            production rules engine (classify, apply_history_caution), 100% covered
datagen/sampler.py         seeded stratified case sampler + extraction labels
datagen/prompts/           complaint.py, slip.py, judge.py (versioned), inference.py (app-facing builders)
datagen/bedrock.py         LLMClient protocol, BedrockConverseClient, MockClient, list_models
datagen/mock.py            deterministic mock "LLM" used by MockClient
datagen/filters.py         all quality filters + drop reasons
datagen/split.py           split by generator role, integrity assertions
datagen/export.py          SFT chat JSONL + dataset_card.md
datagen/run.py             CLI and orchestration
config.yaml                generators, judges, counts, budget, filters, guardrail
eval/cases.template.jsonl  schema example for the team's 60 hand-written cases
data/                      raw/ (cases, complaints, slips, judgments, errors), filtered/, final/
tests/
```

Output (`data/final/`): `train.jsonl`, `val.jsonl`, `test_synthetic.jsonl`, `dataset_card.md`. Each line:
`{"messages": [system, user, assistant], "task": "extract"|"slip", "meta": {...}}`. The `system` role is accepted by the
Gemma/MedGemma chat template (it is folded into the first user turn).

Every generated row stores: id, case_id, task, generator {name, family, model_id, role}, prompt_version, style,
temperature, seed, timestamp, input/output tokens, latency, raw text.

## Using the same prompts in the app

```python
from datagen.prompts.inference import build_extract_messages, build_slip_messages
```

Training and serving must use these builders; if you change them, bump `INFERENCE_PROMPT_VERSION` and regenerate the export.

## Budget guard

`budget.max_total_tokens` caps input+output tokens across generation and judging (counted from the JSONL files, so it
survives restarts). When reached, in-flight calls finish and the rest are skipped; raise the cap and rerun to continue.
Failed calls (after retries with exponential backoff and jitter on throttling / unavailable / timeout) go to
`raw/errors.jsonl` and are retried on the next run.

## Known limits

Synthetic data only, not clinically validated. Judge agreement favours easy phrasing. The `eval/` set must be hand-written and
is the only trustworthy measure. The `--mock` data is plumbing, not training data.
