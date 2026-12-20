import json
import sys
import types

import pytest

from saans.agents import AssessmentResult, IntakeResult
from saans.api import app
from saans.api.local import seed
from saans.models.enums import RiskClass, Speaker
from saans.models.events import SuggestionEvent, TurnEvent
from saans.models.visit import Assessment, MissingFindings, RulesSnapshot

ANM = "dev-anm-sunita"
MO = "dev-mo-mehta"


class Api:
    def __init__(self, store, ids):
        self.store = store
        self.ids = ids
        self.agents = {"done": False, "risk": RiskClass.TREAT, "assess_error": None}

    def call(self, method, path, body=None, who=ANM, query=None):
        event = {
            "rawPath": path,
            "requestContext": {
                "http": {"method": method},
                "authorizer": {"jwt": {"claims": {"sub": who}}} if who else {},
            },
            "queryStringParameters": query,
            "body": json.dumps(body) if body is not None else None,
        }
        out = app.handler(event, None)
        return out["statusCode"], json.loads(out["body"])

    def start_visit(self, child="child Aarav childId"):
        status, v = self.call("POST", "/visits", {"childId": self.ids[child]})
        assert status == 201, v
        return v["visitId"]

    def add_suggestions(self, visit_id, text="teen din, jhatke"):
        """A caregiver turn with two pending suggestions, as the talking agent stores them."""
        visit = self.store.get_visit(visit_id)
        turn = TurnEvent(visit_id=visit_id, speaker=Speaker.CAREGIVER, text_hi=text)
        chips = [
            SuggestionEvent(
                visit_id=visit_id, label="cough_days", value=3, quote="teen din", turn_ref=turn.event_id
            ),
            SuggestionEvent(
                visit_id=visit_id,
                label="danger_signs.convulsions",
                value=True,
                quote="jhatke",
                turn_ref=turn.event_id,
            ),
        ]
        self.store.save_visit(visit, events=[turn, *chips])
        return [{"eventId": c.event_id, "label": c.label} for c in chips]

    def fill_required(self, visit_id):
        for field, value in (
            ("breathRate", 52),
            ("spo2", 96),
            ("tempC", 38.4),
            ("weightKg", 13.2),
            ("coughDays", 4),
        ):
            status, body = self.call(
                "PATCH", f"/visits/{visit_id}/findings", {"field": field, "value": value, "source": "MANUAL"}
            )
            assert status == 200, body


@pytest.fixture
def api(store, monkeypatch):
    ids = seed(store)
    app.set_store(store)
    a = Api(store, ids)

    def run_intake_turn(visit, child, caregiver, history, caregiver_text, model):
        events = []
        if caregiver_text:
            events.append(
                TurnEvent(visit_id=visit.visit_id, speaker=Speaker.CAREGIVER, text_hi=caregiver_text)
            )
            events.append(
                SuggestionEvent(visit_id=visit.visit_id, label="cough_days", value=3, quote="teen din")
            )
            events.append(
                SuggestionEvent(
                    visit_id=visit.visit_id, label="danger_signs.convulsions", value=True, quote="jhatke"
                )
            )
        events.append(
            TurnEvent(
                visit_id=visit.visit_id,
                speaker=Speaker.AGENT,
                text_hi="बुखार कब से है?",
                target_fact="temp_c",
            )
        )
        done = a.agents["done"]
        # Like the real agent: it owns visit.intake.
        if not done and "temp_c" not in visit.intake.asked_facts:
            visit.intake.asked_facts.append("temp_c")
        visit.intake.missing_facts = visit.findings.missing(visit.age_months)
        visit.intake.turns += 1
        visit.intake.done = done
        return IntakeResult(events, None if done else "बुखार कब से है?", None if done else "temp_c", done)

    def run_assessment(visit, child, model, **deps):
        if a.agents["assess_error"]:
            raise MissingFindings(a.agents["assess_error"])
        return AssessmentResult(
            rules=RulesSnapshot(risk_class=a.agents["risk"], fired_rules=[], rules_version="t1"),
            assessment=Assessment(
                protocol_condition="pneumonia",
                nurse_explanation="n",
                mo_note="m",
                family_hi=["x", "x2", "x3", "x4"],
                care_hi=["y", "y2"],
                slip_status="ok",
                writer_model_id="fake",
                model_id="fake",
                prompt_version="p1",
                latency_ms=12,
            ),
        )

    modules = {
        "saans.agents.intake": types.SimpleNamespace(run_intake_turn=run_intake_turn),
        "saans.agents.assessment": types.SimpleNamespace(
            run_assessment=run_assessment, default_deps=lambda: {}
        ),
        "saans.llm.factory": types.SimpleNamespace(
            get_model_client=lambda: object(), get_clinical_client=lambda: None
        ),
    }
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)
    yield a
    app.set_store(None)
