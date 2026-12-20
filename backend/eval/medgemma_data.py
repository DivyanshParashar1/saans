"""Build synthetic examples for the MedGemma advisory call, using the live Saans contracts."""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from datetime import date
from pathlib import Path

from datagen.classinfo import CARE_ACTIONS_EN, CLASSES_ORDERED
from datagen.sampler import sample_cases
from datagen.util import write_jsonl
from saans.agents.assessment import run_rules
from saans.agents.clinical import build_case, clinical_opinion
from saans.models.enums import DangerSign, InfantSign, RedFlag
from saans.models.people import Child
from saans.models.visit import Findings, Visit

ROOT = Path(__file__).resolve().parents[2] / "datagen/data/medgemma-advisory-10k"
SPLITS = {"train": 8740, "val": 460, "test_synthetic": 800}
SEED = 20261219
CONDITION = {
    "REFER_URGENT": "Possible very severe illness with a red flag",
    "REFER_NOW": "Possible severe pneumonia or very severe illness",
    "REFER_EVAL": "Prolonged cough requiring evaluation",
    "HOME_CARE": "Cough or cold without protocol signs of pneumonia",
    "TREAT": "Suspected pneumonia",
}
PLAN = {
    "REFER_URGENT": "The protocol calls for urgent referral to a hospital with intensive care.",
    "REFER_NOW": "The protocol requires immediate referral to hospital.",
    "REFER_EVAL": "The protocol calls for referral to evaluate the prolonged cough.",
    "HOME_CARE": "The findings meet the protocol criteria for home care.",
    "TREAT": "The protocol calls for treatment and follow-up.",
}


