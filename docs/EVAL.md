# Running the evaluation

The benchmark lives in `backend/eval/`. It runs the real intake and assessment agents on hand-written cases
and reports missed referrals first (target: 0).

**Write cases.** One YAML per case in `backend/eval/cases/`; field reference and a filled example in
`backend/eval/README.md`. Signs you do not list are answered NO. Cases marked `example: true` are harness
checks and stay out of the headline numbers.

**Run** (from `backend/`):

```bash
python -m eval.run --model fake                       # deterministic fake model, no AWS, fine for CI
python -m eval.run --model endpoint --endpoint NAME   # real SageMaker MedGemma endpoint
# options: --cases DIR  --out DIR (default backend/eval/out)  --include-examples
```

The endpoint mode only calls `invoke_endpoint`. It never starts or stops an endpoint, and exits with a clear
message if the endpoint is not answering. Start it yourself first.

**Output.** A summary table on screen plus `out/report.md` and `out/results.jsonl` (one JSON line per case):
missed referrals (listed per case), over-referrals, exact accuracy and confusion matrix, chip precision and
recall per label, danger-sign chip recall, escalations raised vs expected, model output vs template fallback
(with reasons), p50/p95 latency per call type and any request over API Gateway's 30 s limit.

**Exit code.** 1 if any counted case missed a referral, 2 if a case crashed or could not be loaded, else 0.
