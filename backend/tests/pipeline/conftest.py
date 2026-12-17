import boto3
import pytest
from helpers import BUCKET, SECRET, World


@pytest.fixture
def env(store, monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-2")
    monkeypatch.setenv("DATA_BUCKET", BUCKET)
    monkeypatch.setenv("SAANS_STAGE", "test")
    s3 = boto3.client("s3")
    s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "ap-southeast-2"})
    sm = boto3.client("secretsmanager")
    arn = sm.create_secret(Name="saans-hmac", SecretString=SECRET)["ARN"]
    monkeypatch.setenv("HMAC_SECRET_ARN", arn)
    from saans.pipeline import deidentify

    deidentify._secret_cache.clear()
    deidentify._clients.clear()
    return s3


@pytest.fixture
def s3(env):
    return env


@pytest.fixture
def world(env, store):
    return World(store)
