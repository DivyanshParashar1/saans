"""Structured case sampler: findings + history + the labels a mother could report.

Every case is labelled by the production rules engine. Class targets are stratified and
~30% of cases are deliberate boundary cases. Everything is seeded and deterministic.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, field
from typing import Any

from datagen.classinfo import ALL_CLASSES, CLASSES_ORDERED, LABEL_KEYS
from rules import (
    CONDITIONS_FOR_CAUTION,
    Findings,
    apply_history_caution,
    classify,
    fast_breathing_threshold,
)

OOS_FRACTION = 0.03

NAMES_BOY = {
    "north": ["Aarav", "Rohan", "Vivaan", "Aryan", "Kabir", "Ayush", "Harsh", "Krish"],
    "east": ["Abhijit", "Biswajit", "Subham", "Rahul", "Sourav", "Anil", "Prasant", "Pintu"],
    "west": ["Dhruv", "Jay", "Kavan", "Mahesh", "Ramesh", "Deepak", "Bhavesh", "Hitesh"],
    "central": ["Ankit", "Shivam", "Gaurav", "Mohit", "Raju", "Sonu", "Golu", "Nitesh"],
}
NAMES_GIRL = {
    "north": ["Anaya", "Riya", "Priya", "Kavya", "Pooja", "Neha", "Simran", "Khushi"],
    "east": ["Puja", "Mamoni", "Rupa", "Sneha", "Moumita", "Pinky", "Rani", "Munni"],
    "west": ["Diya", "Kinjal", "Jiya", "Hetal", "Meera", "Nisha", "Sejal", "Bhavna"],
    "central": ["Sapna", "Anjali", "Guddi", "Radha", "Sita", "Laxmi", "Komal", "Chanda"],
}
MOTHER_NAMES = {
    "north": ["Sunita", "Kamla", "Geeta", "Savitri", "Rekha", "Mamta", "Sarita", "Poonam"],
    "east": ["Basanti", "Sabita", "Jyoti", "Malati", "Kanchan", "Parvati", "Sumitra", "Rina"],
    "west": ["Lata", "Shobha", "Hansa", "Manisha", "Kokila", "Vandana", "Sangita", "Pushpa"],
    "central": ["Phoolwati", "Rampyari", "Shanti", "Meena", "Durga", "Kalawati", "Bimla", "Sheela"],
}
REGIONS = list(NAMES_BOY)

IRRELEVANT_TOPICS = [
    "chulhe ka dhuan ghar mein bahut hota hai",
    "baarish mein bheeg gaya tha kal",
    "pados ke bachche ko bhi khansi thi",
    "dawai ki dukaan door hai gaon se",
    "bachche ke papa shehar mein kaam karte hain",
    "raat ko thand bahut padti hai",
    "ghar mein dada ji ko bhi khansi rehti hai",
    "kal mele mein gaye the",
]

CONDITIONS = sorted(CONDITIONS_FOR_CAUTION)


@dataclass
class Case:
    case_id: str
    pool: str  # train | test
    target_class: str
    cls: str
    discuss_with_mo: bool
    boundary: bool
    boundary_kind: str | None
    child_name: str
    sex: str  # M | F
    mother_name: str
    region: str
    findings: dict[str, Any]
    history: list[str]
    fever_days: int
    true_signs: dict[str, Any]
    labels: dict[str, Any]
    irrelevant_topics: list[str]
    fired: list[dict[str, Any]]
    seed: int
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ------------------------------------------------------------------ vitals helpers


def median_weight(age_months: int) -> float:
    if age_months <= 12:
        return 3.3 + 0.52 * age_months
    return 9.5 + 0.17 * (age_months - 12)


def _normal_breath(rng: random.Random, age: int) -> int:
    """A breath rate that is NOT fast for the age."""
    thr = fast_breathing_threshold(age)
    lo = 32 if age < 2 else 28 if age < 12 else 22
    return rng.randint(lo, thr - 5)


def _fast_breath(rng: random.Random, age: int) -> int:
    return fast_breathing_threshold(age) + rng.choice([0, 1, 2, 3, 5, 8, 12, 16, 20])


def _base(rng: random.Random, age: int) -> dict[str, Any]:
    """Benign findings for the age: no signs, normal vitals, cough < 14 days."""
    weight = round(median_weight(age) * rng.uniform(0.88, 1.12), 1)
    if age < 2:
        temp = round(rng.uniform(36.2, 37.3), 1)
    else:
        temp = round(
            rng.choice([rng.uniform(36.4, 37.4), rng.uniform(36.4, 37.4), rng.uniform(37.5, 39.2)]), 1
        )
    return {
        "age_months": age,
        "weight_kg": max(weight, 2.0),
        "temp_c": temp,
        "spo2": rng.randint(94, 99),
        "breath_rate": _normal_breath(rng, age),
        "cough_days": rng.randint(1, 12),
        "chest_indrawing": False,
        "danger_signs": set(),
        "red_flags": set(),
        "infant_signs": set(),
    }


def _pick_age(rng: random.Random, lo: int = 0, hi: int = 59) -> int:
    for _ in range(50):
        r = rng.random()
        age = rng.randint(0, 1) if r < 0.15 else rng.randint(2, 11) if r < 0.55 else rng.randint(12, 59)
        if lo <= age <= hi:
            return age
    return rng.randint(lo, hi)


def _finalize(f: dict[str, Any]) -> dict[str, Any]:
    """Make infant_signs.abnormal_temperature consistent with temperature (<2 months)."""
    if f["age_months"] < 2:
        abnormal = f["temp_c"] >= 37.5 or f["temp_c"] < 35.9
        if abnormal:
            f["infant_signs"].add("abnormal_temperature")
        else:
            f["infant_signs"].discard("abnormal_temperature")
    return f


def _low_spo2(rng: random.Random) -> int:
    return rng.randint(80, 92)


def _severity_extras(rng: random.Random, f: dict[str, Any]) -> None:
    """Sprinkle additional abnormal-but-plausible findings on severe cases."""
    if rng.random() < 0.4:
        f["breath_rate"] = _fast_breath(rng, f["age_months"])
    if rng.random() < 0.3:
        f["spo2"] = _low_spo2(rng)
    if rng.random() < 0.3:
        f["chest_indrawing"] = True
    if rng.random() < 0.3:
        f["temp_c"] = round(rng.uniform(38.0, 40.2), 1)


# ------------------------------------------------------------------ class builders


def _build_refer_urgent(rng: random.Random, boundary: bool) -> tuple[dict[str, Any], str | None]:
    f = _base(rng, _pick_age(rng))
    flags = ["gasping_or_irregular_breathing", "cold_hands_and_feet", "altered_sensorium", "cyanosis"]
    if boundary:
        f["red_flags"] = {rng.choice(flags)}
        return f, "single_red_flag"
    f["red_flags"] = set(rng.sample(flags, rng.choice([1, 1, 2, 3])))
    if "cyanosis" in f["red_flags"]:
        f["spo2"] = rng.randint(78, 90)
    if rng.random() < 0.5:
        f["danger_signs"] = set(
            rng.sample(["cannot_drink_or_feed", "lethargic_or_unconscious", "convulsions"], 1)
        )
    _severity_extras(rng, f)
    return f, None


def _build_refer_now(rng: random.Random, boundary: bool) -> tuple[dict[str, Any], str | None]:
    if boundary:
        kind = rng.choice(["spo2_92", "infant_rate60", "single_danger_sign", "indrawing_only"])
        if kind == "spo2_92":
            f = _base(rng, _pick_age(rng, 2, 59))
            f["spo2"] = 92
        elif kind == "infant_rate60":
            f = _base(rng, rng.choice([0, 1, 1]))
            f["breath_rate"] = 60
        elif kind == "single_danger_sign":
            f = _base(rng, _pick_age(rng, 2, 59))
            f["danger_signs"] = {
                rng.choice(["vomits_everything", "stridor_when_calm", "lethargic_or_unconscious"])
            }
        else:
            f = _base(rng, _pick_age(rng, 2, 59))
            f["chest_indrawing"] = True
        return f, kind
    sub = rng.choice(["infant", "danger", "danger", "indrawing", "spo2"])
    if sub == "infant":
        f = _base(rng, rng.randint(0, 1))
        sign = rng.choice(["rate", "indrawing", "temp", "feed", "convulsions", "movement"])
        if sign == "rate":
            f["breath_rate"] = rng.randint(60, 85)
        elif sign == "indrawing":
            f["chest_indrawing"] = True
        elif sign == "temp":
            f["temp_c"] = rng.choice([round(rng.uniform(37.6, 39.5), 1), round(rng.uniform(35.5, 35.8), 1)])
        elif sign == "feed":
            f["danger_signs"] = {"cannot_drink_or_feed"}
        elif sign == "convulsions":
            f["danger_signs"] = {"convulsions"}
        else:
            f["infant_signs"] = {"reduced_movement"}
    elif sub == "danger":
        f = _base(rng, _pick_age(rng))
        f["danger_signs"] = set(
            rng.sample(
                [
                    "cannot_drink_or_feed",
                    "vomits_everything",
                    "convulsions",
                    "lethargic_or_unconscious",
                    "stridor_when_calm",
                    "severe_malnutrition",
                ],
                rng.choice([1, 1, 2]),
            )
        )
        if "severe_malnutrition" in f["danger_signs"]:
            f["weight_kg"] = round(median_weight(f["age_months"]) * rng.uniform(0.6, 0.72), 1)
    elif sub == "indrawing":
        f = _base(rng, _pick_age(rng))
        f["chest_indrawing"] = True
    else:
        f = _base(rng, _pick_age(rng))
        f["spo2"] = _low_spo2(rng)
    _severity_extras_no_flags(rng, f)
    return f, None


def _severity_extras_no_flags(rng: random.Random, f: dict[str, Any]) -> None:
    _severity_extras(rng, f)
    f["red_flags"] = set()


def _build_treat(rng: random.Random, boundary: bool) -> tuple[dict[str, Any], str | None]:
    if boundary:
        kind = rng.choice(["age11_rate50", "age12_rate40", "age2_rate50", "age59_rate40", "spo2_93_treat"])
        age = {"age11_rate50": 11, "age12_rate40": 12, "age2_rate50": 2, "age59_rate40": 59}.get(kind)
        age = age if age is not None else _pick_age(rng, 2, 59)
        f = _base(rng, age)
        f["breath_rate"] = fast_breathing_threshold(age)
        if kind == "spo2_93_treat":
            f["spo2"] = 93
            f["breath_rate"] += rng.randint(0, 6)
        return f, kind
    f = _base(rng, _pick_age(rng, 2, 59))
    f["breath_rate"] = _fast_breath(rng, f["age_months"])
    if rng.random() < 0.25:
        f["cough_days"] = rng.randint(14, 30)  # long cough does not override fast breathing
    return f, None


def _build_home_care(rng: random.Random, boundary: bool) -> tuple[dict[str, Any], str | None]:
    if boundary:
        kind = rng.choice(
            [
                "age11_rate49",
                "age12_rate39",
                "age1_rate59",
                "age59_normal",
                "age2_rate49",
                "spo2_93",
                "cough_13",
            ]
        )
        age = {
            "age11_rate49": 11,
            "age12_rate39": 12,
            "age1_rate59": 1,
            "age59_normal": 59,
            "age2_rate49": 2,
        }.get(kind)
        f = _base(rng, age if age is not None else _pick_age(rng))
        if kind in ("age11_rate49", "age12_rate39", "age1_rate59", "age2_rate49"):
            f["breath_rate"] = fast_breathing_threshold(f["age_months"]) - 1
        elif kind == "spo2_93":
            f["spo2"] = 93
        elif kind == "cough_13":
            f["cough_days"] = 13
        if f["age_months"] < 2:
            f["temp_c"] = round(rng.uniform(36.2, 37.3), 1)
        return f, kind
    return _base(rng, _pick_age(rng)), None


def _build_refer_eval(rng: random.Random, boundary: bool) -> tuple[dict[str, Any], str | None]:
    f = _base(rng, _pick_age(rng))
    if boundary:
        kind = rng.choice(["cough_14", "cough_14", "cough_14_rate_below", "spo2_93"])
        f["cough_days"] = 14
        if kind == "cough_14_rate_below":
            f["breath_rate"] = fast_breathing_threshold(f["age_months"]) - 1
        elif kind == "spo2_93":
            f["spo2"] = 93
        return f, kind
    f["cough_days"] = rng.choice([14, 15, 18, 21, 28, 30, 45])
    return f, None


def _build_oos(rng: random.Random, boundary: bool) -> tuple[dict[str, Any], str | None]:
    age = 60 if boundary else rng.randint(60, 120)
    f = _base(rng, 12)
    f.update(
        age_months=age, weight_kg=round(median_weight(59) + 0.17 * (age - 59) * rng.uniform(0.9, 1.1), 1)
    )
    return f, "age60" if boundary else None


_BUILDERS = {
    "REFER_URGENT": _build_refer_urgent,
    "REFER_NOW": _build_refer_now,
    "TREAT": _build_treat,
    "HOME_CARE": _build_home_care,
    "REFER_EVAL": _build_refer_eval,
    "OUT_OF_SCOPE": _build_oos,
}


def build_findings(rng: random.Random, target: str, boundary: bool) -> tuple[Findings, str | None]:
    """Sample findings that the rules engine classifies as `target` (rejection sampling)."""
    for _ in range(200):
        raw, kind = _BUILDERS[target](rng, boundary)
        raw = _finalize(raw)
        f = Findings.from_dict({**raw, "danger_signs": raw["danger_signs"], "red_flags": raw["red_flags"]})
        if classify(f).cls.value == target:
            return f, kind
    raise RuntimeError(f"could not sample findings for {target} (boundary={boundary})")


# ------------------------------------------------------------------ labels


def derive_true_signs(rng: random.Random, f: Findings, fever_days: int) -> dict[str, Any]:
    """What is actually true about the child, in terms of the 10 extraction labels."""
    fever = f.temp_c >= (37.5 if f.age_months < 2 else 38.0) or fever_days > 0
    return {
        "fast_breathing": f.breath_rate >= fast_breathing_threshold(min(f.age_months, 59)),
        "difficult_breathing": bool(
            f.chest_indrawing
            or "gasping_or_irregular_breathing" in f.red_flags
            or "stridor_when_calm" in f.danger_signs
            or (f.spo2 <= 92 and rng.random() < 0.5)
        ),
        "not_feeding": "cannot_drink_or_feed" in f.danger_signs,
        "vomiting_everything": "vomits_everything" in f.danger_signs,
        "convulsions": "convulsions" in f.danger_signs,
        "drowsy": "lethargic_or_unconscious" in f.danger_signs or "altered_sensorium" in f.red_flags,
        "fever": fever,
        "cough_days": f.cough_days,
        "noisy_breathing": "stridor_when_calm" in f.danger_signs,
        "blue_lips": "cyanosis" in f.red_flags,
    }


def derive_reported_labels(rng: random.Random, true_signs: dict[str, Any]) -> dict[str, Any]:
    """What the mother's complaint asserts: true / false (explicitly denied) / null (not mentioned)."""
    labels: dict[str, Any] = {k: None for k in LABEL_KEYS}
    for k in LABEL_KEYS:
        if k == "cough_days":
            labels[k] = true_signs[k] if rng.random() < 0.8 else None
        elif true_signs[k]:
            labels[k] = True if rng.random() < 0.75 else None
        else:
            labels[k] = False if rng.random() < 0.2 else None
    # A complaint must assert something: force a few labels if too sparse.
    order = ["cough_days", "fever", "fast_breathing", "difficult_breathing"] + list(LABEL_KEYS)
    for k in order:
        if sum(v is not None for v in labels.values()) >= 2:
            break
        if labels[k] is None:
            labels[k] = true_signs[k] if k == "cough_days" else bool(true_signs[k])
    return labels


