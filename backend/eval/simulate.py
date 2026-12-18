"""Run one case through the real pipeline: intake -> (simulated worker) -> findings -> rules -> assessment.

The simulated worker confirms a chip only when it matches the case's expected chips (or, when the author gave
no chips, the ground truth) and dismisses the rest. Every fact still unanswered afterwards is answered from the
case, as the worker would on asking the mother or examining the child: signs the author did not list are NO.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any

from eval.cases import Case
from saans.agents.assessment import run_assessment, run_rules
from saans.agents.intake import run_intake_turn
from saans.models.enums import (
    REFERRAL_CLASSES,
    ConditionCode,
    ConditionSource,
    DangerSign,
    FindingSource,
    InfantSign,
    RedFlag,
    RiskClass,
    Sex,
    SuggestionStatus,
)
from saans.models.events import SuggestionEvent
from saans.models.people import Caregiver, Child, Condition, Place
from saans.models.visit import Findings, Measured, MissingFindings, Visit

VISIT_DATE = date(2026, 12, 17)
API_GATEWAY_LIMIT_S = 30.0


def call_kind(system: str) -> str:
    if "extract danger signs" in system:
        return "intake_extract"
    if "referral slip" in system:
        return "assessment_slip"
    return "other"


class TimedModel:
    """Wraps a ModelClient and records the wall time of every call."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.model_id = inner.model_id
        self.calls: list[dict[str, Any]] = []

    def generate(self, system, messages, max_tokens, temperature=0.0):
        t0 = time.perf_counter()
        ok = True
        try:
            return self.inner.generate(system, messages, max_tokens, temperature)
        except Exception:
            ok = False
            raise
        finally:
            self.calls.append({"kind": call_kind(system), "ms": (time.perf_counter() - t0) * 1000, "ok": ok})


def _same(a: Any, b: Any) -> bool:
    return type(a) is type(b) and a == b


def _meas(value: Any, source: FindingSource = FindingSource.WORKER_OBSERVED) -> Measured:
    return Measured(value=value, source=source, by="eval-worker")


def _set_fact(findings: Findings, fact: str, value: Any, source: FindingSource) -> None:
    if fact == "cough_days":
        findings.cough_days = _meas(value, source)
        return
    group, _, name = fact.partition(".")
    key = {"danger_signs": DangerSign, "red_flags": RedFlag, "infant_signs": InfantSign}[group](name)
    getattr(findings, group)[key] = _meas(value, source)


