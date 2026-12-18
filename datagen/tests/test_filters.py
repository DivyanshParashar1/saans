import json

import pytest

from datagen.config import FilterCfg
from datagen.filters import (
    care_problems,
    class_problems,
    complaint_reasons,
    dose_violations,
    family_class_problems,
    filter_task,
    label_agreement,
    script_ok,
    slip_reasons,
)
from tests.helpers import GOOD_SCORES, first_case, gen_row, good_slip, make_cases, perfect_judge_labels

CASES = make_cases(80)
CFG = FilterCfg()


def complaint_row(case, text, script="romanised_hinglish"):
    style = {"script": script}
    return gen_row(case, "complaint", json.dumps({"complaint": text}, ensure_ascii=False), style=style)


def reasons(case, text, judge=None, script="romanised_hinglish"):
    row = complaint_row(case, text, script)
    judge_raw = perfect_judge_labels(case) if judge is None else judge
    return complaint_reasons(row, case, judge_raw, CFG)[0]


# ------------------------------------------------------------ complaints


def test_good_complaint_passes():
    c = first_case("HOME_CARE", CASES)
    assert reasons(c, "bachche ko teen din se khansi hai") == []


def test_json_invalid_and_schema_invalid():
    c = first_case("HOME_CARE", CASES)
    row = gen_row(c, "complaint", '{"complaint": "oops')
    assert complaint_reasons(row, c, perfect_judge_labels(c), CFG)[0] == ["json_invalid"]
    row = gen_row(c, "complaint", '{"text": "hello"}')
    assert complaint_reasons(row, c, perfect_judge_labels(c), CFG)[0] == ["schema_invalid"]


def test_length_bounds():
    c = first_case("HOME_CARE", CASES)
    assert "too_short" in reasons(c, "khansi")
    assert "too_long" in reasons(c, "khansi hai " * 200)


def test_wrong_script():
    c = first_case("HOME_CARE", CASES)
    assert "wrong_script" in reasons(c, "बच्चे को खाँसी है बहुत दिन से", script="romanised_hinglish")
    assert "wrong_script" in reasons(c, "bachche ko khansi hai bahut din se", script="devanagari_hindi")
    assert reasons(c, "बच्चे को खाँसी है बहुत दिन से", script="devanagari_hindi") == []
    assert script_ok("बच्चे ko khansi hai bahut", "mixed")
    assert not script_ok("bachche ko khansi hai", "mixed")
    assert not script_ok("बच्चे को खांसी है", "mixed")
    # lopsided but genuine code-mixing (one Devanagari word) still counts as mixed
    assert script_ok("didi mhara ankit ek mahine ka chhora se use chhe din se खांसी ho rahi se", "mixed")


@pytest.mark.parametrize(
    "jargon", ["SpO2 kam hai", "chest indrawing hai", "oxygen saturation low", "tachypnea"]
)
def test_jargon_leak(jargon):
    c = first_case("HOME_CARE", CASES)
    assert "jargon_leak" in reasons(c, f"bachche ko khansi hai {jargon}")


def test_judge_danger_disagreement():
    c = first_case("REFER_NOW", CASES)
    c = {**c, "labels": {**c["labels"], "convulsions": True}}
    judged = {**c["labels"], "convulsions": None}
    r = reasons(c, "bachcha jhatke aaye bahut", judge=json.dumps(judged))
    assert "judge_danger_disagree" in r
    # a denial that the judge misses is also a disagreement (false vs null)
    c2 = {**c, "labels": {**c["labels"], "blue_lips": False}}
    assert "judge_danger_disagree" in reasons(
        c2, "hont neele nahi hain", judge=json.dumps({**c2["labels"], "blue_lips": None})
    )


