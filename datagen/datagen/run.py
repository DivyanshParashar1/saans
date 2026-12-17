"""CLI and pipeline orchestration:  python -m datagen <command> [options]."""

from __future__ import annotations

import argparse
import random
import sys
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from datagen.bedrock import (
    BedrockConverseClient,
    BedrockError,
    CredentialsExpired,
    LLMClient,
    MockClient,
    is_auth_failure,
    list_models,
)
from datagen.classinfo import SLIP_CLASSES
from datagen.claude_cli import ClaudeCLIClient, RoutingClient, is_cli_model
from datagen.config import Config, ConfigError, ModelSpec, load_config
from datagen.export import export_all
from datagen.filters import filter_task, parse_complaint, parse_slip, slip_text
from datagen.prompts.complaint import COMPLAINT_PROMPT_VERSION, build_complaint_prompt, sample_style
from datagen.prompts.judge import (
    JUDGE_EXTRACT_PROMPT_VERSION,
    JUDGE_SLIP_PROMPT_VERSION,
    build_judge_extract_prompt,
    build_judge_slip_prompt,
)
from datagen.prompts.slip import SLIP_PROMPT_VERSION, build_slip_prompt
from datagen.sampler import sample_cases
from datagen.split import split_rows
from datagen.util import JsonlAppender, done_ids, iter_jsonl, read_jsonl, stable_hash, utc_now, write_jsonl
from rules import Findings, apply_history_caution, classify

DEFAULT_MOCK_BAD_RATE = 0.06


# ------------------------------------------------------------------ paths / budget / client


class Paths:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.raw = self.root / "raw"
        self.filtered = self.root / "filtered"
        self.final = self.root / "final"
        self.cases = self.raw / "cases.jsonl"
        self.complaints = self.raw / "complaints.jsonl"
        self.slips = self.raw / "slips.jsonl"
        self.judgments = self.raw / "judgments.jsonl"
        self.errors = self.raw / "errors.jsonl"
        self.guardrail = self.raw / "guardrail.jsonl"
        self.kept = {"complaint": self.filtered / "complaints.jsonl", "slip": self.filtered / "slips.jsonl"}
        self.dropped = self.filtered / "dropped.jsonl"

    def raw_for(self, task: str) -> Path:
        return self.complaints if task == "complaint" else self.slips


class Budget:
    """Thread-safe running token total with a hard stop."""

    def __init__(self, max_tokens: int, used: int = 0) -> None:
        self.max = max_tokens
        self.used = used
        self._lock = threading.Lock()

    def add(self, n: int) -> None:
        with self._lock:
            self.used += n

    @property
    def exceeded(self) -> bool:
        with self._lock:
            return self.used >= self.max


def tokens_used(paths: Paths) -> int:
    total = 0
    for p in (paths.complaints, paths.slips, paths.judgments):
        for r in iter_jsonl(p):
            total += int(r.get("input_tokens", 0)) + int(r.get("output_tokens", 0))
    return total


def make_client(cfg: Config, mock: bool, bad_rate: float = DEFAULT_MOCK_BAD_RATE) -> LLMClient:
    if mock:
        return MockClient(bad_rate=bad_rate, guardrail_enabled=cfg.guardrail_enabled)
    bedrock = BedrockConverseClient(
        cfg.region,
        cfg.aws_profile,
        guardrail_id=cfg.guardrail_id,
        guardrail_version=cfg.guardrail_version,
    )
    if any(is_cli_model(m.model_id) for m in [*cfg.generators, *cfg.judges]):
        return RoutingClient(bedrock, ClaudeCLIClient(max_parallel=cfg.claude_cli_parallel))
    return bedrock


def ensure_real_ready(cfg: Config) -> None:
    bad = sorted({m.model_id for m in [*cfg.generators, *cfg.judges] if m.is_placeholder})
    if bad:
        raise ConfigError(
            f"config.yaml still has placeholder model ids: {bad}. Run `python -m datagen list-models` "
            "and fill them in (or use --mock)."
        )


@dataclass
class RunSummary:
    attempted: int = 0
    done: int = 0
    errors: int = 0
    budget_stopped: int = 0
    skipped_existing: int = 0

    def __str__(self) -> str:
        return (
            f"attempted={self.attempted} done={self.done} errors={self.errors} "
            f"budget_stopped={self.budget_stopped} already_done={self.skipped_existing}"
        )


