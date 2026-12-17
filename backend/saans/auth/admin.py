"""Create a health worker in Cognito and DynamoDB.

    python -m saans.auth.admin --user-pool-id ap-southeast-2_XXXX --phone 9876543210 --name "Sunita Devi" \
        --role ANM --facility-id FAC123 --pin 1234
"""

from __future__ import annotations

import argparse
import os
import secrets
from typing import Any

import boto3

from saans.auth.pin import hash_pin
from saans.db.repo import Store
from saans.models.enums import Language, Title, WorkerRole
from saans.models.people import HealthWorker, normalize_phone


def create_worker(
    *,
    user_pool_id: str,
    phone: str,
    name: str,
    role: WorkerRole,
    facility_id: str,
    pin: str,
    title: Title = Title.NONE,
    name_hi: str | None = None,
    language: Language = Language.HI,
    store: Store | None = None,
    cognito: Any = None,
    region: str | None = None,
) -> HealthWorker:
    e164 = normalize_phone(phone)
    cognito = cognito or boto3.client("cognito-idp", region_name=region)
    store = store or Store(region=region)
    pin_hash = hash_pin(pin)
    user = cognito.admin_create_user(
        UserPoolId=user_pool_id,
        Username=e164,
        MessageAction="SUPPRESS",
        UserAttributes=[
            {"Name": "phone_number", "Value": e164},
            {"Name": "phone_number_verified", "Value": "true"},
            {"Name": "custom:pin_hash", "Value": pin_hash},
        ],
    )["User"]
    # Users created by an admin start in FORCE_CHANGE_PASSWORD; a random permanent password makes them
    # CONFIRMED so CUSTOM_AUTH works. Nobody ever knows this password: sign-in is by PIN only.
    cognito.admin_set_user_password(
        UserPoolId=user_pool_id, Username=e164, Password=secrets.token_urlsafe(24) + "aA1!", Permanent=True
    )
    sub = next(a["Value"] for a in user["Attributes"] if a["Name"] == "sub")
    worker = HealthWorker(
        worker_id=sub,
        phone=e164,
        name=name,
        name_hi=name_hi,
        title=title,
        role=role,
        facility_id=facility_id,
        language_pref=language,
    )
    store.put_worker(worker)
    return worker


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--user-pool-id", required=True)
    p.add_argument("--phone", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--name-hi")
    p.add_argument("--role", required=True, choices=[r.value for r in WorkerRole])
    p.add_argument("--title", default=Title.NONE.value, choices=[t.value for t in Title])
    p.add_argument("--facility-id", required=True)
    p.add_argument("--pin", required=True, help="4 digits")
    p.add_argument("--region", default=os.environ.get("AWS_REGION", "ap-southeast-2"))
    p.add_argument("--profile", default=None)
    a = p.parse_args(argv)
    if a.profile:
        boto3.setup_default_session(profile_name=a.profile, region_name=a.region)
    w = create_worker(
        user_pool_id=a.user_pool_id,
        phone=a.phone,
        name=a.name,
        name_hi=a.name_hi,
        role=WorkerRole(a.role),
        title=Title(a.title),
        facility_id=a.facility_id,
        pin=a.pin,
        region=a.region,
    )
    print(f"created worker {w.worker_id} ({w.phone}, {w.role.value})")


if __name__ == "__main__":
    main()
