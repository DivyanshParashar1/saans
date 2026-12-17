"""Split by generator role: train generators -> train/val, test generators -> test_synthetic.

Cases are assigned to a pool (train/test) by the sampler BEFORE generation, and only generators of the
matching role voice them, so no case_id can appear in two splits. We assert that here too.
"""

from __future__ import annotations

import random
from collections import defaultdict
from typing import Any


class SplitError(AssertionError):
    pass


def split_rows(
    rows_by_task: dict[str, list[dict[str, Any]]],
    cases: dict[str, dict[str, Any]],
    val_fraction: float = 0.05,
    seed: int = 42,
) -> dict[str, list[dict[str, Any]]]:
    """rows_by_task: {"complaint": [...], "slip": [...]} of kept rows. Returns split name -> rows."""
    all_rows = [r for rows in rows_by_task.values() for r in rows]
    train_rows = [r for r in all_rows if r["generator"]["role"] == "train"]
    test_rows = [r for r in all_rows if r["generator"]["role"] == "test"]

    # Val is carved out by CASE (both tasks of a case go together), stratified by class.
    by_class: dict[str, list[str]] = defaultdict(list)
    for cid in sorted({r["case_id"] for r in train_rows}):
        by_class[cases[cid]["cls"]].append(cid)
    rng = random.Random(f"val:{seed}")
    val_cases: set[str] = set()
    for cls in sorted(by_class):
        ids = by_class[cls]
        rng.shuffle(ids)
        n_val = round(val_fraction * len(ids))
        if n_val == 0 and len(ids) >= 5 and val_fraction > 0:
            n_val = 1
        val_cases.update(ids[:n_val])

    out = {
        "train": [r for r in train_rows if r["case_id"] not in val_cases],
        "val": [r for r in train_rows if r["case_id"] in val_cases],
        "test_synthetic": test_rows,
    }
    for name, rows in out.items():
        for r in rows:
            r["split"] = name
    assert_split_integrity(out, cases)
    return out


def assert_split_integrity(splits: dict[str, list[dict[str, Any]]], cases: dict[str, dict[str, Any]]) -> None:
    ids = {name: {r["case_id"] for r in rows} for name, rows in splits.items()}
    names = list(ids)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            overlap = ids[a] & ids[b]
            if overlap:
                raise SplitError(f"case_id overlap between {a} and {b}: {sorted(overlap)[:5]}")
    for name in ("train", "val"):
        for r in splits.get(name, []):
            if r["generator"]["role"] != "train" or cases[r["case_id"]]["pool"] != "train":
                raise SplitError(f"{name} contains non-train row {r['id']}")
    for r in splits.get("test_synthetic", []):
        if r["generator"]["role"] != "test" or cases[r["case_id"]]["pool"] != "test":
            raise SplitError(f"test_synthetic contains non-test row {r['id']}")
