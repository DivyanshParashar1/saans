"""Seed the deployed tables with the demo data and create the Cognito sign-in users.

    backend/.venv/bin/python infra/seed_demo.py [--stage dev] [--profile saans]

Same demo facilities, workers (ANM Sunita, MO Mehta), mother Kavita and children Aarav and Diya as the
local dev server. Random 4-digit PINs are written to infra/.demo-credentials (gitignored), never printed.
Safe to re-run only on empty tables (it refuses if the facilities table already has rows).
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from saans.api.local import seed  # noqa: E402
from saans.auth.admin import create_worker  # noqa: E402
from saans.db.repo import Store  # noqa: E402
from saans.models.people import HealthWorker  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage", default="dev")
    p.add_argument("--region", default="ap-southeast-2")
    p.add_argument("--profile", default=None)
    p.add_argument("--stack", default=None, help="API stack name (default saans-<stage>-api)")
    a = p.parse_args()
    session = boto3.Session(profile_name=a.profile, region_name=a.region)
    boto3.setup_default_session(profile_name=a.profile, region_name=a.region)
    stack = a.stack or f"saans-{a.stage}-api"
    outs = {
        o["OutputKey"]: o["OutputValue"]
        for o in session.client("cloudformation").describe_stacks(StackName=stack)["Stacks"][0]["Outputs"]
    }
    pool = outs["UserPoolId"]
    db = session.resource("dynamodb")
    store = Store(resource=db, stage=a.stage)
    table = db.Table(f"saans-{a.stage}-facilities")
    if table.scan(Limit=1)["Items"]:
        sys.exit("facilities table is not empty; refusing to seed twice")

    cognito = session.client("cognito-idp")
    pins: dict[str, dict[str, str]] = {}

    def put_worker(w: HealthWorker) -> HealthWorker:
        pin = f"{secrets.randbelow(10000):04d}"
        created = create_worker(
            user_pool_id=pool, phone=w.phone, name=w.name, name_hi=w.name_hi, role=w.role, title=w.title,
            facility_id=w.facility_id, pin=pin, language=w.language_pref, store=store, cognito=cognito,
        )
        pins[w.role.value] = {"phone": w.phone, "pin": pin}
        return created

    ids = seed(store, put_worker)
    out = ROOT / "infra" / ".demo-credentials"
    out.write_text(json.dumps(pins, indent=2) + "\n")
    out.chmod(0o600)
    print("seeded:", ", ".join(k for k in ids if "Id" in k or "phone" in k))
    print(f"credentials written to {out}")


if __name__ == "__main__":
    main()
