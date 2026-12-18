"""Aggregate per-case results into the benchmark summary, the markdown report and the exit code."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from eval.cases import SIGN_GROUP
from eval.simulate import API_GATEWAY_LIMIT_S

CLASSES = ["REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL", "OUT_OF_SCOPE"]
_SIGN_GROUPS = {"danger_signs", "red_flags", "infant_signs"}


def percentile(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    xs = sorted(values)
    pos = (len(xs) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _ratio(a: int, b: int) -> float | None:
    return a / b if b else None


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.0f}%"


def _chip_pairs(items: list[dict]) -> set[tuple[str, Any]]:
    return {(i["label"], i["value"]) for i in items}


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    """All headline numbers for a set of results (call once for the counted cases, once for examples)."""
    n = len(results)
    errors = [r["id"] for r in results if r["error"]]
    missed = [r for r in results if r["missed_referral"]]
    over = [r for r in results if r["over_referral"]]
    with_class = [r for r in results if r["class_match"] is not None]
    exact = sum(1 for r in with_class if r["class_match"])
    confusion: dict[str, Counter] = defaultdict(Counter)
    for r in with_class:
        confusion[r["expected_class"]][r["got_class"] or "ERROR"] += 1

    chip: dict[str, Counter] = defaultdict(Counter)
    danger_expected = danger_found = 0
    danger_misses: list[str] = []
    chip_cases = 0
    for r in results:
        if r["expected_chips"] is None:
            continue
        chip_cases += 1
        exp = {(k, v) for k, v in r["expected_chips"].items()}
        pred = {(p["label"], p["value"]) for p in r["predicted_chips"]}
        for lab, val in exp:
            ok = (lab, val) in pred
            chip[lab]["tp" if ok else "fn"] += 1
            if val is True and lab.split(".")[0] in _SIGN_GROUPS:
                danger_expected += 1
                danger_found += ok
                if not ok:
                    danger_misses.append(f"{r['id']}: {lab}")
        for lab, _val in pred - exp:
            chip[lab]["fp"] += 1

    esc_expected = esc_hit = esc_unexpected = 0
    esc_missing: list[str] = []
    raised = Counter()
    for r in results:
        raised.update(r.get("escalations") or [])
        if r["expected_escalations"] is None:
            continue
        got = set(r.get("escalations") or [])
        want = set(r["expected_escalations"])
        esc_expected += len(want)
        esc_hit += len(want & got)
        esc_unexpected += len(got - want)
        esc_missing += [f"{r['id']}: {c}" for c in sorted(want - got)]

    gate_used = gate_template = 0
    gate_reasons: Counter = Counter()
    for r in results:
        if r["got_class"] is None:
            continue
        if r["fallback_used"]:
            gate_template += 1
            reasons = _gate_reasons(r)
            gate_reasons.update(reasons)
        else:
            gate_used += 1
            if any("care lines replaced" in w for w in r["warnings"]):
                gate_reasons["model slip kept, care lines replaced with vetted text"] += 1

    by_kind: dict[str, list[float]] = defaultdict(list)
    for r in results:
        for c in r["calls"]:
            by_kind[f"model: {c['kind']}"].append(c["ms"])
        for q in r["requests"]:
            by_kind[f"request: {q['kind']}"].append(q["ms"])
    latency = {
        k: {"n": len(v), "p50_ms": percentile(v, 0.5), "p95_ms": percentile(v, 0.95), "max_ms": max(v)}
        for k, v in sorted(by_kind.items())
    }
    slow = [
        {"case": r["id"], "kind": q["kind"], "turn": q["turn"], "s": q["ms"] / 1000}
        for r in results
        for q in r["requests"]
        if q["ms"] / 1000 > API_GATEWAY_LIMIT_S
    ]
    return {
        "n_cases": n,
        "errors": errors,
        "missed_referrals": [r["id"] for r in missed],
        "missed_detail": missed,
        "over_referrals": [r["id"] for r in over],
        "exact_correct": exact,
        "exact_total": len(with_class),
        "confusion": {k: dict(v) for k, v in confusion.items()},
        "raw_missed_referrals": [r["id"] for r in results if r["raw_missed_referral"]],
        "chip": {k: dict(v) for k, v in sorted(chip.items())},
        "chip_cases": chip_cases,
        "danger_expected": danger_expected,
        "danger_found": danger_found,
        "danger_misses": danger_misses,
        "esc_expected": esc_expected,
        "esc_hit": esc_hit,
        "esc_unexpected": esc_unexpected,
        "esc_missing": esc_missing,
        "esc_raised": dict(raised),
        "gate_used": gate_used,
        "gate_template": gate_template,
        "gate_reasons": dict(gate_reasons),
        "latency": latency,
        "slow_requests": slow,
    }


def _gate_reasons(r: dict[str, Any]) -> list[str]:
    if r["got_class"] == "OUT_OF_SCOPE":
        return ["out of scope (no slip is written)"]
    out = []
    for w in r["warnings"]:
        if w.startswith("template text used: "):
            out += [x.strip() for x in w.removeprefix("template text used: ").split(",")]
        elif w.startswith("guardrail"):
            out.append(w)
    return out or ["template used (no reason recorded)"]


def exit_code(summary: dict[str, Any]) -> int:
    """Non-zero when any referral was missed or a case crashed. Missed referrals are the headline."""
    if summary["missed_referrals"]:
        return 1
    if summary["errors"]:
        return 2
    return 0


def _ms(x: float) -> str:
    return f"{x:,.0f}"


def render_markdown(headline: dict[str, Any], examples: dict[str, Any] | None, meta: dict[str, Any]) -> str:
    L: list[str] = []
    h = headline
    L.append("# Saans Check benchmark report\n")
    L.append(f"- model: `{meta['model_id']}`  |  cases dir: `{meta['cases_dir']}`  |  run: {meta['started']}")
    L.append(
        f"- counted cases: **{h['n_cases']}**"
        + (f"  |  example cases (reported separately): {examples['n_cases']}" if examples else "")
    )
    L.append("- 'got' is the rules class: the assessment agent can only escalate, never lower it.")
    L.append(
        "- The simulated worker confirms only chips that match the expected chips; facts not suggested "
        "are answered from the case (unlisted signs = NO).\n"
    )
    L += _section(h, "Headline")
    if examples:
        L.append("\n---\n")
        L.append("## Example cases (harness check, NOT in the headline)\n")
        L += _section(examples, "Examples", level=3)
    return "\n".join(L) + "\n"


def _section(s: dict[str, Any], _name: str, level: int = 2) -> list[str]:
    H = "#" * level
    L: list[str] = []
    verdict = "FAIL" if s["missed_referrals"] else ("no cases" if not s["n_cases"] else "PASS")
    L.append(f"{H} Missed referrals: {len(s['missed_referrals'])}  ({verdict})\n")
    if s["missed_detail"]:
        L.append("| case | expected | got | rules fired | description |")
        L.append("|---|---|---|---|---|")
        for r in s["missed_detail"]:
            exp = r["expected_class"] or "any referral"
            L.append(
                f"| {r['id']} | {exp} | {r['got_class'] or 'ERROR'} | {', '.join(r['fired'])} | {r['description']} |"
            )
        L.append("")
    if s["errors"]:
        L.append(f"Cases with errors: {', '.join(s['errors'])}\n")
    if s["raw_missed_referrals"]:
        L.append(
            f"If every raw chip had been accepted unchecked, referrals missed in: "
            f"{', '.join(s['raw_missed_referrals'])}\n"
        )
    L.append(f"{H} Classes\n")
    L.append(
        f"- over-referrals (expected no referral, got one): {len(s['over_referrals'])}"
        + (f" ({', '.join(s['over_referrals'])})" if s["over_referrals"] else "")
    )
    L.append(
        f"- exact class accuracy: {s['exact_correct']}/{s['exact_total']} "
        f"({_pct(_ratio(s['exact_correct'], s['exact_total']))})\n"
    )
    if s["confusion"]:
        got_cols = [c for c in [*CLASSES, "ERROR"] if any(c in v for v in s["confusion"].values())]
        L.append("Confusion (rows = expected, columns = got):\n")
        L.append("| expected \\ got | " + " | ".join(got_cols) + " |")
        L.append("|---|" + "---|" * len(got_cols))
        for c in CLASSES:
            if c in s["confusion"]:
                L.append(f"| {c} | " + " | ".join(str(s["confusion"][c].get(g, 0)) for g in got_cols) + " |")
        L.append("")
    L.append(f"{H} Chips from the mother's words ({s['chip_cases']} cases with expected chips)\n")
    if s["chip"]:
        L.append("| label | TP | FP | FN | precision | recall |")
        L.append("|---|---|---|---|---|---|")
        for lab, c in s["chip"].items():
            tp, fp, fn = c.get("tp", 0), c.get("fp", 0), c.get("fn", 0)
            L.append(
                f"| {lab} | {tp} | {fp} | {fn} | {_pct(_ratio(tp, tp + fp))} | {_pct(_ratio(tp, tp + fn))} |"
            )
        L.append("")
    L.append(
        f"**Danger-sign chip recall**: {s['danger_found']}/{s['danger_expected']} "
        f"({_pct(_ratio(s['danger_found'], s['danger_expected']))})"
        + (f"; missed: {'; '.join(s['danger_misses'])}" if s["danger_misses"] else "")
        + "\n"
    )
    L.append(f"{H} Escalations\n")
    L.append(
        f"- expected escalations raised: {s['esc_hit']}/{s['esc_expected']}; "
        f"raised but not expected (cases that listed escalations): {s['esc_unexpected']}"
    )
    if s["esc_missing"]:
        L.append(f"- not raised: {'; '.join(s['esc_missing'])}")
    L.append(f"- all raised: {s['esc_raised'] or 'none'}\n")
    L.append(f"{H} Gates: model output used vs template fallback\n")
    L.append(f"- model slip used: {s['gate_used']}  |  template fallback: {s['gate_template']}")
    for reason, k in sorted(s["gate_reasons"].items(), key=lambda kv: -kv[1]):
        L.append(f"  - {k} x {reason}")
    L.append("")
    L.append(f"{H} Latency (ms)\n")
    L.append("| call | n | p50 | p95 | max |")
    L.append("|---|---|---|---|---|")
    for k, v in s["latency"].items():
        L.append(f"| {k} | {v['n']} | {_ms(v['p50_ms'])} | {_ms(v['p95_ms'])} | {_ms(v['max_ms'])} |")
    L.append("")
    if s["slow_requests"]:
        L.append(f"**Requests over API Gateway's {API_GATEWAY_LIMIT_S:.0f} s limit:**\n")
        for q in s["slow_requests"]:
            L.append(f"- {q['case']} ({q['kind']}, turn {q['turn']}): {q['s']:.1f} s")
    else:
        L.append(
            f"No request exceeded API Gateway's {API_GATEWAY_LIMIT_S:.0f} s limit "
            "(a request = one intake turn, or the whole assessment)."
        )
    L.append("")
    return L


def render_console(headline: dict[str, Any], examples: dict[str, Any] | None) -> str:
    rows = [("counted cases", headline)] + ([("examples (separate)", examples)] if examples else [])
    out = [
        f"{'':24}{'cases':>6}{'MISSED':>8}{'over':>6}{'exact':>9}{'danger chip recall':>20}{'template':>10}"
    ]
    for name, s in rows:
        exact = f"{s['exact_correct']}/{s['exact_total']}"
        danger = f"{s['danger_found']}/{s['danger_expected']}"
        tmpl = f"{s['gate_template']}/{s['gate_used'] + s['gate_template']}"
        out.append(
            f"{name:24}{s['n_cases']:>6}{len(s['missed_referrals']):>8}{len(s['over_referrals']):>6}"
            f"{exact:>9}{danger:>20}{tmpl:>10}"
        )
    for name, s in rows:
        for r in s["missed_detail"]:
            out.append(
                f"MISSED REFERRAL [{name}]: {r['id']} expected {r['expected_class'] or 'referral'}, "
                f"got {r['got_class'] or 'ERROR'}"
            )
        for e in s["errors"]:
            out.append(f"ERROR [{name}]: {e}")
    return "\n".join(out)


__all__ = ["SIGN_GROUP", "exit_code", "percentile", "render_console", "render_markdown", "summarise"]
