"""The benchmark harness itself, driven by the fake model on the example cases."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from eval.cases import DEFAULT_CASES_DIR, CaseError, load_cases
from eval.report import exit_code, percentile, summarise
from eval.run import main
from eval.simulate import simulate
from saans.llm.fake import FakeModelClient

GOOD = {
    "id": "t-conv",
    "age_months": 14,
    "mother_says": ["Bachche ko jhatke aaye the, khansi 3 din se hai"],
    "measurements": {"breath_rate": 38},
    "signs_present": ["convulsions"],
    "expected": {"class": "REFER_NOW", "chips": {"convulsions": True, "cough_days": 3}},
}


def write(tmp_path: Path, *cases: dict) -> Path:
    d = tmp_path / "cases"
    d.mkdir()
    for c in cases:
        (d / f"{c['id']}.yaml").write_text(yaml.safe_dump(c, allow_unicode=True))
    return d


def test_examples_load_and_are_marked():
    cases = load_cases(DEFAULT_CASES_DIR)
    assert sum(c.example for c in cases) == 6
    assert sum(not c.example for c in cases) >= 60
    assert all(c.example == c.id.startswith("example-") for c in cases)


def test_examples_pass_with_fake_model(tmp_path, capsys):
    out = tmp_path / "out"
    code = main(["--model", "fake", "--out", str(out), "--include-examples"])
    assert code == 0
    rows = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
    assert len(rows) == len(load_cases(DEFAULT_CASES_DIR))
    assert all(r["class_match"] for r in rows)
    assert not any(r["missed_referral"] for r in rows)
    report = (out / "report.md").read_text()
    assert "Missed referrals: 0" in report and "Confusion" in report and "Latency" in report


def test_examples_stay_out_of_headline_by_default(tmp_path):
    out = tmp_path / "out"
    assert main(["--model", "fake", "--out", str(out)]) == 0
    report = (out / "report.md").read_text()
    counted = sum(not c.example for c in load_cases(DEFAULT_CASES_DIR))
    assert f"counted cases: **{counted}**" in report
    assert "Example cases (harness check" in report


def test_missed_referral_is_detected_and_fails_the_run(tmp_path, capsys):
    # Deliberately wrong: the author expects a referral but the findings give TREAT.
    miss = {
        "id": "t-miss",
        "age_months": 10,
        "measurements": {"breath_rate": 56},
        "expected": {"class": "REFER_NOW", "notes": "wrong on purpose"},
    }
    d = write(tmp_path, miss)
    out = tmp_path / "out"
    assert main(["--cases", str(d), "--out", str(out)]) == 1
    assert "MISSED REFERRAL" in capsys.readouterr().out
    assert "Missed referrals: 1" in (out / "report.md").read_text()
    row = json.loads((out / "results.jsonl").read_text().splitlines()[0])
    assert row["missed_referral"] and row["got_class"] == "TREAT"


def test_over_referral_and_exact_accuracy(tmp_path):
    over = {
        "id": "t-over",
        "age_months": 10,
        "measurements": {"breath_rate": 56},
        "expected": {"class": "HOME_CARE"},
    }
    d = write(tmp_path, GOOD, over)
    cases = load_cases(d)
    s = summarise([simulate(c, FakeModelClient()) for c in cases])
    assert s["missed_referrals"] == []
    assert s["over_referrals"] == []  # TREAT is not a referral class
    assert (s["exact_correct"], s["exact_total"]) == (1, 2)
    assert exit_code(s) == 0


def test_only_referral_flag_needs_no_class(tmp_path):
    d = write(tmp_path, {"id": "t-ref", "age_months": 10, "measurements": {"breath_rate": 56},
                         "expected": {"referral": False}})  # fmt: skip
    (r,) = [simulate(c, FakeModelClient()) for c in load_cases(d)]
    assert r["class_match"] is None and not r["missed_referral"] and not r["over_referral"]


def test_unlisted_signs_are_no_and_chip_metrics(tmp_path):
    d = write(tmp_path, GOOD)
    (r,) = [simulate(c, FakeModelClient()) for c in load_cases(d)]
    assert r["got_class"] == "REFER_NOW" and r["fired"] == ["R3_DANGER_SIGN"]  # only convulsions fired
    s = summarise([r])
    assert (s["danger_found"], s["danger_expected"]) == (1, 1)


def test_missed_chip_is_reported_but_worker_still_answers(tmp_path):
    case = {**GOOD, "id": "t-nochip", "mother_says": ["bachcha theek hai"]}  # model suggests nothing
    (r,) = [simulate(c, FakeModelClient()) for c in load_cases(write(tmp_path, case))]
    s = summarise([r])
    assert s["danger_found"] == 0 and s["danger_expected"] == 1 and s["danger_misses"]
    assert r["got_class"] == "REFER_NOW"  # the worker asked her directly
    assert r["raw_missed_referral"] is False


def test_wrong_raw_chip_is_dismissed_by_simulated_worker(tmp_path):
    case = {**GOOD, "id": "t-wrongchip", "signs_present": [],
            "mother_says": ["bachche ko jhatke nahi aaye"],
            "expected": {"class": "HOME_CARE", "chips": {"convulsions": False}}}  # fmt: skip
    (r,) = [simulate(c, FakeModelClient()) for c in load_cases(write(tmp_path, case))]
    assert r["got_class"] == "HOME_CARE"


@pytest.mark.parametrize(
    "patch, message",
    [
        ({"signs_present": []}, "disagrees with signs_present"),
        ({"expected": {"class": "TREAT", "referral": True}}, "contradicts"),
        ({"expected": {"class": "NOPE"}}, "NOPE"),
        ({"expected": {"chips": {"convulsions": True}}}, "not valid"),
        ({"expected": {"class": "REFER_NOW", "chips": {"fever": True}}}, "unknown chip label"),
        ({"signs_present": ["bogus"]}, "bogus"),
    ],
)
def test_invalid_cases_are_rejected(tmp_path, patch, message):
    with pytest.raises(CaseError, match=message):
        load_cases(write(tmp_path, {**GOOD, **patch}))


def test_duplicate_ids_rejected(tmp_path):
    d = tmp_path / "c"
    d.mkdir()
    (d / "a.yaml").write_text(yaml.safe_dump([GOOD, GOOD]))
    with pytest.raises(CaseError, match="duplicate"):
        load_cases(d)


def test_percentile():
    assert percentile([1, 2, 3, 4], 0.5) == 2.5
    assert percentile([5], 0.95) == 5


def test_slow_request_is_flagged():
    row = {
        "id": "x", "example": False, "description": "", "expected_class": "TREAT", "expected_referral": False,
        "expected_chips": None, "expected_escalations": None, "error": None, "missed_referral": False,
        "over_referral": False, "class_match": True, "got_class": "TREAT", "raw_missed_referral": False,
        "predicted_chips": [], "escalations": [], "fallback_used": False, "warnings": [], "calls": [],
        "requests": [{"kind": "assessment", "case": "x", "turn": None, "ms": 31_000}],
    }  # fmt: skip
    s = summarise([row])
    assert s["slow_requests"] and s["slow_requests"][0]["s"] == 31.0


def test_endpoint_mode_requires_a_name(monkeypatch):
    monkeypatch.delenv("MEDGEMMA_ENDPOINT", raising=False)
    with pytest.raises(SystemExit, match="--endpoint"):
        main(["--model", "endpoint"])
