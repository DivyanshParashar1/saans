"""Runs inside a SageMaker Processing job in the destination account: stream files from presigned HTTPS URLs into S3.

Input: /opt/ml/processing/input/code/files.json = [{"key": "<dest key>", "url": "<presigned GET>", "size": N}, ...]
Env:   DEST_BUCKET. Used because the two accounts' guardrails block direct cross-account S3 access.
"""

import json
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import boto3
from boto3.s3.transfer import TransferConfig

BUCKET = os.environ["DEST_BUCKET"]
s3 = boto3.client("s3")
cfg = TransferConfig(multipart_chunksize=128 * 1024 * 1024, max_concurrency=8)


def copy(f):
    with urllib.request.urlopen(f["url"], timeout=600) as r:
        s3.upload_fileobj(r, BUCKET, f["key"], Config=cfg)
    got = s3.head_object(Bucket=BUCKET, Key=f["key"])["ContentLength"]
    status = "ok" if got == f["size"] else f"SIZE MISMATCH {got} != {f['size']}"
    print(f"{f['key']} {got} {status}", flush=True)
    return got == f["size"]


files = json.load(open("/opt/ml/processing/input/code/files.json"))
with ThreadPoolExecutor(4) as ex:
    results = list(ex.map(copy, files))
if not all(results):
    raise SystemExit("some files did not copy correctly")
print(f"copied {len(files)} files", flush=True)