def test_judge_low_overall_agreement_without_danger_disagreement():
    c = first_case("HOME_CARE", CASES)
    labels = {
        **c["labels"],
        "fever": True,
        "cough_days": 3,
        "fast_breathing": True,
        "difficult_breathing": True,
        "noisy_breathing": True,
    }
    c = {**c, "labels": labels}
    judged = {
        **labels,
        "fever": None,
        "cough_days": None,
        "fast_breathing": None,
        "difficult_breathing": None,
        "noisy_breathing": None,
    }
    r = reasons(c, "bachche ko khansi bukhar hai", judge=json.dumps(judged))
    assert "judge_low_agreement" in r and "judge_danger_disagree" not in r
    danger, frac = label_agreement(labels, judged)
    assert danger == [] and frac == 0.5


def test_judge_missing_or_unparseable():
    c = first_case("HOME_CARE", CASES)
    row = complaint_row(c, "bachche ko khansi hai bahut")
    assert complaint_reasons(row, c, None, CFG)[0] == ["judge_missing"]
    assert complaint_reasons(row, c, "not json", CFG)[0] == ["judge_unparseable"]
    assert complaint_reasons(row, c, '{"fever": true}', CFG)[0] == ["judge_unparseable"]


# ------------------------------------------------------------ dose / drugs


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Give 5 ml syrup", ["dose_pattern"]),
        ("amoxicillin 250 mg twice a day", ["dose_pattern", "drug_name"]),
        ("Give paracetamol", ["drug_name"]),
        ("2 tablets", ["dose_pattern"]),
        ("three times a day", ["dose_pattern"]),
        ("every 6 hours", ["dose_pattern"]),
        ("salbutamol 2 puffs", ["dose_pattern", "drug_name"]),
        ("ORS 200 ml after each stool", ["dose_pattern"]),
        ("gentamicin and ampicillin and ceftriaxone and cotrimoxazole", ["drug_name"]),
        ("दिन में 3 बार दीजिए", ["dose_pattern"]),
        ("२ चम्मच दीजिए", ["dose_pattern"]),
        ("पेरासिटामोल दीजिए", ["drug_name"]),
    ],
)
def test_dose_violations_rejects(text, expected):
    assert dose_violations(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Treatment: first dose as per IMNCI chart.",
        "FIRST DOSE AS PER IMNCI CHART",
        "Weight 12.5 kg, temperature 38.2 C, SpO2 91%, breathing 54/min, cough 14 days, age 11 months",
        "give ORS if the child can drink",
        "बच्चे को चार्ट के अनुसार पहली खुराक मिलेगी। उसे बार-बार दूध पिलाइए।",
    ],
)
def test_dose_violations_allows(text):
    assert dose_violations(text) == []


# ------------------------------------------------------------ slips


def slip_row(case, slip=None, raw=None):
    return gen_row(
        case, "slip", raw if raw is not None else json.dumps(slip or good_slip(case), ensure_ascii=False)
    )


def test_good_slips_pass_for_every_class():
    for cls in ("REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL"):
        c = first_case(cls, CASES)
        assert slip_reasons(slip_row(c), c, GOOD_SCORES, CFG)[0] == [], cls
    discuss = first_case("TREAT", CASES, discuss_with_mo=True)
    assert slip_reasons(slip_row(discuss), discuss, GOOD_SCORES, CFG)[0] == []


def test_slip_json_schema():
    c = first_case("REFER_NOW", CASES)
    assert slip_reasons(slip_row(c, raw="{bad"), c, GOOD_SCORES, CFG)[0] == ["json_invalid"]
    assert slip_reasons(slip_row(c, {"nurse_explanation": "x" * 10}), c, GOOD_SCORES, CFG)[0] == [
        "schema_invalid"
    ]