def _make_people(case: Case) -> tuple[Child, Caregiver]:
    months = VISIT_DATE.year * 12 + VISIT_DATE.month - 1 - case.age_months
    dob = date(months // 12, months % 12 + 1, 1)
    child = Child(
        child_id="eval-child",
        caregiver_id="eval-cg",
        name="Child",
        name_hi="बच्चा",
        sex=Sex(case.sex),
        date_of_birth=dob,
    )
    for code in case.conditions:
        child.add_condition(Condition(code=ConditionCode(code), source=ConditionSource.HEALTH_RECORD))
    cg = Caregiver(
        caregiver_id="eval-cg",
        phone="9876543210",
        name="Mother",
        name_hi="माँ",
        place=Place(district="Kangra", state="HP"),
        registered_by_worker_id="eval-worker",
        registered_at_facility_id="eval-facility",
    )
    return child, cg


def _make_visit(case: Case) -> Visit:
    v = Visit(
        child_id="eval-child",
        caregiver_id="eval-cg",
        worker_id="eval-worker",
        facility_id="eval-facility",
        visit_date=VISIT_DATE,
        age_months=case.age_months,
    )
    f = v.findings
    f.breath_rate = _meas(case.breath_rate, FindingSource.COUNTED)
    f.spo2 = _meas(case.spo2, FindingSource.DEVICE)
    f.temp_c = _meas(case.temp_c, FindingSource.MANUAL)
    f.weight_kg = _meas(case.weight_kg, FindingSource.MANUAL)
    f.chest_indrawing = _meas(case.chest_indrawing)
    return v


def _confirm(case: Case, label: str, value: Any) -> bool:
    if case.expected_chips is not None:
        return label in case.expected_chips and _same(case.expected_chips[label], value)
    return _same(case.truth(label), value)


def _fill_from_case(visit: Visit, case: Case) -> list[str]:
    """Answer every fact still missing from the case. Returns the facts filled."""
    filled = []
    for fact in visit.findings.missing(visit.age_months):
        src = FindingSource.CAREGIVER_ANSWER if fact == "cough_days" else FindingSource.WORKER_OBSERVED
        _set_fact(visit.findings, fact, case.truth(fact), src)
        filled.append(fact)
    return filled


def _escalation_codes(result) -> list[str]:
    return sorted(e.code.value for e in result.assessment.escalations)


def simulate(case: Case, model: Any) -> dict[str, Any]:
    """Run one case. ``model`` is a ModelClient. Never raises: failures are recorded in ``error``."""
    timed = TimedModel(model)
    child, caregiver = _make_people(case)
    visit = _make_visit(case)
    requests: list[dict[str, Any]] = []
    suggestions: list[dict[str, Any]] = []
    res: dict[str, Any] = {
        "id": case.id,
        "example": case.example,
        "description": case.description,
        "age_months": case.age_months,
        "expected_class": case.expected_class.value if case.expected_class else None,
        "expected_referral": case.expected_referral,
        "expected_chips": None
        if case.expected_chips is None
        else {k: v for k, v in sorted(case.expected_chips.items())},
        "expected_escalations": case.expected_escalations,
        "model_id": timed.model_id,
        "error": None,
    }

    def timed_turn(text: str | None, history: list, turn_no: int):
        t0 = time.perf_counter()
        try:
            return run_intake_turn(visit, child, caregiver, history, text, timed)
        finally:
            requests.append({"kind": "intake_turn", "case": case.id, "turn": turn_no,
                             "ms": (time.perf_counter() - t0) * 1000})  # fmt: skip

    events: list = []
    try:
        events += timed_turn(None, events, 0).events  # the agent's greeting and first question
        for n, text in enumerate(case.mother_says, start=1):
            out = timed_turn(text, events, n)
            events += out.events
            for e in out.events:
                if not isinstance(e, SuggestionEvent):
                    continue
                ok = _confirm(case, e.label, e.value)
                e.status = SuggestionStatus.CONFIRMED if ok else SuggestionStatus.DISMISSED
                if ok:
                    _set_fact(visit.findings, e.label, e.value, FindingSource.AGENT_SUGGESTED_CONFIRMED)
                suggestions.append(
                    {
                        "turn": n,
                        "label": e.label,
                        "value": e.value,
                        "quote": e.quote,
                        "decision": e.status.value,
                    }  # fmt: skip
                )
    except Exception as ex:  # intake must never break a visit; record and carry on with the case's answers
        res["error"] = f"intake: {type(ex).__name__}: {ex}"

    # What would have happened if every suggestion had been accepted as-is (no worker check).
    raw_visit = visit.model_copy(deep=True)
    raw_visit.findings = visit.findings.model_copy(deep=True)
    _fill_from_case(raw_visit, case)  # start from the case's truth, then let raw suggestions overwrite it
    for s in suggestions:
        _set_fact(raw_visit.findings, s["label"], s["value"], FindingSource.AGENT_SUGGESTED_CONFIRMED)

    res["worker_filled"] = _fill_from_case(visit, case)
    res["suggestions"] = suggestions
    sug_pairs = sorted({(s["label"], s["value"]) for s in suggestions}, key=lambda p: (p[0], str(p[1])))
    res["predicted_chips"] = [{"label": a, "value": b} for a, b in sug_pairs]

    try:
        raw_rules, _ = run_rules(raw_visit, child)
        res["raw_class"] = raw_rules.cls.value
    except MissingFindings as ex:  # cannot happen: every fact was filled
        res["raw_class"] = None
        res["error"] = (res["error"] or "") + f" raw: {ex}"

    t0 = time.perf_counter()
    try:
        out = run_assessment(visit, child, timed, events=events)
        res.update(
            got_class=out.rules.risk_class.value,
            fired=[h.id for h in out.rules.fired_rules],
            escalations=_escalation_codes(out),
            fallback_used=out.assessment.fallback_used,
            warnings=list(out.warnings),
            assessment_latency_ms=out.assessment.latency_ms,
        )
    except Exception as ex:
        res.update(got_class=None, fired=[], escalations=[], fallback_used=None, warnings=[])
        res["error"] = (
            res["error"] + "; " if res["error"] else ""
        ) + f"assessment: {type(ex).__name__}: {ex}"
    requests.append({"kind": "assessment", "case": case.id, "turn": None,
                     "ms": (time.perf_counter() - t0) * 1000})  # fmt: skip
    res["calls"] = timed.calls
    res["requests"] = requests

    got = res["got_class"]
    res["got_referral"] = None if got is None else RiskClass(got) in REFERRAL_CLASSES
    res["missed_referral"] = case.expected_referral and not res["got_referral"]
    res["over_referral"] = (not case.expected_referral) and bool(res["got_referral"])
    res["class_match"] = None if case.expected_class is None else got == case.expected_class.value
    raw = res.get("raw_class")
    res["raw_missed_referral"] = case.expected_referral and not (raw and RiskClass(raw) in REFERRAL_CLASSES)
    return res


__all__ = ["API_GATEWAY_LIMIT_S", "TimedModel", "simulate"]
