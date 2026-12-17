import itertools

import pytest

from rules import (
    CONDITIONS_FOR_CAUTION,
    DANGER_SIGNS,
    INFANT_SIGNS,
    RED_FLAGS,
    Findings,
    RiskClass,
    apply_history_caution,
    classify,
    fast_breathing_threshold,
)


def mk(**kw) -> Findings:
    base = dict(age_months=24, weight_kg=12.0, temp_c=37.0, spo2=97, breath_rate=30, cough_days=3)
    base.update(kw)
    return Findings(**base)


def test_baseline_home_care():
    r = classify(mk())
    assert r.cls is RiskClass.HOME_CARE
    assert [h.order for h in r.fired] == [7]


@pytest.mark.parametrize("flag", sorted(RED_FLAGS))
def test_rule1_each_red_flag(flag):
    r = classify(mk(red_flags={flag}))
    assert r.cls is RiskClass.REFER_URGENT
    assert r.fired[0].order == 1 and r.fired[0].source == "ICMR"


def test_red_flag_beats_everything_and_all_hits_returned():
    r = classify(mk(red_flags={"cyanosis"}, chest_indrawing=True, spo2=85, danger_signs={"convulsions"}))
    assert r.cls is RiskClass.REFER_URGENT
    assert [h.order for h in r.fired] == [1, 3, 4, 5]


@pytest.mark.parametrize(
    "kw",
    [
        dict(breath_rate=60),
        dict(chest_indrawing=True),
        dict(infant_signs={"abnormal_temperature"}),
        dict(infant_signs={"reduced_movement"}),
        dict(danger_signs={"cannot_drink_or_feed"}),
        dict(danger_signs={"convulsions"}),
    ],
)
def test_rule2_young_infant_each_sign(kw):
    r = classify(mk(age_months=1, **{"breath_rate": 40, **kw}))
    assert r.cls is RiskClass.REFER_NOW
    assert 2 in [h.order for h in r.fired]


def test_rule2_not_applied_from_2_months():
    r = classify(mk(age_months=2, infant_signs={"reduced_movement", "abnormal_temperature"}))
    assert r.cls is RiskClass.HOME_CARE


def test_infant_boundary_59_60_at_7_weeks():
    assert classify(mk(age_months=1, breath_rate=59)).cls is RiskClass.HOME_CARE
    r = classify(mk(age_months=1, breath_rate=60))
    assert r.cls is RiskClass.REFER_NOW and r.fired[0].order == 2


def test_age_1_2_months_transition():
    # 1 month at 50/min: not fast for infants; 2 months at 50/min: fast -> TREAT
    assert classify(mk(age_months=1, breath_rate=50)).cls is RiskClass.HOME_CARE
    assert classify(mk(age_months=2, breath_rate=50)).cls is RiskClass.TREAT
    # 60/min at 2 months is TREAT via rule 6, not rule 2
    r = classify(mk(age_months=2, breath_rate=60))
    assert r.cls is RiskClass.TREAT and [h.order for h in r.fired] == [6]
    assert classify(mk(age_months=1, breath_rate=60)).cls is RiskClass.REFER_NOW


@pytest.mark.parametrize("sign", sorted(DANGER_SIGNS))
@pytest.mark.parametrize("age", [1, 6, 30])
def test_rule3_each_danger_sign(sign, age):
    r = classify(mk(age_months=age, danger_signs={sign}))
    assert r.cls is RiskClass.REFER_NOW
    assert 3 in [h.order for h in r.fired]


@pytest.mark.parametrize("age", [0, 1, 2, 11, 12, 59])
def test_rule4_chest_indrawing(age):
    r = classify(mk(age_months=age, chest_indrawing=True))
    assert r.cls is RiskClass.REFER_NOW
    assert 4 in [h.order for h in r.fired]


def test_rule5_spo2_boundary():
    assert classify(mk(spo2=92)).cls is RiskClass.REFER_NOW
    assert classify(mk(spo2=93)).cls is RiskClass.HOME_CARE
    assert classify(mk(spo2=92)).fired[0].order == 5
    assert classify(mk(spo2=80)).cls is RiskClass.REFER_NOW