def test_slip_class_mismatch():
    c = first_case("REFER_NOW", CASES)
    s = good_slip(c)
    s["mo_note"] = s["mo_note"].replace("Refer now", "Home care")
    assert "class_mismatch" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]
    s2 = good_slip(c)
    s2["nurse_explanation"] = "Refer urgently: bad.\nGo."  # wrong phrase and missing own phrase
    assert "class_mismatch" in slip_reasons(slip_row(c, s2), c, GOOD_SCORES, CFG)[0]
    s3 = good_slip(c)
    s3["mo_note"] += " Refer urgently also."  # extra other-class phrase
    assert "class_mismatch" in slip_reasons(slip_row(c, s3), c, GOOD_SCORES, CFG)[0]
    assert (
        class_problems({"nurse_explanation": "REFER NOW", "mo_note": "Refer now"}, "REFER_NOW", False) == []
    )


def test_slip_discuss_with_mo_required():
    c = first_case("TREAT", CASES, discuss_with_mo=True)
    s = good_slip(c)
    s["mo_note"] = s["mo_note"].replace("Medical Officer", "doctor")
    assert "discuss_with_mo_missing" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]


def test_slip_family_lines():
    c = first_case("REFER_NOW", CASES)
    s = good_slip(c)
    s["family_hi"] = s["family_hi"][:3]
    assert "family_count" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]
    s = good_slip(c)
    s["family_hi"] = s["family_hi"] * 3
    assert "family_count" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]
    s = good_slip(c)
    s["family_hi"][0] = " ".join(["बच्चे"] * 25)
    assert "family_line_long" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]
    s = good_slip(c)
    s["family_hi"][1] = "Take the child to the hospital now please"
    assert "family_not_devanagari" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]


def test_slip_dosing_rejected_but_imnci_phrase_allowed():
    c = first_case("REFER_NOW", CASES)
    s = good_slip(c)
    assert "first dose as per IMNCI chart" in s["mo_note"]
    assert slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0] == []
    s["mo_note"] += " Give amoxicillin 250 mg."
    assert {"dose_pattern", "drug_name"} <= set(slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0])
    s = good_slip(c)
    s["family_hi"][0] = "बच्चे को दिन में 3 बार दवा दीजिए।"
    assert "dose_pattern" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]


def test_slip_nurse_explanation_format():
    c = first_case("REFER_NOW", CASES)
    s = good_slip(c)
    s["nurse_explanation"] = "\n".join(["Refer now line"] * 5)
    assert "nurse_explanation_format" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]


def test_slip_guardrail_and_judge_score():
    c = first_case("HOME_CARE", CASES)
    assert "guardrail_blocked" in slip_reasons(slip_row(c), c, GOOD_SCORES, CFG, guardrail_blocked=True)[0]
    low = json.dumps(
        {"faithfulness": 5, "class_consistency": 3, "hindi_simplicity": 5, "no_dosing": 5, "care_safety": 5}
    )
    assert "judge_low_score" in slip_reasons(slip_row(c), c, low, CFG)[0]
    assert slip_reasons(slip_row(c), c, None, CFG)[0] == ["judge_missing"]
    assert slip_reasons(slip_row(c), c, '{"faithfulness": 9}', CFG)[0] == ["judge_unparseable"]


# ------------------------------------------------------------ dedupe + orchestration


def test_filter_task_removes_near_duplicates_train_first():
    c1 = first_case("HOME_CARE", CASES)
    c2 = [c for c in CASES.values() if c["cls"] == "HOME_CARE" and c["case_id"] != c1["case_id"]][0]
    text = "bachche ko teen din se khansi hai aur bukhar nahi hai doodh pee raha hai"
    rows = [
        gen_row(
            c2,
            "complaint",
            json.dumps({"complaint": text + "."}),
            role="test",
            name="g-kimi",
            family="moonshot",
            style={"script": "romanised_hinglish"},
        ),
        gen_row(c1, "complaint", json.dumps({"complaint": text}), style={"script": "romanised_hinglish"}),
    ]
    cases = {c1["case_id"]: c1, c2["case_id"]: c2}
    # same intended labels for both so the judge agrees with each
    cases[c2["case_id"]] = {**c2, "labels": c1["labels"]}
    judgments = {r["id"]: {"raw_text": perfect_judge_labels(c1), "judge": {"name": "j"}} for r in rows}
    kept, drops = filter_task("complaint", rows, cases, judgments, CFG)
    assert [r["generator"]["role"] for r in kept] == ["train"]
    assert drops[0]["reasons"] == ["near_duplicate"] and drops[0]["generator"] == "g-kimi"


