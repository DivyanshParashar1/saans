"""``python -m eval.run [--model fake|endpoint] [--endpoint NAME] [--cases DIR] [--out DIR]`` (from backend/).

Never starts or stops an endpoint; with ``--model endpoint`` it only calls ``invoke_endpoint`` and fails
clearly if the endpoint is not reachable.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from eval.cases import DEFAULT_CASES_DIR, CaseError, load_cases
from eval.report import exit_code, render_console, render_markdown, summarise
from eval.simulate import simulate
from saans.llm.fake import FakeModelClient

DEFAULT_OUT = Path(__file__).with_name("out")


def make_model(kind: str, endpoint: str | None):
    if kind == "fake":
        return FakeModelClient()
    name = endpoint or os.environ.get("MEDGEMMA_ENDPOINT")
    if not name:
        raise SystemExit("--model endpoint needs --endpoint NAME (or MEDGEMMA_ENDPOINT in the environment)")
    from saans.llm.sagemaker import SageMakerChatClient

    client = SageMakerChatClient(name, region=os.environ.get("AWS_REGION", "ap-southeast-2"), retries=0)
    try:  # one tiny call so a stopped or missing endpoint fails here, clearly, not as 60 template fallbacks
        client.generate("Reply with the word ok.", [{"role": "user", "content": "ok?"}], max_tokens=4)
    except Exception as e:
        raise SystemExit(
            f"endpoint {name!r} is not answering ({type(e).__name__}: {e}).\n"
            "The harness never starts endpoints. Start it yourself, wait for InService, and re-run."
        ) from e
    return client


def run(args: argparse.Namespace) -> int:
    try:
        cases = load_cases(args.cases)
    except CaseError as e:
        print(f"case error: {e}", file=sys.stderr)
        return 2
    if not cases:
        print(f"no cases found in {args.cases}", file=sys.stderr)
        return 2
    model = make_model(args.model, args.endpoint)
    started = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%SZ")
    results = []
    for i, case in enumerate(cases, start=1):
        r = simulate(case, model)
        results.append(r)
        print(f"[{i}/{len(cases)}] {case.id}: expected {r['expected_class'] or 'referral'} got {r['got_class']}",
              file=sys.stderr)  # fmt: skip
    if args.include_examples:
        counted, examples = results, []
    else:
        counted = [r for r in results if not r["example"]]
        examples = [r for r in results if r["example"]]
    head = summarise(counted)
    ex = summarise(examples) if examples else None
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    meta = {"model_id": model.model_id, "cases_dir": str(args.cases), "started": started}
    (out / "report.md").write_text(render_markdown(head, ex, meta), encoding="utf-8")
    with (out / "results.jsonl").open("w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    print(render_console(head, ex))
    print(f"\nwrote {out / 'report.md'} and {out / 'results.jsonl'}")
    return exit_code(head)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m eval.run", description=__doc__)
    p.add_argument("--model", choices=["fake", "endpoint"], default="fake")
    p.add_argument("--endpoint", help="SageMaker endpoint name (with --model endpoint)")
    p.add_argument("--cases", default=str(DEFAULT_CASES_DIR), help="directory (or one file) of case YAML")
    p.add_argument("--out", default=str(DEFAULT_OUT), help="where report.md and results.jsonl go")
    p.add_argument("--include-examples", action="store_true", help="count example cases in the headline")
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
