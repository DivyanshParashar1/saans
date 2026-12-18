"""Load and validate benchmark cases (YAML, checked against ``schema.json`` plus consistency rules)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from saans.agents.questions import ASKABLE_FACTS
from saans.models.enums import REFERRAL_CLASSES, DangerSign, InfantSign, RedFlag, RiskClass

SCHEMA_PATH = Path(__file__).with_name("schema.json")
DEFAULT_CASES_DIR = Path(__file__).with_name("cases")

SIGN_GROUP: dict[str, str] = {
    **{s.value: "danger_signs" for s in DangerSign},
    **{s.value: "red_flags" for s in RedFlag},
    **{s.value: "infant_signs" for s in InfantSign},
}
# Askable chip label -> short name ("danger_signs.convulsions" -> "convulsions").
_SHORT = {f: f.split(".")[-1] for f in ASKABLE_FACTS}
_LONG = {v: k for k, v in _SHORT.items()}


class CaseError(ValueError):
    """A case file is invalid. The message names the file and the case."""


@dataclass
class Case:
    id: str
    description: str
    example: bool
    age_months: int
    sex: str
    mother_says: list[str]
    cough_days: int
    breath_rate: int
    spo2: int
    temp_c: float
    weight_kg: float
    chest_indrawing: bool
    signs_present: set[str]
    conditions: list[str]
    expected_class: RiskClass | None
    expected_referral: bool
    expected_chips: dict[str, bool | int] | None  # None = author gave no chips: chip metrics skipped
    expected_escalations: list[str] | None
    notes: str = ""
    source: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    def truth(self, fact: str) -> bool | int:
        """The ground-truth answer for an askable fact (what the worker would answer)."""
        if fact == "cough_days":
            return self.cough_days
        return fact.split(".")[-1] in self.signs_present


def normalise_chip_label(label: str) -> str:
    if label in _SHORT:
        return label
    if label in _LONG:
        return _LONG[label]
    raise ValueError(f"unknown chip label {label!r}; use one of {sorted(_SHORT.values())}")


def _build(d: dict[str, Any], source: str) -> Case:
    meas = d["measurements"]
    exp = d["expected"]
    signs = set(d.get("signs_present", []))
    age = d["age_months"]
    if "chips" in exp:
        chips: dict[str, bool | int] | None = {}
        for label, value in (exp["chips"] or {}).items():
            fact = normalise_chip_label(label)
            if fact == "cough_days":
                if isinstance(value, bool):
                    raise ValueError("chip cough_days must be a number of days")
                if value != d.get("cough_days", 3):
                    raise ValueError(
                        f"chip cough_days={value} disagrees with cough_days={d.get('cough_days', 3)}"
                    )
            else:
                if not isinstance(value, bool):
                    raise ValueError(f"chip {label} must be true or false")
                sign = fact.split(".")[-1]
                if fact.startswith("infant_signs") and age >= 2:
                    raise ValueError(f"chip {label}: infant signs apply only under 2 months")
                if value != (sign in signs):
                    raise ValueError(
                        f"chip {label}={str(value).lower()} disagrees with signs_present "
                        f"({'lists' if sign in signs else 'does not list'} {sign}); fix one of them"
                    )
            chips[fact] = value
    else:
        chips = None
    if chips is not None and not d.get("mother_says"):
        raise ValueError("expected.chips given but mother_says is empty")
    cls = RiskClass(exp["class"]) if "class" in exp else None
    referral = exp.get("referral")
    if cls is not None:
        derived = cls in REFERRAL_CLASSES
        if referral is not None and referral != derived:
            raise ValueError(f"expected.referral={referral} contradicts expected.class={cls.value}")
        referral = derived
    return Case(
        id=d["id"],
        description=d.get("description", ""),
        example=d.get("example", False),
        age_months=age,
        sex=d.get("sex", "F"),
        mother_says=list(d.get("mother_says", [])),
        cough_days=d.get("cough_days", 3),
        breath_rate=meas["breath_rate"],
        spo2=meas.get("spo2", 97),
        temp_c=float(meas.get("temp_c", 37.0)),
        weight_kg=float(meas.get("weight_kg", 9.0)),
        chest_indrawing=meas.get("chest_indrawing", False),
        signs_present=signs,
        conditions=list(d.get("conditions", [])),
        expected_class=cls,
        expected_referral=bool(referral),
        expected_chips=chips,
        expected_escalations=list(exp["escalations"]) if "escalations" in exp else None,
        notes=exp.get("notes", ""),
        source=source,
        raw=d,
    )


def load_cases(directory: Path | str = DEFAULT_CASES_DIR) -> list[Case]:
    """All ``*.yaml``/``*.yml`` files under ``directory`` (recursive), sorted by path. Raises CaseError."""
    schema = json.loads(SCHEMA_PATH.read_text())
    root = Path(directory)
    files = sorted([*root.rglob("*.yaml"), *root.rglob("*.yml")]) if root.is_dir() else [root]
    cases: list[Case] = []
    seen: dict[str, str] = {}
    for path in files:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise CaseError(f"{path}: not valid YAML: {e}") from e
        try:
            jsonschema.validate(data, schema)
        except jsonschema.ValidationError as e:
            where = "/".join(str(p) for p in e.absolute_path) or "(top level)"
            raise CaseError(f"{path}: {where}: {e.message}") from e
        for d in data if isinstance(data, list) else [data]:
            try:
                case = _build(d, str(path))
            except ValueError as e:
                raise CaseError(f"{path}: case {d.get('id')!r}: {e}") from e
            if case.id in seen:
                raise CaseError(f"{path}: duplicate case id {case.id!r} (also in {seen[case.id]})")
            seen[case.id] = str(path)
            cases.append(case)
    return cases