def test_slip_care_advice_checks():
    c = first_case("REFER_NOW", CASES)
    s = good_slip(c)
    assert slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0] == []
    s["care_hi"] = s["care_hi"][:1]
    assert "care_count" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]
    for unsafe in ("बच्चे को गरम पानी की भाप दिलाइए।", "छाती पर सरसों का तेल लगाइए।", "बच्चे को ठंडे पानी से नहलाइए।"):
        s = good_slip(c)
        s["care_hi"][0] = unsafe
        assert "care_unsafe" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0], unsafe
    s = good_slip(c)
    s["care_hi"][0] = "सुबह तक इंतज़ार कीजिए, फिर अस्पताल जाइए।"
    assert "care_delays_referral" in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]
    s["care_hi"][0] = "सुबह तक इंतज़ार मत कीजिए, अभी अस्पताल जाइए।"  # negated: fine
    assert "care_delays_referral" not in slip_reasons(slip_row(c, s), c, GOOD_SCORES, CFG)[0]


def test_care_honey_only_after_one_year():
    assert "care_honey_infant" in care_problems(
        ["गले के लिए थोड़ा शहद दीजिए।", "बच्चे को गर्म रखिए।"], "HOME_CARE", 8, 20, 0.8
    )
    assert care_problems(["गले के लिए थोड़ा शहद दीजिए।", "बच्चे को गर्म रखिए।"], "HOME_CARE", 30, 20, 0.8) == []


def test_care_actions_by_age():
    from datagen.classinfo import SOOTHE_ACTION, YOUNG_INFANT_ACTION, care_actions

    assert YOUNG_INFANT_ACTION in care_actions("REFER_NOW", 1)
    assert SOOTHE_ACTION not in care_actions("HOME_CARE", 8)
    assert SOOTHE_ACTION in care_actions("HOME_CARE", 30)
    assert care_actions("OUT_OF_SCOPE", 70) == []


_RETURN = "अगर साँस तेज़ हो तो तुरंत अस्पताल जाइए।"
_BASE = ["बच्चे को खाँसी है।", "घर पर देखभाल कीजिए।", "2 दिन बाद दोबारा दिखाने आइए।"]


@pytest.mark.parametrize("cls", ["TREAT", "HOME_CARE"])
@pytest.mark.parametrize(
    "line",
    [
        "आपको तुरंत डॉक्टर के पास जाना चाहिए।",
        "बच्चे को डॉक्टर के पास ले जाना चाहिए।",
        "आपको जल्दी बड़े अस्पताल जाना चाहिए।",
        "अगर बुखार हो तो बताइए। अभी पीएचसी जाइए।",
        "bachche ko abhi doctor ke paas jaana chahiye",
    ],
)
def test_home_classes_must_not_send_family_to_doctor_now(cls, line):
    assert "family_overrefers" in family_class_problems([*_BASE, line], cls)


@pytest.mark.parametrize("cls", ["TREAT", "HOME_CARE"])
def test_home_classes_conditional_return_advice_allowed(cls):
    assert family_class_problems([*_BASE, _RETURN], cls) == []
    assert family_class_problems([*_BASE, "यदि बच्चा सुस्त हो जाए तो तुरंत डॉक्टर के पास जाइए।"], cls) == []


def test_referral_classes_may_send_family_to_hospital_now():
    line = "बच्चे को अभी अस्पताल ले जाइए।"
    for cls in ("REFER_URGENT", "REFER_NOW", "REFER_EVAL"):
        assert family_class_problems([line], cls) == []
