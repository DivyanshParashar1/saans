#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
exec backend/.venv/bin/python - <<'PY'
import getpass
import sys
import warnings
import boto3

warnings.simplefilter("error", getpass.GetPassWarning)
session = boto3.Session(profile_name="default", region_name="ap-southeast-2")
if session.client("sts").get_caller_identity()["Account"] != "790072401500":
    sys.exit("Wrong AWS account. The default profile must point to Saans production.")
stack = session.client("cloudformation").describe_stacks(StackName="saans-prod-api")["Stacks"][0]
name = "saans_prod/GNANI_API_KEY"
if not any(p["ParameterKey"] == "GnaniSecretId" and p["ParameterValue"] == name for p in stack["Parameters"]):
    sys.exit("The production API points to a different secret. No changes made.")
secrets = session.client("secretsmanager")
try:
    secrets.describe_secret(SecretId=name)
    exists = True
except secrets.exceptions.ResourceNotFoundException:
    exists = False
print(("Replace the current value of " if exists else "Create ") + name + " in Sydney. Leave blank to cancel.")
key = getpass.getpass("Paste Gnani STT key (hidden) and press Return: ").strip()
if not key:
    sys.exit("Cancelled. No changes made.")
if not key.isascii() or not key.isprintable() or " " in key or key.startswith("{"):
    sys.exit("Paste only the API key. No changes made.")
if exists:
    secrets.put_secret_value(SecretId=name, SecretString=key)
else:
    secrets.create_secret(Name=name, SecretString=key)
print("Saved the Gnani STT key in AWS Secrets Manager.")
PY
