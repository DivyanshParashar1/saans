import boto3
import pytest
from moto import mock_aws

from saans.auth.admin import create_worker
from saans.auth.pin import verify_pin
from saans.models.enums import WorkerRole


@pytest.fixture
def cognito(monkeypatch):
    with mock_aws():
        c = boto3.client("cognito-idp", region_name="ap-southeast-2")
        pool = c.create_user_pool(
            PoolName="t",
            UsernameAttributes=["phone_number"],
            Schema=[{"Name": "pin_hash", "AttributeDataType": "String", "Mutable": True}],
        )["UserPool"]["Id"]
        yield c, pool


def test_create_worker_writes_cognito_and_dynamodb(store, cognito):
    c, pool = cognito
    w = create_worker(
        user_pool_id=pool,
        phone="98765 43210",
        name="Sunita Devi",
        role=WorkerRole.ANM,
        facility_id="FAC1",
        pin="1234",
        store=store,
        cognito=c,
    )
    assert w.phone == "+919876543210"
    users = c.list_users(UserPoolId=pool)["Users"]
    assert len(users) == 1
    attrs = {a["Name"]: a["Value"] for a in users[0]["Attributes"]}
    assert attrs["sub"] == w.worker_id
    assert verify_pin("1234", attrs["custom:pin_hash"])
    assert store.get_worker(w.worker_id).facility_id == "FAC1"
    assert store.worker_by_phone("+919876543210").worker_id == w.worker_id
