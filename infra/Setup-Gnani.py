"""Set or verify only the production Gnani secret. Run with backend/.venv/bin/python."""
import argparse
import getpass
import hmac
import io
import json
import os
from pathlib import Path
import sys
import warnings
import wave

import boto3
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from saans.stt import GnaniTranscriber

NAME = "saans_prod/GNANI_API_KEY"
REGION = "ap-southeast-2"


def setup(verify_only):
    warnings.simplefilter("error", getpass.GetPassWarning)
    supplied = os.environ.pop("GNANI_API_KEY", "").strip()
    session = boto3.Session(profile_name="default", region_name=REGION)
    if session.client("sts").get_caller_identity()["Account"] != "790072401500":
        sys.exit("Wrong account. No changes made.")
    function = session.client("cloudformation").describe_stack_resource(
        StackName="saans-prod-api", LogicalResourceId="ApiFunction"
    )["StackResourceDetail"]["PhysicalResourceId"]
    config = session.client("lambda").get_function_configuration(FunctionName=function)
    env = config["Environment"]["Variables"]
    if env.get("GNANI_SECRET_ID") != NAME or env.get("GNANI_API_KEY"):
        sys.exit("Lambda does not use the expected secret. No changes made.")
    sm = session.client("secretsmanager")
    try:
        current = sm.get_secret_value(SecretId=NAME, VersionStage="AWSCURRENT")
    except sm.exceptions.ResourceNotFoundException:
        current = None

    def unpack(entry):
        value = entry["SecretString"].strip()
        return json.loads(value)["GNANI_API_KEY"].strip() if value.startswith("{") else value

    stored = unpack(current) if current else ""
    if verify_only:
        key = stored
    elif supplied:
        key = supplied
    elif sys.stdin.isatty():
        key = getpass.getpass("Paste replacement Gnani API key (hidden): ").strip()
    else:
        sys.exit("No GNANI_API_KEY supplied securely. No changes made.")
    if not key or not key.isascii() or not key.isprintable() or " " in key or key.startswith("{"):
        sys.exit("Missing or invalid Gnani key. No changes made.")
    # A short synthetic sample only. No patient data, audio files or configuration changes.
    pcm = session.client("polly").synthesize_speech(
        Text="Good morning. This is a speech recognition test.",
        VoiceId="Kajal", LanguageCode="en-IN", Engine="neural",
        OutputFormat="pcm", SampleRate="16000",
    )["AudioStream"].read()
    if not pcm:
        sys.exit("Empty test audio. No changes made.")
    data = io.BytesIO()
    with wave.open(data, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        audio.writeframes(pcm)
    try:
        result = GnaniTranscriber(key).transcribe(data.getvalue(), "en")
    except Exception as error:
        sys.exit(f"Gnani test failed ({getattr(error, 'code', type(error).__name__)}). No changes made.")
    if not result.text.strip():
        sys.exit("Empty test transcript. No changes made.")
    print("Gnani returned a transcript in", result.latency_ms, "ms.")
    if verify_only or hmac.compare_digest(stored, key):
        print("Current Gnani key verified. No changes made.")
        return
    if current:
        latest = sm.get_secret_value(SecretId=NAME, VersionStage="AWSCURRENT")
        if latest["VersionId"] != current["VersionId"]:
            sys.exit("Secret changed during test. Stopped before overwriting.")
        sm.put_secret_value(SecretId=NAME, SecretString=key)
    else:
        sm.create_secret(Name=NAME, SecretString=key)
    saved = sm.get_secret_value(SecretId=NAME, VersionStage="AWSCURRENT")
    if not hmac.compare_digest(unpack(saved), key):
        sys.exit("Could not verify the new current value. Check Secrets Manager.")
    print("Saved and verified", NAME, "in", REGION)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-only", action="store_true")
    try:
        setup(parser.parse_args().verify_only)
    except ClientError as error:
        sys.exit("AWS error: " + error.response["Error"]["Code"])
    except Exception as error:
        sys.exit("Setup stopped: " + type(error).__name__)
