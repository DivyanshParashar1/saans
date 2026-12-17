import importlib.util
import sys
from pathlib import Path

from saans.models import enums

ENGINE = Path(__file__).resolve().parents[2] / "datagen" / "rules" / "engine.py"


def _engine():
    spec = importlib.util.spec_from_file_location("rules_engine", ENGINE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_sign_codes_match_rules_engine():
    eng = _engine()
    assert {s.value for s in enums.DangerSign} == set(eng.DANGER_SIGNS)
    assert {s.value for s in enums.RedFlag} == set(eng.RED_FLAGS)
    assert {s.value for s in enums.InfantSign} == set(eng.INFANT_SIGNS)
    assert {c.value for c in enums.ConditionCode} == set(eng.CONDITIONS_FOR_CAUTION)
    assert {c.value for c in enums.RiskClass} == {c.value for c in eng.RiskClass}