def test_rule6_boundaries_11_and_12_months():
    assert classify(mk(age_months=11, breath_rate=49)).cls is RiskClass.HOME_CARE
    assert classify(mk(age_months=11, breath_rate=50)).cls is RiskClass.TREAT
    assert classify(mk(age_months=12, breath_rate=39)).cls is RiskClass.HOME_CARE
    assert classify(mk(age_months=12, breath_rate=40)).cls is RiskClass.TREAT
    assert classify(mk(age_months=2, breath_rate=49)).cls is RiskClass.HOME_CARE
    assert classify(mk(age_months=59, breath_rate=40)).cls is RiskClass.TREAT
    assert classify(mk(age_months=59, breath_rate=39)).cls is RiskClass.HOME_CARE


def test_fast_threshold_function():
    assert [fast_breathing_threshold(a) for a in (0, 1, 2, 11, 12, 59)] == [60, 60, 50, 50, 40, 40]


def test_rule7_8_cough_boundary():
    assert classify(mk(cough_days=13)).cls is RiskClass.HOME_CARE
    r = classify(mk(cough_days=14))
    assert r.cls is RiskClass.REFER_EVAL and r.fired[0].order == 8
    assert classify(mk(cough_days=40)).cls is RiskClass.REFER_EVAL


def test_long_cough_does_not_override_fast_breathing():
    r = classify(mk(cough_days=20, breath_rate=45))
    assert r.cls is RiskClass.TREAT and [h.order for h in r.fired] == [6]


def test_out_of_scope_boundary_59_60():
    assert classify(mk(age_months=59)).cls is not RiskClass.OUT_OF_SCOPE
    r = classify(mk(age_months=60, red_flags={"cyanosis"}))
    assert r.cls is RiskClass.OUT_OF_SCOPE  # checked first
    assert classify(mk(age_months=100)).cls is RiskClass.OUT_OF_SCOPE


def test_hits_have_all_fields():
    r = classify(mk(chest_indrawing=True, spo2=90))
    for h in r.fired:
        assert h.reason_en and h.reason_hi and h.source and h.id
    d = r.to_dict()
    assert d["class"] == "REFER_NOW" and len(d["fired"]) == 2


def test_validation():
    with pytest.raises(ValueError):
        mk(danger_signs={"bogus"})
    with pytest.raises(ValueError):
        mk(spo2=120)
    with pytest.raises(ValueError):
        mk(age_months=-1)
    with pytest.raises(ValueError):
        mk(breath_rate=-5)
    with pytest.raises(ValueError):
        mk(weight_kg=0)


def test_roundtrip_dict():
    f = mk(danger_signs={"convulsions"}, infant_signs={"reduced_movement"}, age_months=1)
    assert Findings.from_dict(f.to_dict()) == f


@pytest.mark.parametrize("cond", sorted(CONDITIONS_FOR_CAUTION))
def test_history_caution_on_treat(cond):
    base = classify(mk(breath_rate=45))
    assert base.cls is RiskClass.TREAT and not base.discuss_with_mo
    r = apply_history_caution(base, [cond])
    assert r.cls is RiskClass.TREAT and r.discuss_with_mo and cond in r.caution_reason


def test_history_caution_ignores_unknown_and_empty():
    base = classify(mk(breath_rate=45))
    assert not apply_history_caution(base, []).discuss_with_mo
    assert not apply_history_caution(base, ["asthma"]).discuss_with_mo


def test_history_caution_never_lowers_or_changes_other_classes():
    cases = [
        mk(red_flags={"cyanosis"}),
        mk(chest_indrawing=True),
        mk(),
        mk(cough_days=20),
        mk(age_months=70),
    ]
    for f in cases:
        base = classify(f)
        r = apply_history_caution(base, list(CONDITIONS_FOR_CAUTION))
        assert r.cls is base.cls
        assert r == base


def test_exhaustive_small_grid_consistency():
    """Class always equals the class of the lowest-order hit; history never changes class."""
    order_cls = {
        1: "REFER_URGENT",
        2: "REFER_NOW",
        3: "REFER_NOW",
        4: "REFER_NOW",
        5: "REFER_NOW",
        6: "TREAT",
        7: "HOME_CARE",
        8: "REFER_EVAL",
    }
    for age, rate, spo2, cough, ci in itertools.product(
        [0, 1, 2, 11, 12, 59], [30, 49, 50, 59, 60], [92, 93], [13, 14], [False, True]
    ):
        f = mk(age_months=age, breath_rate=rate, spo2=spo2, cough_days=cough, chest_indrawing=ci)
        r = classify(f)
        assert r.cls.value == order_cls[min(h.order for h in r.fired)]
        assert apply_history_caution(r, ["premature"]).cls is r.cls


def test_infant_signs_set_membership():
    assert INFANT_SIGNS == {"abnormal_temperature", "reduced_movement"}