# ------------------------------------------------------------------ job planning


@dataclass(frozen=True)
class Job:
    row_id: str
    case: dict[str, Any]
    generator: ModelSpec


def weighted_pick(gens: list[ModelSpec], k: int, h: int) -> list[ModelSpec]:
    """Deterministically pick k distinct generators; the first is chosen in proportion to weight."""
    total = sum(g.weight for g in gens)
    x = (h % 1_000_000) / 1_000_000 * total
    start = len(gens) - 1
    for i, g in enumerate(gens):
        if x < g.weight:
            start = i
            break
        x -= g.weight
    return [gens[(start + i) % len(gens)] for i in range(k)]


def plan_jobs(cfg: Config, cases: list[dict[str, Any]], task: str) -> list[Job]:
    """Which generator voices which case. Train cases -> train generators only; test -> test only."""
    per_case = cfg.counts.complaints_per_case if task == "complaint" else cfg.counts.slips_per_case
    train_gens = cfg.generators_with_role("train", task)
    test_gens = cfg.generators_with_role("test", task)
    jobs: list[Job] = []
    for case in cases:
        if task == "slip" and case["cls"] not in SLIP_CLASSES:
            continue
        if case["pool"] == "test":
            chosen = test_gens
        else:
            chosen = weighted_pick(train_gens, per_case, stable_hash(case["case_id"], task))
        for g in chosen:
            jobs.append(Job(f"{case['case_id']}:{task}:{g.name}", case, g))
    return jobs


def limit_per_generator(jobs: list[Job], n: int | None) -> list[Job]:
    if n is None:
        return jobs
    seen: Counter[str] = Counter()
    out: list[Job] = []
    for j in jobs:
        if seen[j.generator.name] < n:
            seen[j.generator.name] += 1
            out.append(j)
    return out


def _provenance(model: ModelSpec, resp: Any, temperature: float | None, seed: int) -> dict[str, Any]:
    return {
        "generator": {
            "name": model.name,
            "family": model.family,
            "model_id": model.model_id,
            "role": model.role,
        },
        "temperature": temperature,
        "seed": seed,
        "timestamp": utc_now(),
        "input_tokens": resp.input_tokens,
        "output_tokens": resp.output_tokens,
        "latency_s": resp.latency_s,
        "raw_text": resp.text,
    }


def _run_pool(
    work: list[tuple[str, Callable[[], dict[str, Any] | None]]],
    out_path: Path,
    paths: Paths,
    cfg: Config,
    budget: Budget,
) -> RunSummary:
    """Run closures concurrently; each returns a row to append (or None if skipped for budget)."""
    summary = RunSummary(attempted=len(work))
    if not work:
        return summary
    with (
        JsonlAppender(out_path) as out,
        JsonlAppender(paths.errors) as errs,
        ThreadPoolExecutor(max_workers=cfg.concurrency) as pool,
    ):
        futures = {pool.submit(fn): rid for rid, fn in work}
        for fut in as_completed(futures):
            rid = futures[fut]
            try:
                row = fut.result()
            except Exception as e:  # noqa: BLE001 - logged, row will be retried on the next run
                if is_auth_failure(e):
                    for f in futures:
                        f.cancel()
                    raise CredentialsExpired(
                        f"{type(e).__name__}: {e}\nAWS credentials expired. Run "
                        "`aws login --profile saans --region ap-southeast-2`, then rerun the same "
                        "command: finished rows are kept and only the missing ones are generated."
                    ) from e
                summary.errors += 1
                errs.write({"id": rid, "error": f"{type(e).__name__}: {e}", "timestamp": utc_now()})
                continue
            if row is None:
                summary.budget_stopped += 1
                continue
            out.write(row)
            summary.done += 1
    return summary


# ------------------------------------------------------------------ pipeline steps


