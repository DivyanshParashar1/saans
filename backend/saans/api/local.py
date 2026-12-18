"""Local dev server: ``python -m saans.api.local`` (port 8000, override with PORT).

Uses moto's in-memory DynamoDB with demo data and a dev auth header ``X-Dev-Worker: <workerId>`` in
place of Cognito. The agents run with whatever ``saans.llm.factory`` gives when ``MEDGEMMA_ENDPOINT``
is unset (the fake model). Nothing here touches AWS.
"""

from __future__ import annotations

import json
import os
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import boto3
from moto import mock_aws

from saans.api import app
from saans.db.repo import Store
from saans.db.tables import ALL_TABLES, create_table_kwargs
from saans.ids import today as india_today
from saans.models.enums import (
    ConsentMethod,
    FacilityType,
    Relation,
    Sex,
    Title,
    WorkerRole,
)
from saans.models.people import Caregiver, Child, Consent, ConsentScopes, Facility, HealthWorker, Place


def seed(store: Store, put_worker=None) -> dict[str, str]:
    """Demo data. ``put_worker`` (HealthWorker -> HealthWorker) lets a deployment create the sign-in
    user and return the worker with its real id; default stores the worker with its dev id."""
    put_worker = put_worker or store.put_worker
    place = Place(village="Rampur", block="Sadar", district="Sitapur", state="Uttar Pradesh")
    phc = store.put_facility(
        Facility(
            type=FacilityType.PHC,
            name="Sadar PHC",
            name_hi="सदर पीएचसी",
            place=place,
            has_icu=False,
            phone="9800000001",
        )
    )
    sub = store.put_facility(
        Facility(
            type=FacilityType.SUB_CENTRE,
            name="Rampur Sub-Centre",
            name_hi="रामपुर उप-केंद्र",
            place=place,
            referral_facility_id=phc.facility_id,
        )
    )
    anm = put_worker(
        HealthWorker(
            worker_id="dev-anm-sunita",
            phone="9811111111",
            name="Sunita",
            name_hi="सुनीता",
            title=Title.SISTER,
            role=WorkerRole.ANM,
            facility_id=sub.facility_id,
        )
    )
    mo = put_worker(
        HealthWorker(
            worker_id="dev-mo-mehta",
            phone="9822222222",
            name="Mehta",
            name_hi="मेहता",
            title=Title.DR,
            role=WorkerRole.MO,
            facility_id=phc.facility_id,
        )
    )
    mother = store.put_caregiver(
        Caregiver(
            phone="9833333333",
            name="Kavita",
            name_hi="कविता",
            relation=Relation.MOTHER,
            place=place,
            registered_by_worker_id=anm.worker_id,
            registered_at_facility_id=sub.facility_id,
        )
    )
    today = india_today()
    kids = [
        store.put_child(
            Child(
                caregiver_id=mother.caregiver_id,
                name=name,
                name_hi=name_hi,
                sex=sex,
                date_of_birth=today.replace(year=today.year - years)
                if months is None
                else _months_ago(months),
                home_facility_id=sub.facility_id,
            )
        )
        for name, name_hi, sex, years, months in (
            ("Aarav", "आरव", Sex.M, 3, None),
            ("Diya", "दिया", Sex.F, 0, 8),
        )
    ]
    consent = store.put_consent(
        Consent(
            caregiver_id=mother.caregiver_id,
            child_ids=[k.child_id for k in kids],
            scopes=ConsentScopes(care_record=True, training_use=True, follow_up_contact=True),
            version="v1",
            method=ConsentMethod.VOICE_PICTURE,
            witness_worker_id=anm.worker_id,
        )
    )
    mother.active_consent_id = consent.consent_id
    store.put_caregiver(mother)
    return {
        "ANM (Sunita) workerId": anm.worker_id,
        "MO (Mehta) workerId": mo.worker_id,
        "sub-centre facilityId": sub.facility_id,
        "PHC facilityId": phc.facility_id,
        "mother phone": mother.phone,
        "caregiverId": mother.caregiver_id,
        "child Aarav childId": kids[0].child_id,
        "child Diya childId": kids[1].child_id,
        "consentId": consent.consent_id,
    }


def _months_ago(months: int) -> date:
    today = india_today()
    total = today.year * 12 + today.month - 1 - months
    return date(total // 12, total % 12 + 1, 1)


def make_store() -> Store:
    db = boto3.resource("dynamodb", region_name="ap-southeast-2")
    for spec in ALL_TABLES:
        db.create_table(**create_table_kwargs(spec, stage="local"))
    return Store(resource=db, stage="local")


class Dev(BaseHTTPRequestHandler):
    def _serve(self):
        url = urlsplit(self.path)
        length = int(self.headers.get("content-length") or 0)
        worker = self.headers.get("X-Dev-Worker")
        event = {
            "rawPath": url.path,
            "requestContext": {
                "http": {"method": self.command},
                "authorizer": {"jwt": {"claims": {"sub": worker}}} if worker else {},
            },
            "queryStringParameters": dict(parse_qsl(url.query)) or None,
            "body": self.rfile.read(length).decode() if length else None,
        }
        out = app.handler(event, None)
        body = out["body"].encode()
        self.send_response(out["statusCode"])
        for k, v in out["headers"].items():
            self.send_header(k, v)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "content-type, x-dev-worker")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.end_headers()

    do_GET = do_POST = do_PATCH = _serve

    def log_message(self, fmt, *args):
        print(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}")


def main() -> None:
    from saans.envfile import load_env_file

    load_env_file()  # backend/.env: CHAT_PROVIDER, CHAT_MODEL, OPENROUTER_API_KEY
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")
    os.environ.pop("AWS_PROFILE", None)
    port = int(os.environ.get("PORT", "8000"))
    with mock_aws():
        store = make_store()
        app.set_store(store)
        ids = seed(store)
        print("Seeded demo data (send the worker id as the X-Dev-Worker header):")
        print(json.dumps(ids, indent=2, ensure_ascii=False))
        print(f"Listening on http://localhost:{port}")
        ThreadingHTTPServer(("127.0.0.1", port), Dev).serve_forever()


if __name__ == "__main__":
    main()
