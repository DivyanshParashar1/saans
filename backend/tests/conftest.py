import boto3
import pytest
from moto import mock_aws

from saans.db.repo import Store
from saans.db.tables import ALL_TABLES, create_table_kwargs


@pytest.fixture
def store(monkeypatch):
    for k in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        db = boto3.resource("dynamodb", region_name="ap-southeast-2")
        for spec in ALL_TABLES:
            db.create_table(**create_table_kwargs(spec, stage="test"))
        yield Store(resource=db, stage="test")