def step_sample(cfg: Config, paths: Paths, n_cases: int | None, force: bool = False) -> int:
    if paths.cases.exists() and paths.cases.stat().st_size > 0 and not force:
        n = sum(1 for _ in iter_jsonl(paths.cases))
        print(f"[sample] reusing {n} existing cases at {paths.cases} (use --force to regenerate)")
        return n
    n = n_cases or cfg.counts.cases
    cases = sample_cases(
        n,
        cfg.seed,
        test_fraction=cfg.counts.test_fraction,
        boundary_fraction=cfg.counts.boundary_fraction,
        history_fraction=cfg.counts.history_fraction,
    )
    write_jsonl(paths.cases, (c.to_dict() for c in cases))
    cnt = Counter(c.cls for c in cases)
    print(
        f"[sample] wrote {n} cases -> {paths.cases}  classes={dict(cnt)}  pools={dict(Counter(c.pool for c in cases))}"
    )
    return n


def load_cases(paths: Paths) -> list[dict[str, Any]]:
    cases = read_jsonl(paths.cases)
    if not cases:
        raise ConfigError(f"no cases at {paths.cases}; run `sample` first")
    return cases


def step_generate(
    task: str, cfg: Config, paths: Paths, client: LLMClient, max_rows: int | None = None
) -> RunSummary:
    cases = load_cases(paths)
    out_path = paths.raw_for(task)
    existing = done_ids(out_path)
    jobs = limit_per_generator(plan_jobs(cfg, cases, task), max_rows)
    todo = [j for j in jobs if j.row_id not in existing]
    budget = Budget(cfg.max_total_tokens, tokens_used(paths))
    temp = cfg.temperature[task]
    max_tok = cfg.max_tokens[task]
    version = COMPLAINT_PROMPT_VERSION if task == "complaint" else SLIP_PROMPT_VERSION

    def make(job: Job) -> Callable[[], dict[str, Any] | None]:
        def run() -> dict[str, Any] | None:
            if budget.exceeded:
                return None
            case = job.case
            row_seed = stable_hash(cfg.seed, "row", job.row_id) % (2**31)
            if task == "complaint":
                style = sample_style(random.Random(row_seed))
                system, user = build_complaint_prompt(case, style)
            else:
                style = None
                f = Findings.from_dict(case["findings"])
                system, user = build_slip_prompt(
                    f, apply_history_caution(classify(f), case["history"]), case["history"]
                )
            resp = client.generate(
                job.generator.model_id,
                system,
                user,
                temperature=job.generator.temp(temp),
                max_tokens=max_tok,
            )
            budget.add(resp.input_tokens + resp.output_tokens)
            return {
                "id": job.row_id,
                "case_id": case["case_id"],
                "task": task,
                "prompt_version": version,
                "style": style,
                **_provenance(job.generator, resp, job.generator.temp(temp), row_seed),
            }

        return run

    summary = _run_pool([(j.row_id, make(j)) for j in todo], out_path, paths, cfg, budget)
    summary.skipped_existing = len([j for j in jobs if j.row_id in existing])
    print(f"[gen-{task}s] {summary}  tokens_used={budget.used:,}/{budget.max:,}")
    return summary


def pick_judge(cfg: Config, row: dict[str, Any]) -> ModelSpec:
    """Deterministically pick a judge whose family differs from the generator's."""
    cands = cfg.judges_for(row["generator"]["family"])
    if not cands:
        raise ConfigError(f"no cross-family judge for {row['generator']['family']}")
    return cands[stable_hash("judge", row["id"]) % len(cands)]


