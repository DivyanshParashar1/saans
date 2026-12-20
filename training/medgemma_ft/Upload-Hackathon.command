#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
exec backend/.venv/bin/python -u - <<'PY'
import base64
import hashlib
from pathlib import Path
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

account = "790072401500"
region = "ap-southeast-2"
bucket = f"saans-ft-{account}-{region}"
prefix = "imports/hackathon-35533434/adapter/"
folder = Path.home() / "Desktop/saans-medgemma-ft/output/output/adapter"
checks = {
    "adapter_config.json": "1a85130eb35e5fdcd3664e4f343a86312f10d25283f0776d898f6290e755bf74",
    "adapter_model.safetensors": "bb0b2608c623be4b421776430adedae64155be1a07a957db8bb8a5d06fe8815e",
}
session = boto3.Session(profile_name="default", region_name=region)
if session.client("sts").get_caller_identity()["Account"] != account:
    raise SystemExit("Unexpected default AWS account. Upload cancelled.")
s3 = session.client("s3", config=Config(read_timeout=900, retries={"total_max_attempts": 3}))
for name, digest in checks.items():
    path = folder / name
    print(f"Checking {name}")
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise SystemExit(f"Wrong local checksum for {name}")
    checksum = base64.b64encode(bytes.fromhex(digest)).decode()
    args = dict(Bucket=bucket, Key=prefix + name, ExpectedBucketOwner=account)
    try:
        remote = s3.head_object(**args, ChecksumMode="ENABLED")
    except ClientError as e:
        if e.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise
        print(f"Uploading {name} to Sydney ({path.stat().st_size:,} bytes)")
        with path.open("rb") as f:
            s3.put_object(**args, IfNoneMatch="*", Body=f, ChecksumSHA256=checksum)
        remote = s3.head_object(**args, ChecksumMode="ENABLED")
    if remote.get("ChecksumSHA256") != checksum or remote["ContentLength"] != path.stat().st_size:
        raise SystemExit(f"Unexpected S3 object for {name}. No overwrite attempted.")
    print(f"Verified {name}")
print("Adapter upload complete. Both SHA-256 checksums match.")
PY
