import json

import pytest

from datagen.split import SplitError, assert_split_integrity, split_rows
from tests.helpers import gen_row, make_cases

CASES = make_cases(200, seed=9)


def kept_rows():
    rows = {"complaint": [], "slip": []}
    for c in CASES.values():
        gens = (
            [("g-kimi", "moonshot", "test")]
            if c["pool"] == "test"
            else [("g-claude", "anthropic", "train"), ("g-openai", "openai", "train")]
        )
        for name, fam, role in gens:
            for task in rows:
                if task == "slip" and c["cls"] == "OUT_OF_SCOPE":
                    continue
                rows[task].append(gen_row(c, task, "{}", role=role, name=name, family=fam))
    return rows


def test_split_roles_and_no_overlap():
    out = split_rows(kept_rows(), CASES, 0.05, 1)
    ids = {k: {r["case_id"] for r in v} for k, v in out.items()}
    assert ids["train"] and ids["val"] and ids["test_synthetic"]
    assert (
        not (ids["train"] & ids["val"])
        and not (ids["train"] & ids["test_synthetic"])
        and not (ids["val"] & ids["test_synthetic"])
    )
    assert all(r["generator"]["role"] == "train" for r in out["train"] + out["val"])
    assert all(r["generator"]["role"] == "test" for r in out["test_synthetic"])
    assert all(CASES[r["case_id"]]["pool"] == "test" for r in out["test_synthetic"])
    assert {r["split"] for r in out["val"]} == {"val"}
    total = sum(len(v) for v in out.values())
    assert total == sum(len(v) for v in kept_rows().values())


def test_val_is_about_5_percent_and_stratified():
    out = split_rows(kept_rows(), CASES, 0.05, 1)
    train_cases = {r["case_id"] for r in out["train"] + out["val"]}
    val_cases = {r["case_id"] for r in out["val"]}
    assert 0.03 <= len(val_cases) / len(train_cases) <= 0.09
    classes = {CASES[c]["cls"] for c in val_cases}
    assert {"REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL"} <= classes
    # both tasks of a val case go together
    assert {r["task"] for r in out["val"]} == {"complaint", "slip"}


def test_split_deterministic():
    a = split_rows(kept_rows(), CASES, 0.05, 1)
    b = split_rows(kept_rows(), CASES, 0.05, 1)
    assert json.dumps([r["id"] for r in a["val"]]) == json.dumps([r["id"] for r in b["val"]])


def test_integrity_assertions_fire():
    c_train = next(c for c in CASES.values() if c["pool"] == "train")
    c_test = next(c for c in CASES.values() if c["pool"] == "test")
    bad = {
        "train": [gen_row(c_train, "complaint", "{}")],
        "val": [],
        "test_synthetic": [gen_row(c_train, "complaint", "{}", role="test", name="g-kimi")],
    }
    with pytest.raises(SplitError):  # same case in two splits
        assert_split_integrity(bad, CASES)
    wrong_role = {
        "train": [gen_row(c_train, "complaint", "{}", role="test", name="g-kimi")],
        "val": [],
        "test_synthetic": [],
    }
    with pytest.raises(SplitError):
        assert_split_integrity(wrong_role, CASES)
    wrong_pool = {
        "train": [],
        "val": [],
        "test_synthetic": [gen_row(c_train, "complaint", "{}", role="test", name="g-kimi")],
    }
    with pytest.raises(SplitError):
        assert_split_integrity(wrong_pool, CASES)
    ok = {
        "train": [],
        "val": [],
        "test_synthetic": [gen_row(c_test, "complaint", "{}", role="test", name="g-kimi")],
    }
    assert_split_integrity(ok, CASES)