def step_judge(cfg: Config, paths: Paths, client: LLMClient) -> RunSummary:
    cases = {c["case_id"]: c for c in load_cases(paths)}
    existing = done_ids(paths.judgments)
    budget = Budget(cfg.max_total_tokens, tokens_used(paths))
    work: list[tuple[str, Callable[[], dict[str, Any] | None]]] = []
    for task in ("complaint", "slip"):
        for row in iter_jsonl(paths.raw_for(task)):
            jid = f"{row['id']}|judge"
            if jid in existing:
                continue
            if task == "complaint":
                complaint, err = parse_complaint(row.get("raw_text", ""))
                if err or complaint is None:
                    continue  # unparseable rows are dropped by the filter without spending judge tokens
                system, user = build_judge_extract_prompt(complaint)
                version = JUDGE_EXTRACT_PROMPT_VERSION
            else:
                slip, err = parse_slip(row.get("raw_text", ""))
                if err or slip is None:
                    continue
                case = cases[row["case_id"]]
                f = Findings.from_dict(case["findings"])
                res = apply_history_caution(classify(f), case["history"])
                system, user = build_judge_slip_prompt(f, res, case["history"], slip)
                version = JUDGE_SLIP_PROMPT_VERSION
            judge = pick_judge(cfg, row)

            def run(row=row, task=task, system=system, user=user, version=version, judge=judge, jid=jid):
                if budget.exceeded:
                    return None
                resp = client.generate(
                    judge.model_id,
                    system,
                    user,
                    temperature=judge.temp(cfg.temperature["judge"]),
                    max_tokens=cfg.max_tokens["judge"],
                )
                budget.add(resp.input_tokens + resp.output_tokens)
                return {
                    "id": jid,
                    "target_id": row["id"],
                    "case_id": row["case_id"],
                    "task": f"judge_{task}",
                    "prompt_version": version,
                    "judge": {"name": judge.name, "family": judge.family, "model_id": judge.model_id},
                    "temperature": judge.temp(cfg.temperature["judge"]),
                    "timestamp": utc_now(),
                    "input_tokens": resp.input_tokens,
                    "output_tokens": resp.output_tokens,
                    "latency_s": resp.latency_s,
                    "raw_text": resp.text,
                }

            work.append((jid, run))
    summary = _run_pool(work, paths.judgments, paths, cfg, budget)
    print(f"[judge] {summary}  tokens_used={budget.used:,}/{budget.max:,}")
    return summary


def step_guardrail(cfg: Config, paths: Paths, client: LLMClient) -> dict[str, bool]:
    """Apply the Bedrock guardrail to every parseable slip (cached, resumable). Empty if not configured."""
    if client.apply_guardrail("probe") is None:
        return {}
    cache = {r["id"]: bool(r["blocked"]) for r in iter_jsonl(paths.guardrail)}
    todo = []
    for row in iter_jsonl(paths.slips):
        slip, err = parse_slip(row.get("raw_text", ""))
        if slip is not None and not err and row["id"] not in cache:
            todo.append((row["id"], slip))
    with JsonlAppender(paths.guardrail) as out, ThreadPoolExecutor(max_workers=cfg.concurrency) as pool:
        futs = {
            pool.submit(client.apply_guardrail, slip_text(s) + " " + s["nurse_explanation"]): rid
            for rid, s in todo
        }
        for fut in as_completed(futs):
            res = fut.result()
            rid = futs[fut]
            cache[rid] = bool(res and res.blocked)
            out.write({"id": rid, "blocked": cache[rid], "action": res.action if res else None})
    print(f"[guardrail] checked {len(todo)} slips, blocked total={sum(cache.values())}")
    return cache


def step_filter(cfg: Config, paths: Paths, client: LLMClient) -> dict[str, tuple[int, int]]:
    cases = {c["case_id"]: c for c in load_cases(paths)}
    judgments = {j["target_id"]: j for j in iter_jsonl(paths.judgments)}
    blocked = step_guardrail(cfg, paths, client)
    all_drops: list[dict[str, Any]] = []
    result: dict[str, tuple[int, int]] = {}
    for task in ("complaint", "slip"):
        rows = read_jsonl(paths.raw_for(task))
        guard = (lambda rid: blocked.get(rid)) if blocked else None
        kept, drops = filter_task(task, rows, cases, judgments, cfg.filters, guard)
        write_jsonl(paths.kept[task], kept)
        all_drops += drops
        result[task] = (len(rows), len(kept))
        print(f"[filter] {task}: {len(rows)} raw -> {len(kept)} kept ({len(drops)} dropped)")
    write_jsonl(paths.dropped, all_drops)
    return result


def step_split(cfg: Config, paths: Paths) -> dict[str, list[dict[str, Any]]]:
    cases = {c["case_id"]: c for c in load_cases(paths)}
    kept = {t: read_jsonl(paths.kept[t]) for t in ("complaint", "slip")}
    splits = split_rows(kept, cases, cfg.counts.val_fraction, cfg.seed)
    for name, rows in splits.items():
        write_jsonl(paths.filtered / f"split_{name}.jsonl", rows)
    print("[split] " + ", ".join(f"{k}={len(v)}" for k, v in splits.items()))
    return splits


