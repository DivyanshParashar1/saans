import json
from collections import Counter

from datagen.classinfo import BOOL_LABEL_KEYS, LABEL_KEYS
from datagen.sampler import sample_cases
from rules import Findings, apply_history_caution, classify

CASES = sample_cases(500, seed=11)


def test_deterministic_by_seed():
    a = [c.to_dict() for c in sample_cases(60, seed=5)]
    b = [c.to_dict() for c in sample_cases(60, seed=5)]
    c = [c.to_dict() for c in sample_cases(60, seed=6)]
    assert json.dumps(a) == json.dumps(b)
    assert json.dumps(a) != json.dumps(c)


def test_stratified_classes_and_oos_share():
    cnt = Counter(c.cls for c in CASES)
    five = [cnt[k] for k in ("REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL")]
    assert max(five) - min(five) <= 1
    assert 0.02 <= cnt["OUT_OF_SCOPE"] / len(CASES) <= 0.04


def test_boundary_share_about_30_percent_in_every_class():
    assert 0.27 <= sum(c.boundary for c in CASES) / len(CASES) <= 0.33
    for cls in ("REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL"):
        sub = [c for c in CASES if c.cls == cls]
        assert 0.25 <= sum(c.boundary for c in sub) / len(sub) <= 0.35
    assert all(c.boundary_kind for c in CASES if c.boundary)


def test_labelled_by_rules_engine():
    for c in CASES:
        f = Findings.from_dict(c.findings)
        res = apply_history_caution(classify(f), c.history)
        assert res.cls.value == c.cls == c.target_class
        assert res.discuss_with_mo == c.discuss_with_mo
        assert [h["id"] for h in c.fired] == [h.id for h in res.fired]


def test_boundary_kinds_hit_exact_boundaries():
    seen = {c.boundary_kind for c in CASES if c.boundary}
    for kind in (
        "age11_rate50",
        "age12_rate40",
        "age11_rate49",
        "age12_rate39",
        "age1_rate59",
        "infant_rate60",
        "spo2_92",
        "spo2_93",
        "cough_13",
        "cough_14",
        "age60",
    ):
        assert kind in seen, kind
    for c in CASES:
        f = c.findings
        if c.boundary_kind == "age11_rate50":
            assert (f["age_months"], f["breath_rate"]) == (11, 50)
        if c.boundary_kind == "age12_rate39":
            assert (f["age_months"], f["breath_rate"]) == (12, 39)
        if c.boundary_kind == "age1_rate59":
            assert (f["age_months"], f["breath_rate"]) == (1, 59)
        if c.boundary_kind == "spo2_92":
            assert f["spo2"] == 92


def test_plausible_vitals():
    for c in CASES:
        f = c.findings
        assert 35.5 <= f["temp_c"] <= 40.5
        assert 78 <= f["spo2"] <= 100
        assert 15 <= f["breath_rate"] <= 100
        assert 2.0 <= f["weight_kg"] <= 30
        assert f["cough_days"] >= 1
        if f["age_months"] >= 2:
            assert not f["infant_signs"] or f["infant_signs"] == []
        if f["age_months"] < 2:  # abnormal_temperature flag consistent with temperature
            abnormal = f["temp_c"] >= 37.5 or f["temp_c"] < 35.9
            assert ("abnormal_temperature" in f["infant_signs"]) == abnormal


def test_history_share():
    share = sum(bool(c.history) for c in CASES) / len(CASES)
    assert 0.2 <= share <= 0.4
    assert any(c.discuss_with_mo for c in CASES)


def test_pools_stratified_and_test_nonempty():
    for cls in ("REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL"):
        pools = Counter(c.pool for c in CASES if c.cls == cls)
        assert pools["test"] >= 1 and pools["train"] > pools["test"]


def test_labels_consistent_with_findings():
    for c in CASES:
        t, labels, f = c.true_signs, c.labels, c.findings
        assert set(labels) == set(LABEL_KEYS)
        for k in BOOL_LABEL_KEYS:
            if labels[k] is True:
                assert t[k] is True, (c.case_id, k)
            if labels[k] is False:
                assert t[k] is False, (c.case_id, k)
        if labels["cough_days"] is not None:
            assert labels["cough_days"] == f["cough_days"]
        if labels["blue_lips"]:
            assert "cyanosis" in f["red_flags"]
        if labels["convulsions"]:
            assert "convulsions" in f["danger_signs"]
        if labels["not_feeding"]:
            assert "cannot_drink_or_feed" in f["danger_signs"]
        if labels["vomiting_everything"]:
            assert "vomits_everything" in f["danger_signs"]
        if labels["drowsy"]:
            assert "lethargic_or_unconscious" in f["danger_signs"] or "altered_sensorium" in f["red_flags"]
        assert sum(v is not None for v in labels.values()) >= 2


def test_mothers_report_subsets_and_deny_sometimes():
    vals = [v for c in CASES for k, v in c.labels.items() if k != "cough_days"]
    assert any(v is False for v in vals) and any(v is True for v in vals) and any(v is None for v in vals)
    # Not every true sign is reported.
    missed = sum(1 for c in CASES for k in BOOL_LABEL_KEYS if c.true_signs[k] is True and c.labels[k] is None)
    assert missed > 0
    assert any(c.irrelevant_topics for c in CASES)