# ------------------------------------------------------------------ sampling


def _class_plan(
    n: int, rng: random.Random, boundary_fraction: float, test_fraction: float
) -> list[tuple[str, bool, str]]:
    """List of (class, boundary?, pool) with stratified counts, shuffled."""
    n_oos = round(OOS_FRACTION * n)
    rest = n - n_oos
    base, extra = divmod(rest, len(CLASSES_ORDERED))
    counts = {c: base + (1 if i < extra else 0) for i, c in enumerate(CLASSES_ORDERED)}
    counts["OUT_OF_SCOPE"] = n_oos
    plan: list[tuple[str, bool, str]] = []
    for cls in ALL_CLASSES:
        c = counts[cls]
        n_boundary = round(boundary_fraction * c)
        n_test = round(test_fraction * c)
        if test_fraction > 0 and c >= 3:
            n_test = max(n_test, 1)
        pools = ["test"] * n_test + ["train"] * (c - n_test)
        rng.shuffle(pools)
        for i in range(c):
            plan.append((cls, i < n_boundary, pools[i]))
    rng.shuffle(plan)
    return plan


def sample_cases(
    n: int,
    seed: int = 42,
    *,
    test_fraction: float = 0.15,
    boundary_fraction: float = 0.30,
    history_fraction: float = 0.25,
) -> list[Case]:
    plan_rng = random.Random(f"plan:{seed}")
    plan = _class_plan(n, plan_rng, boundary_fraction, test_fraction)
    cases: list[Case] = []
    for i, (target, boundary, pool) in enumerate(plan):
        case_seed = random.Random(f"seed:{seed}:{i}").randrange(2**31)
        rng = random.Random(case_seed)
        f, kind = build_findings(rng, target, boundary)

        region = rng.choice(REGIONS)
        sex = rng.choice(["M", "F"])
        name = rng.choice((NAMES_BOY if sex == "M" else NAMES_GIRL)[region])
        mother = rng.choice(MOTHER_NAMES[region])

        hist_p = 0.4 if target == "TREAT" else history_fraction
        history = sorted(rng.sample(CONDITIONS, rng.choice([1, 1, 2]))) if rng.random() < hist_p else []

        res = apply_history_caution(classify(f), history)
        warm = f.temp_c >= (37.5 if f.age_months < 2 else 38.0)
        fever_days = rng.randint(1, 5) if warm or rng.random() < 0.1 else 0
        true_signs = derive_true_signs(rng, f, fever_days)
        labels = derive_reported_labels(rng, true_signs)
        topics = rng.sample(IRRELEVANT_TOPICS, rng.choice([0, 0, 1, 1, 2]))

        cases.append(
            Case(
                case_id=f"c{seed}-{i:06d}",
                pool=pool,
                target_class=target,
                cls=res.cls.value,
                discuss_with_mo=res.discuss_with_mo,
                boundary=boundary,
                boundary_kind=kind if boundary else None,
                child_name=name,
                sex=sex,
                mother_name=mother,
                region=region,
                findings=f.to_dict(),
                history=history,
                fever_days=fever_days,
                true_signs=true_signs,
                labels=labels,
                irrelevant_topics=topics,
                fired=[h.to_dict() for h in res.fired],
                seed=case_seed,
            )
        )
    assert all(c.cls == c.target_class for c in cases)
    return cases


def class_counts(cases: list[Case]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in cases:
        out[c.cls] = out.get(c.cls, 0) + 1
    return out


def expected_min_share(n: int) -> int:
    return math.floor(n * (1 - OOS_FRACTION) / len(CLASSES_ORDERED))