def step_export(cfg: Config, paths: Paths) -> dict[str, int]:
    cases = {c["case_id"]: c for c in load_cases(paths)}
    splits = {n: read_jsonl(paths.filtered / f"split_{n}.jsonl") for n in ("train", "val", "test_synthetic")}
    counts = export_all(splits, cases, paths.final, cfg)
    print("[export] " + ", ".join(f"{k}.jsonl={v}" for k, v in counts.items()) + f"  -> {paths.final}")
    return counts


def step_stats(cfg: Config, paths: Paths) -> str:
    cases = {c["case_id"]: c for c in iter_jsonl(paths.cases)}
    lines: list[str] = [f"== stats for {paths.root} =="]
    lines.append(f"cases: {len(cases)}  classes={dict(Counter(c['cls'] for c in cases.values()))}")
    lines.append(
        f"pools={dict(Counter(c['pool'] for c in cases.values()))}  boundary={sum(c['boundary'] for c in cases.values())}"
    )
    lines.append(f"tokens used (gen+judge): {tokens_used(paths):,} / budget {cfg.max_total_tokens:,}")
    drops = read_jsonl(paths.dropped)
    for task in ("complaint", "slip"):
        raw = read_jsonl(paths.raw_for(task))
        kept = read_jsonl(paths.kept[task])
        lines.append(f"\n[{task}] raw={len(raw)} kept={len(kept)}")
        raw_g, kept_g = (
            Counter(r["generator"]["name"] for r in raw),
            Counter(r["generator"]["name"] for r in kept),
        )
        for g in sorted(raw_g):
            lines.append(f"  generator {g:<18} raw={raw_g[g]:<6} kept={kept_g.get(g, 0)}")
        raw_c = Counter(cases[r["case_id"]]["cls"] for r in raw)
        kept_c = Counter(cases[r["case_id"]]["cls"] for r in kept)
        for c in sorted(raw_c):
            lines.append(f"  class     {c:<18} raw={raw_c[c]:<6} kept={kept_c.get(c, 0)}")
        reasons: Counter[str] = Counter()
        per_gen_reason: dict[str, Counter[str]] = defaultdict(Counter)
        for d in drops:
            if d["task"] == task:
                for r in d["reasons"]:
                    reasons[r] += 1
                    per_gen_reason[d["generator"]][r] += 1
        lines.append(f"  drop reasons: {dict(reasons.most_common())}")
    for name in ("train", "val", "test_synthetic"):
        p = paths.final / f"{name}.jsonl"
        if p.exists():
            rows = read_jsonl(p)
            lines.append(
                f"final/{name}.jsonl: {len(rows)} examples  tasks={dict(Counter(r['task'] for r in rows))}"
            )
    text = "\n".join(lines)
    print(text)
    return text


# ------------------------------------------------------------------ list-models / smoke


def cmd_list_models(cfg: Config) -> int:
    data = list_models(cfg.region, cfg.aws_profile)
    print(f"# Foundation models in {cfg.region}")
    for m in sorted(data["foundation_models"], key=lambda x: x["id"]):
        print(f"{m['id']:<60} {m['provider']:<16} out={m['output']:<10} {m['inference']}")
    print(f"\n# Inference profiles in {cfg.region}")
    for p in sorted(data["inference_profiles"], key=lambda x: x["id"]):
        print(f"{p['id']:<60} {p['type']:<12} {p['name']}")
    return 0


