"""Shared builders for tests."""

import json
import random
from typing import Any

from datagen.config import Config, FilterCfg, ModelSpec, parse_config
from datagen.mock import render_slip
from datagen.prompts.inference import render_slip_facts
from datagen.sampler import Case, sample_cases
from rules import Findings, apply_history_caution, classify


def small_cfg(**over: Any) -> Config:
    raw = {
        "seed": 3,
        "generators": [
            {"name": "g-claude", "family": "anthropic", "model_id": "m1", "role": "train"},
            {"name": "g-openai", "family": "openai", "model_id": "m2", "role": "train"},
            {"name": "g-kimi", "family": "moonshot", "model_id": "m3", "role": "test"},
        ],
        "judges": [
            {"name": "j-claude", "family": "anthropic", "model_id": "j1"},
            {"name": "j-openai", "family": "openai", "model_id": "j2"},
        ],
        "counts": {"cases": 40},
    }
    raw.update(over)
    return parse_config(raw)


def make_cases(n: int = 40, seed: int = 3) -> dict[str, dict[str, Any]]:
    return {c.case_id: c.to_dict() for c in sample_cases(n, seed)}


def first_case(cls: str, cases: dict[str, dict[str, Any]], **cond: Any) -> dict[str, Any]:
    for c in cases.values():
        if c["cls"] == cls and all(c.get(k) == v for k, v in cond.items()):
            return c
    raise LookupError(cls)


def facts_for(case: dict[str, Any]):
    f = Findings.from_dict(case["findings"])
    res = apply_history_caution(classify(f), case["history"])
    return f, res


def good_slip(case: dict[str, Any], seed: int = 0) -> dict[str, Any]:
    f, res = facts_for(case)
    facts = json.loads(render_slip_facts(f, res, case["history"]))
    return render_slip(facts, random.Random(seed))


def gen_row(
    case: dict[str, Any],
    task: str,
    raw: str,
    *,
    role: str = "train",
    name: str = "g-claude",
    family: str = "anthropic",
    style: dict | None = None,
    rid: str | None = None,
) -> dict[str, Any]:
    return {
        "id": rid or f"{case['case_id']}:{task}:{name}",
        "case_id": case["case_id"],
        "task": task,
        "prompt_version": "test",
        "style": style,
        "generator": {"name": name, "family": family, "model_id": "m", "role": role},
        "raw_text": raw,
        "input_tokens": 10,
        "output_tokens": 10,
    }


def perfect_judge_labels(case: dict[str, Any]) -> str:
    return json.dumps(case["labels"])


GOOD_SCORES = json.dumps(
    {
        "faithfulness": 5,
        "class_consistency": 5,
        "hindi_simplicity": 5,
        "no_dosing": 5,
        "care_safety": 5,
        "comments": "",
    }
)

__all__ = ["Case", "Config", "FilterCfg", "ModelSpec"]
