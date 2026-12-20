#!/bin/bash
# Publish only the tested website. API and mobile releases are managed separately.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
export AWS_PROFILE="${SAANS_PROD_PROFILE:-default}" AWS_DEFAULT_REGION=ap-southeast-2
export VITE_AUTH=cognito
site=https://main.d2wkfa7n9aq2s.amplifyapp.com
export VITE_API_URL=https://eeraxchsvf.execute-api.ap-southeast-2.amazonaws.com
export VITE_COGNITO_REGION="$AWS_DEFAULT_REGION" VITE_COGNITO_CLIENT_ID=5rf0f24jn6u7mtbfscjbj8aqvc

(cd frontend && npm run typecheck && npm test && npm run build)
backend/.venv/bin/python - "${1:-publish}" "$site" <<'PY'
import io
import os
import re
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import boto3

mode, site = sys.argv[1:]
dist = Path("frontend/dist")
android = Path("mobile/app/src/main/java/org/saans/check/Api.kt").read_text()
index = (dist / "index.html").read_text()
asset = re.search(r'src="/(assets/index-[\w-]+\.js)"', index)[1]
bundle = (dist / asset).read_text()
for field, name in (("root", "VITE_API_URL"), ("clientId", "VITE_COGNITO_CLIENT_ID")):
    value = re.search(r'private val ' + field + r' = "([^"]+)"', android)[1]
    if value != os.environ[name] or value not in bundle:
        sys.exit("Android and web disagree on " + field)
if "localhost:8000" in bundle or not (dist / "vad/silero_vad_v5.onnx").is_file():
    sys.exit("Unexpected API or missing voice assets.")
print("Verified Android and web API and sign-in configuration.", asset)
if mode == "--check":
    sys.exit(0)
if mode != "publish":
    sys.exit("Expected --check or publish")
app = dict(appId="d2wkfa7n9aq2s", branchName="main")
amplify = boto3.client("amplify")
stack = boto3.client("cloudformation").describe_stacks(StackName="saans-prod-api")["Stacks"][0]
outputs = {x["OutputKey"]: x["OutputValue"] for x in stack["Outputs"]}
if outputs["ApiUrl"].rstrip("/") != os.environ["VITE_API_URL"] or outputs["UserPoolClientId"] != os.environ["VITE_COGNITO_CLIENT_ID"]:
    sys.exit("The selected AWS account does not match the mobile backend.")
print("Shared backend model", next(p["ParameterValue"] for p in stack["Parameters"] if p["ParameterKey"] == "ChatModel"))
archive = io.BytesIO()
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
    for path in sorted(dist.rglob("*")):
        if path.is_file():
            z.write(path, path.relative_to(dist))
job = amplify.create_deployment(**app)
req = urllib.request.Request(job["zipUploadUrl"], data=archive.getvalue(), method="PUT")
with urllib.request.urlopen(req, timeout=120) as response:
    if response.status != 200:
        sys.exit("Amplify upload failed")
amplify.start_deployment(**app, jobId=job["jobId"])
for _ in range(100):
    status = amplify.get_job(**app, jobId=job["jobId"])["job"]["summary"]["status"]
    if status in ("FAILED", "CANCELLED"):
        sys.exit("Amplify deployment " + status)
    if status == "SUCCEED":
        break
    time.sleep(3)
else:
    sys.exit("Deployment still pending. Check Amplify job " + job["jobId"])
for _ in range(20):
    with urllib.request.urlopen(site + "/?build=" + job["jobId"], timeout=15) as page:
        if asset in page.read().decode():
            with urllib.request.urlopen(site + "/" + asset, timeout=30) as live:
                if live.read() == (dist / asset).read_bytes():
                    print("Verified live web build", site, asset)
                    break
    time.sleep(3)
else:
    sys.exit("Deployment completed but the live JavaScript did not match the build.")
PY
