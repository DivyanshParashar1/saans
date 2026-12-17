import json
from datetime import date

from boto3.dynamodb.types import TypeSerializer

from saans.models.enums import (
    DangerSign,
    FindingSource,
    FollowUpOutcome,
    MoDiagnosis,
    MoDisposition,
    RiskClass,
    Sex,
    SuggestionStatus,
    VisitStatus,
    WorkerRole,
)
from saans.models.events import SuggestionEvent
from saans.models.people import Caregiver, Child, Consent, ConsentScopes, HealthWorker, Place
from saans.models.visit import (
    Assessment,
    Complaint,
    FiredRule,
    FollowUp,
    Measured,
    MoReview,
    RulesSnapshot,
    Visit,
)

BUCKET = "saans-data-test"
SECRET = "test-hmac-secret"
PII = ["Kavita", "Devi", "कविता", "Aarav", "आरव", "Rampur", "Sitapur", "9876543210", "W-NURSE-77", "F-SC-99"]


def keys(s3) -> list[str]:
    return [o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET).get("Contents", [])]


def read(s3, key) -> dict:
    return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())


class World:
    def __init__(self, store):
        self.store = store
        self.worker = HealthWorker(
            worker_id="W-NURSE-77",
            phone="9000000001",
            name="Sunita",
            role=WorkerRole.ANM,
            facility_id="F-SC-99",
        )
        self.caregiver = Caregiver(
            phone="9876543210",
            name="Kavita Devi",
            name_hi="कविता देवी",
            place=Place(village="Rampur", block="Sitapur", district="Lucknow", state="UP"),
            registered_by_worker_id="W-NURSE-77",
            registered_at_facility_id="F-SC-99",
        )
        self.child = Child(
            caregiver_id=self.caregiver.caregiver_id,
            name="Aarav",
            name_hi="आरव",
            sex=Sex.M,
            date_of_birth=date(2026, 1, 15),
        )
        self.consent = Consent(
            caregiver_id=self.caregiver.caregiver_id,
            child_ids=[self.child.child_id],
            scopes=ConsentScopes(care_record=True, training_use=True),
            version="1",
            method="THUMBPRINT",
            witness_worker_id="W-NURSE-77",
        )
        store.put_worker(self.worker)
        store.put_caregiver(self.caregiver)
        store.put_child(self.child)
        store.put_consent(self.consent)

    def visit(self, on=date(2026, 12, 10), consent=True, status=VisitStatus.ASSESSED, pii_text=True) -> Visit:
        v = self.store.start_visit(self.child, self.worker, self.consent if consent else None, on=on)
        v.complaint = Complaint(
            transcript="Kavita ji: Aarav ko khansi hai, Rampur se. Number 98765 43210. बच्चा आरव"
            if pii_text
            else "khansi",
        )
        v.findings.breath_rate = Measured(value=52, source=FindingSource.COUNTED, by="W-NURSE-77")
        v.findings.danger_signs[DangerSign.CONVULSIONS] = Measured(
            value=False, source=FindingSource.CAREGIVER_ANSWER, by="W-NURSE-77"
        )
        v.rules = RulesSnapshot(
            risk_class=RiskClass.TREAT,
            fired_rules=[
                FiredRule(order=3, id="r3", reason_en="fast breathing", reason_hi="तेज़", source="IMNCI")
            ],
            rules_version="rules-1",
        )
        v.assessment = Assessment(
            protocol_condition="pneumonia",
            nurse_explanation="Aarav has fast breathing",
            mo_note="Kavita ji brought him",
            family_hi=["Kavita ji, दवा दें"],
            care_hi=["ORS"],
            model_id="medgemma",
            prompt_version="p1",
        )
        v.status = status
        self.store.save_visit(v)
        return v

    def suggest(self, v, status=SuggestionStatus.CONFIRMED, label="cough_days"):
        e = SuggestionEvent(
            visit_id=v.visit_id,
            label=label,
            value=3,
            quote="Aarav 3 din se",
            status=status,
            decided_by="W-NURSE-77",
        )
        self.store.add_event(e)
        return e

    def review(self, v):
        v = self.store.get_visit(v.visit_id)
        v.mo_review = MoReview(
            mo_worker_id="W-NURSE-77",
            diagnosis=MoDiagnosis.PNEUMONIA,
            disposition=MoDisposition.TREATED_SENT_HOME,
        )
        v.follow_up = FollowUp(due_date=date(2026, 12, 12), outcome=FollowUpOutcome.BETTER)
        return self.store.save_visit(v)


_ser = TypeSerializer()


def _img(item: dict) -> dict:

    return {k: _ser.serialize(v) for k, v in item.items()}


def visit_record(v: Visit, name="MODIFY", table="visits", seq="1") -> dict:
    from saans.db.codec import to_item

    item = to_item(v)
    img = _img(item)
    d = {"SequenceNumber": seq, "Keys": {"visitId": {"S": v.visit_id}}}
    d["OldImage" if name == "REMOVE" else "NewImage"] = img
    return {
        "eventName": name,
        "eventSourceARN": f"arn:aws:dynamodb:ap-southeast-2:1:table/saans-test-{table}/stream/2026",
        "dynamodb": d,
    }


def event_record(visit_id: str, seq="2", arn_table="visit_events") -> dict:
    return {
        "eventName": "INSERT",
        "eventSourceARN": f"arn:aws:dynamodb:ap-southeast-2:1:table/saans-test-{arn_table}/stream/2026",
        "dynamodb": {
            "SequenceNumber": seq,
            "Keys": {"visitId": {"S": visit_id}, "sk": {"S": "SUGGESTION#x"}},
        },
    }