def make_case(c):
    f = c.findings
    age = f["age_months"]
    rng = random.Random(c.seed)
    sources = {
        "weight_kg": "MANUAL",
        "temp_c": "MANUAL",
        "spo2": rng.choice(["DEVICE", "MANUAL"]),
        "breath_rate": rng.choice(["COUNTED", "MANUAL"]),
        "cough_days": "CAREGIVER_ANSWER",
        "chest_indrawing": "WORKER_OBSERVED",
    }
    measured = {k: {"value": f[k], "source": v} for k, v in sources.items()}
    for group, codes in (("danger_signs", DangerSign), ("red_flags", RedFlag), ("infant_signs", InfantSign)):
        if group == "infant_signs" and age >= 2:
            continue
        measured[group] = {
            s: {
                "value": s.value in f[group],
                "source": "CAREGIVER_ANSWER"
                if s.value in {"cannot_drink_or_feed", "vomits_everything", "convulsions"}
                else "WORKER_OBSERVED",
            }
            for s in codes
        }
    child = Child(
        child_id=c.case_id,
        caregiver_id="synthetic",
        name="synthetic",
        sex=c.sex,
        date_of_birth=date(2026 - (age + 11) // 12, (-age) % 12 + 1, 1),
        conditions=[{"code": k, "source": "CAREGIVER_REPORTED"} for k in c.history],
    )
    visit = Visit(
        visit_date=date(2026, 1, 1),
        age_months=age,
        child_id=c.case_id,
        caregiver_id="synthetic",
        worker_id="synthetic",
        facility_id="synthetic",
        findings=Findings(**measured),
    )
    rules, _ = run_rules(visit, child)
    if rules.cls.value != c.cls or child.age_months(visit.visit_date) != age:
        raise ValueError(c.case_id)
    return build_case(visit, child, rules)


def reference(case):
    cls = case["rules"]["class"]
    actions = CARE_ACTIONS_EN[cls]
    if cls in {"REFER_URGENT", "REFER_NOW"}:
        care = [actions[0], actions[1]]
        if cls == "REFER_URGENT":
            care.insert(1, actions[-1])
        if case["findings"]["danger_signs.convulsions"]["value"]:
            care.append(actions[5])
    elif cls == "REFER_EVAL":
        care = [actions[0], actions[2], actions[-1]]
    else:
        care = [actions[4], actions[-1], actions[3]]
    f = {k: v["value"] for k, v in case["findings"].items()}
    age = case["age_months"]
    age_text = "under one month" if age == 0 else "1 month" if age == 1 else f"{age} months"
    rate = f["breath_rate"]
    days = f["cough_days"]
    duration = "1 day" if days == 1 else f"{days} days"
    measurements = f"At {age_text}, the child has a respiratory rate of {rate} breaths per minute and SpO2 of {f['spo2']}%."
    if cls in {"REFER_URGENT", "REFER_NOW"}:
        trigger = case["rules"]["fired"][0]["reason_en"].replace("_", " ").replace(";", ",")
        why = f"{measurements} {trigger}"
    elif cls == "TREAT":
        why = f"At {age_text}, a respiratory rate of {rate} breaths per minute meets the fast breathing threshold for age"
    else:
        why = f"The child has had a cough for {duration} without a recorded danger sign or fast breathing. At {age_text}, the respiratory rate is {rate} breaths per minute"
    plan = PLAN[cls]
    if cls == "TREAT":
        why += f" with a cough lasting {duration}"
    if cls == "TREAT" and case["history"]:
        plan += " Discuss the recorded history with the Medical Officer."
    return {"probable_condition": CONDITION[cls], "reasoning": f"{why}. {plan}", "precautions": care}


class Replay:
    """Capture the actual serving prompt and verify the candidate passes the live parser unchanged."""

    def __init__(self, answer):
        self.answer = json.dumps(answer, ensure_ascii=False)

    def generate(self, system, messages, **kwargs):
        self.messages = [
            {"role": "system", "content": system},
            *messages,
            {"role": "assistant", "content": self.answer},
        ]
        return self.answer


def example(case, answer, meta):
    replay = Replay(answer)
    op = clinical_opinion(replay, case)
    if not op or not op.consistent_with_rules or any(getattr(op, k) != v for k, v in answer.items()):
        raise ValueError(f"Serving validation failed for {meta['case_id']}")
    return {"messages": replay.messages, "task": "clinical_opinion", "meta": meta}


def prepare():
    # Keep the project split proportions, but exclude ages where the app skips the advisory call.
    pool = sample_cases(24000, seed=SEED, test_fraction=0.08)
    seen = set()
    rows = []
    for cls in CLASSES_ORDERED:
        candidates = [c for c in pool if c.cls == cls]
        for split, n in SPLITS.items():
            count = 0
            for c in candidates:
                if (c.pool == "test") != (split == "test_synthetic"):
                    continue
                f = c.findings
                # Exclude impossible durations and conflicting signs from the reference set.
                if f["cough_days"] > 28 * (1 + f["age_months"]):
                    continue
                if "cyanosis" in f["red_flags"] and f["spo2"] >= 95:
                    continue
                if ("altered_sensorium" in f["red_flags"]) != (
                    "lethargic_or_unconscious" in f["danger_signs"]
                ):
                    continue
                fingerprint = json.dumps(f, sort_keys=True)
                if fingerprint in seen:
                    continue
                seen.add(fingerprint)
                case = make_case(c)
                meta = dict(
                    case_id=c.case_id,
                    split=split,
                    boundary=c.boundary,
                    boundary_kind=c.boundary_kind,
                    generator="saans-rules-v1",
                    **{"class": cls},
                )
                rows.append(example(case, reference(case), meta))
                count += 1
                if count == n // len(CLASSES_ORDERED):
                    break
            if count != n // len(CLASSES_ORDERED):
                raise ValueError(f"Insufficient candidates for {cls} {split}: {count}")
    random.Random(SEED).shuffle(rows)
    return rows


def case_from(row):
    text = row["messages"][1]["content"]
    return json.loads(text.split("<case>\n", 1)[1].split("\n</case>")[0])


def export(rows, dest, source):
    counts = Counter(r["meta"]["split"] for r in rows)
    if counts != SPLITS or len({r["messages"][1]["content"] for r in rows}) != len(rows):
        raise ValueError("Split counts or distinct input check failed")
    report = {
        "source": source,
        "task": "clinical_opinion",
        "synthetic": True,
        "clinically_validated": False,
        "seed": SEED,
        "total": len(rows),
        "boundary": sum(r["meta"]["boundary"] for r in rows),
        "with_history": sum(bool(case_from(r)["history"]) for r in rows),
        "files": {},
    }
    dest.mkdir(parents=True, exist_ok=True)
    for split in [*SPLITS, "all"]:
        subset = [r for r in rows if split == "all" or r["meta"]["split"] == split]
        path = dest / f"{split}.jsonl"
        tmp = path.with_suffix(".partial")
        write_jsonl(tmp, subset)
        tmp.replace(path)
        report["files"][path.name] = {
            "rows": len(subset),
            "classes": Counter(r["meta"]["class"] for r in subset),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    (dest / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    export(prepare(), ROOT / "rules_reference", "Local Saans rules and templates. No Bedrock output.")