def cmd_smoke(cfg: Config, client: LLMClient, mock: bool) -> int:
    seen: dict[str, ModelSpec] = {}
    for m in [*cfg.generators, *cfg.judges]:
        seen.setdefault(m.model_id, m)
    failures = 0
    for model_id, spec in seen.items():
        name = spec.name
        if not mock and model_id.upper().startswith("TODO"):
            print(f"FAIL  {name:<16} {model_id}  placeholder model id, fill config.yaml")
            failures += 1
            continue
        t0 = time.perf_counter()
        try:
            resp = client.generate(
                model_id,
                "",
                "Reply with the single word OK.",
                temperature=spec.temp(0.0),
                max_tokens=1000,  # reasoning models spend tokens thinking before the answer
            )
            print(
                f"OK    {name:<16} {model_id}  {time.perf_counter() - t0:.2f}s  reply={resp.text.strip()[:30]!r}  "
                f"tokens={resp.input_tokens}+{resp.output_tokens}"
            )
        except Exception as e:  # noqa: BLE001
            print(f"FAIL  {name:<16} {model_id}  {type(e).__name__}: {str(e)[:200]}")
            failures += 1
    if cfg.guardrail_enabled:
        try:
            r = client.apply_guardrail("hello")
            print(
                f"OK    guardrail {cfg.guardrail_id} v{cfg.guardrail_version}: {r.action if r else 'skipped'}"
            )
        except Exception as e:  # noqa: BLE001
            print(f"FAIL  guardrail: {type(e).__name__}: {str(e)[:200]}")
            failures += 1
    return 1 if failures else 0


# ------------------------------------------------------------------ CLI

COMMANDS = [
    "list-models",
    "smoke",
    "sample",
    "gen-complaints",
    "gen-slips",
    "judge",
    "filter",
    "split",
    "export",
    "all",
    "stats",
]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m datagen", description="Saans Check synthetic data pipeline")
    p.add_argument("command", choices=COMMANDS)
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--mock", action="store_true", help="use the deterministic offline MockClient (no AWS)")
    p.add_argument(
        "--bad-rate", type=float, default=DEFAULT_MOCK_BAD_RATE, help="share of defective mock outputs"
    )
    p.add_argument("--out", help="output dir (default: config output_dir; '<dir>-mock' with --mock)")
    p.add_argument("--n-cases", type=int, help="override counts.cases")
    p.add_argument("--max-rows-per-generator", type=int, help="pilot: cap rows per generator per task")
    p.add_argument("--concurrency", type=int)
    p.add_argument("--seed", type=int)
    p.add_argument("--force", action="store_true", help="sample: overwrite existing cases")
    return p


def run_command(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.concurrency:
        cfg.concurrency = args.concurrency
    if args.seed is not None:
        cfg.seed = args.seed
    out = args.out or (cfg.output_dir + "-mock" if args.mock else cfg.output_dir)
    paths = Paths(out)
    cmd = args.command

    if cmd == "list-models":
        return cmd_list_models(cfg)
    if cmd == "stats":
        step_stats(cfg, paths)
        return 0
    if cmd == "sample":
        step_sample(cfg, paths, args.n_cases, args.force)
        return 0
    if cmd == "split":
        step_split(cfg, paths)
        return 0
    if cmd == "export":
        step_export(cfg, paths)
        return 0

    needs_client = cmd in ("smoke", "gen-complaints", "gen-slips", "judge", "filter", "all")
    client = make_client(cfg, args.mock, args.bad_rate) if needs_client else None
    if needs_client and not args.mock and cmd != "smoke":
        ensure_real_ready(cfg)
    assert client is not None
    if cmd == "smoke":
        return cmd_smoke(cfg, client, args.mock)
    if cmd == "gen-complaints":
        step_generate("complaint", cfg, paths, client, args.max_rows_per_generator)
    elif cmd == "gen-slips":
        step_generate("slip", cfg, paths, client, args.max_rows_per_generator)
    elif cmd == "judge":
        step_judge(cfg, paths, client)
    elif cmd == "filter":
        step_filter(cfg, paths, client)
    elif cmd == "all":
        step_sample(cfg, paths, args.n_cases, args.force)
        step_generate("complaint", cfg, paths, client, args.max_rows_per_generator)
        step_generate("slip", cfg, paths, client, args.max_rows_per_generator)
        step_judge(cfg, paths, client)
        step_filter(cfg, paths, client)
        step_split(cfg, paths)
        step_export(cfg, paths)
        step_stats(cfg, paths)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run_command(args)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2
    except (BotoCoreError, ClientError, BedrockError) as e:
        print(
            f"AWS error: {type(e).__name__}: {e}\nCheck credentials (AWS_PROFILE / env vars), region and IAM permissions.",
            file=sys.stderr,
        )
        return 3
    except KeyboardInterrupt:
        print("interrupted; rerun the same command to resume", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
