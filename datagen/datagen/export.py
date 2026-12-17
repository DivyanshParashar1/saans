"""Export SFT-ready chat JSONL (Gemma chat-template friendly) and a dataset card."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from datagen.classinfo import LABEL_KEYS
from datagen.config import Config
from datagen.prompts.complaint import COMPLAINT_PROMPT_VERSION
from datagen.prompts.inference import (
    INFERENCE_PROMPT_VERSION,
    build_extract_messages,
    build_slip_messages,
)
from datagen.prompts.judge import JUDGE_EXTRACT_PROMPT_VERSION, JUDGE_SLIP_PROMPT_VERSION
from datagen.prompts.slip import SLIP_PROMPT_VERSION
from datagen.util import write_jsonl
from rules import Findings, apply_history_caution, classify


def _meta(row: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    return {
        "row_id": row["id"],
        "case_id": row["case_id"],
        "class": case["cls"],
        "boundary": case["boundary"],
        "generator": row["generator"]["name"],
        "generator_family": row["generator"]["family"],
        "prompt_version": row["prompt_version"],
        "inference_prompt_version": INFERENCE_PROMPT_VERSION,
        "style": row.get("style"),
        "split": row.get("split"),
    }


def to_sft_example(row: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    if row["task"] == "complaint":
        messages = build_extract_messages(row["parsed"])
        target = {k: case["labels"][k] for k in LABEL_KEYS}
        task = "extract"
    else:
        f = Findings.from_dict(case["findings"])
        res = apply_history_caution(classify(f), case["history"])
        if res.cls.value != case["cls"]:
            raise ValueError(f"case {case['case_id']}: stored class disagrees with rules engine")
        messages = build_slip_messages(f, res, case["history"])
        slip = row["parsed"]
        target = {k: slip[k] for k in ("nurse_explanation", "mo_note", "family_hi", "care_hi")}
        task = "slip"
    messages = [*messages, {"role": "assistant", "content": json.dumps(target, ensure_ascii=False)}]
    return {"messages": messages, "task": task, "meta": _meta(row, case)}


def export_all(
    splits: dict[str, list[dict[str, Any]]], cases: dict[str, dict[str, Any]], final_dir: Path, cfg: Config
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for name, rows in splits.items():
        examples = [to_sft_example(r, cases[r["case_id"]]) for r in sorted(rows, key=lambda r: r["id"])]
        counts[name] = write_jsonl(final_dir / f"{name}.jsonl", examples)
    (final_dir / "dataset_card.md").write_text(dataset_card(splits, cases, cfg), encoding="utf-8")
    return counts


def dataset_card(
    splits: dict[str, list[dict[str, Any]]], cases: dict[str, dict[str, Any]], cfg: Config
) -> str:
    lines = ["# Saans Check synthetic dataset", ""]
    lines += [
        "Synthetic training data for MedGemma fine-tuning: (T1) extraction of 10 cough signs from a mother's "
        "Hindi/Hinglish complaint, (T2) referral-slip writing from rules output. **Synthetic, not clinically "
        "validated, not for clinical use.**",
        "",
        "## Counts",
        "",
        "| split | extract | slip | total |",
        "|---|---|---|---|",
    ]
    for name, rows in splits.items():
        c = Counter(r["task"] for r in rows)
        lines.append(f"| {name} | {c['complaint']} | {c['slip']} | {len(rows)} |")
    lines += [
        "",
        "## Class distribution (rows)",
        "",
        "| split | "
        + " | ".join(["REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL", "OUT_OF_SCOPE"])
        + " |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, rows in splits.items():
        c = Counter(cases[r["case_id"]]["cls"] for r in rows)
        cells = [
            str(c.get(k, 0))
            for k in ("REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL", "OUT_OF_SCOPE")
        ]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += ["", "## Generators", "", "| name | family | model_id | role | rows |", "|---|---|---|---|---|"]
    per_gen = Counter(r["generator"]["name"] for rows in splits.values() for r in rows)
    for g in cfg.generators:
        lines.append(f"| {g.name} | {g.family} | `{g.model_id}` | {g.role} | {per_gen.get(g.name, 0)} |")
    lines += [
        "",
        "Train and val rows come only from role=train generators; test_synthetic only from role=test "
        "generators (a different model family). No case_id appears in more than one split.",
        "",
        "## Prompt versions",
        "",
        f"- complaint generation: `{COMPLAINT_PROMPT_VERSION}`",
        f"- slip generation: `{SLIP_PROMPT_VERSION}`",
        f"- judge (extraction / slip): `{JUDGE_EXTRACT_PROMPT_VERSION}` / `{JUDGE_SLIP_PROMPT_VERSION}`",
        f"- inference prompts used in the SFT examples: `{INFERENCE_PROMPT_VERSION}` "
        "(datagen/prompts/inference.py; the app must import the same builders)",
        "",
        "## Filters",
        "",
        "- Complaints: valid JSON; length bounds; script matches request; no clinical jargon; cross-family judge "
        f"must agree on all danger labels and >= {cfg.filters.min_label_agreement:.0%} of all labels; "
        f"character 5-gram near-duplicate removal (Jaccard >= {cfg.filters.complaint_dup_threshold}).",
        "- Slips: JSON schema; class phrase matches the rules class and no other class phrase; Hindi lines 4-6, "
        f"<= {cfg.filters.max_family_line_words} words, mostly Devanagari; no drug names or doses (only "
        f"'first dose as per IMNCI chart'); optional Bedrock Guardrail; cross-family judge min score >= "
        f"{cfg.filters.min_judge_score}; near-duplicate removal.",
        "",
        "## Known limits",
        "",
        "- Entirely synthetic: language is LLM-written, not real mothers' speech; ASR noise is simulated.",
        "- Case findings are sampled from rules, not from real patients; class labels come from the rules "
        "engine, which is itself not clinically validated.",
        "- Dialect flavours (Bhojpuri/Awadhi/Rajasthani/Haryanvi) are approximate.",
        "- Judge agreement filtering removes hard cases, so the data is easier than real speech.",
        "- Evaluate only on the hand-written eval set (eval/), never on synthetic test alone.",
        "",
    ]
    return "\n".join(lines)
