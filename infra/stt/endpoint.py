#!/usr/bin/env python3
"""Deploy and operate the IndicConformer speech-to-text endpoint (ap-southeast-2, CPU).

    python endpoint.py deploy     # upload code/, create model + config + endpoint (~10-15 min)
    python endpoint.py status
    python endpoint.py smoke      # Polly speaks Hindi test sentences; the endpoint transcribes them
    python endpoint.py local      # run code/inference.py on this machine on the same sentences
    python endpoint.py stop       # delete the endpoint only (keeps model + config); stops the charge
    python endpoint.py start      # recreate the endpoint from the kept config
    python endpoint.py destroy    # delete endpoint, config and model

The role and code bucket come from the saans-stt-role stack (infra/stt/role.yaml). The weights are pulled
from Hugging Face at startup with the token in Secrets Manager (saans/hf-token), pinned to --revision.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import sys
import tarfile
import time
import wave
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ENDPOINT = "saans-stt"
MODEL = "saans-stt-model"
CONFIG = "saans-stt-config"
ROLE_STACK = "saans-stt-role"
HF_MODEL_ID = "ai4bharat/indic-conformer-600m-multilingual"
HF_SECRET = "saans/hf-token"
# English speech-to-text (IndicConformer has no English): Whisper base.en, Apache-2.0, pinned commit.
EN_MODEL_ID = "openai/whisper-base.en"
EN_REVISION = "911407f4214e0e1d82085af863093ec0b66f9cd6"
INSTANCE = "ml.m5.xlarge"  # 4 vCPU, 16 GB; ~USD 0.23/h in Sydney
IMAGE = "763104351884.dkr.ecr.{region}.amazonaws.com/pytorch-inference:2.6.0-cpu-py312-ubuntu22.04-sagemaker"
STARTUP_TIMEOUT_S = 1800  # pip install + 2.6 GB weights download + warm-up
CODE = Path(__file__).parent / "code"

# Sentences a mother might say, with what must come through for the intake agent to work.
SAMPLES = [
    ("चार दिन से खांसी है और कल रात उसे झटके आए थे", ["खांसी", "झटके"]),
    ("बच्चा दूध नहीं पी रहा है और बहुत सुस्त है", ["दूध", "सुस्त"]),
    ("साँस लेते समय सीटी जैसी आवाज़ आती है और होंठ नीले हो गए", ["सीटी", "नीले"]),
    ("नहीं, उल्टी नहीं हुई", ["नहीं", "उल्टी"]),
    ("दो हफ्ते से खांसी है, बुखार भी है", ["हफ्ते", "बुखार"]),
]
SAMPLES_EN = [
    ("My son has been coughing for four days.", ["coughing", "four"]),
    ("Last night he had a fit and his body was shaking.", ["fit", "shaking"]),
    ("Yes, that's right.", ["yes", "right"]),
]


def stack_outputs(session) -> dict[str, str]:
    outs = session.client("cloudformation").describe_stacks(StackName=ROLE_STACK)[
        "Stacks"
    ][0]["Outputs"]
    return {o["OutputKey"]: o["OutputValue"] for o in outs}


def exists(fn, **kw) -> bool:
    try:
        fn(**kw)
        return True
    except ClientError as e:
        if (
            "Could not find" in e.response["Error"]["Message"]
            or e.response["Error"]["Code"] == "ValidationException"
        ):
            return False
        raise


def polly_wav(session, text: str, rate: int = 16000, lang: str = "hi-IN") -> bytes:
    """Speech from Polly (Kajal) as mono 16-bit WAV: a stand-in for a recorded answer."""
    pcm = (
        session.client("polly")
        .synthesize_speech(
            Text=text,
            OutputFormat="pcm",
            SampleRate=str(rate),
            VoiceId="Kajal",
            Engine="neural",
            LanguageCode=lang,
        )["AudioStream"]
        .read()
    )
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def report(results, samples=SAMPLES) -> None:
    hits = 0
    for (text, must), (heard, ms) in zip(samples, results, strict=True):
        found = [w for w in must if w.lower() in heard.lower()]
        hits += len(found) == len(must)
        print(
            f"said : {text}\nheard: {heard}\n       {ms} ms, key words {len(found)}/{len(must)}\n"
        )
    print(f"{hits}/{len(samples)} sentences kept every key word")


def code_tarball() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for f in sorted(CODE.iterdir()):
            if f.is_file() and f.suffix in (".py", ".txt"):
                tar.add(f, arcname=f"code/{f.name}")
    return buf.getvalue()


def cmd_deploy(args, session, sm, rt):
    if not args.revision:
        sys.exit(
            "--revision is required: the Hugging Face commit whose remote code was reviewed"
        )
    if exists(sm.describe_endpoint, EndpointName=args.endpoint_name):
        sys.exit(
            f"endpoint {args.endpoint_name} already exists; run `stop` first (or `destroy`)"
        )
    outs = stack_outputs(session)
    key = f"stt/{int(time.time())}/model.tar.gz"
    session.client("s3").put_object(
        Bucket=outs["CodeBucket"], Key=key, Body=code_tarball()
    )
    env = {
        "SAGEMAKER_PROGRAM": "inference.py",
        "SAGEMAKER_SUBMIT_DIRECTORY": "/opt/ml/model/code",
        "SAGEMAKER_MODEL_SERVER_WORKERS": "1",  # one copy of the 2.6 GB model, using all cores
        "SAGEMAKER_MODEL_SERVER_TIMEOUT": "60",
        "TS_DEFAULT_RESPONSE_TIMEOUT": "60",
        "HF_MODEL_ID": args.hf_model_id,
        "HF_REVISION": args.revision,
        "HF_SECRET_ID": HF_SECRET,
        "STT_DECODER": args.decoder,
        "STT_LANGUAGE": "hi",
        "EN_MODEL_ID": args.en_model_id,
        "EN_REVISION": args.en_revision,
    }
    for kind, name, fn in (
        ("config", CONFIG, sm.delete_endpoint_config),
        ("model", MODEL, sm.delete_model),
    ):
        try:
            fn(**{"EndpointConfigName" if kind == "config" else "ModelName": name})
            print(f"replaced existing {kind} {name}")
        except ClientError:
            pass
    sm.create_model(
        ModelName=MODEL,
        ExecutionRoleArn=outs["RoleArn"],
        PrimaryContainer={
            "Image": IMAGE.format(region=args.region),
            "ModelDataUrl": f"s3://{outs['CodeBucket']}/{key}",
            "Environment": env,
        },
    )
    sm.create_endpoint_config(
        EndpointConfigName=CONFIG,
        ProductionVariants=[
            {
                "VariantName": "AllTraffic",
                "ModelName": MODEL,
                "InstanceType": args.instance_type,
                "InitialInstanceCount": 1,
                "ContainerStartupHealthCheckTimeoutInSeconds": STARTUP_TIMEOUT_S,
                "ModelDataDownloadTimeoutInSeconds": 600,
                "VolumeSizeInGB": 30,  # room for the 2.4 GB weights downloaded at startup
            }
        ],
    )
    sm.create_endpoint(EndpointName=args.endpoint_name, EndpointConfigName=CONFIG)
    print(
        "endpoint creating (10-15 min); waiting. Ctrl-C is safe, check with `status`."
    )
    wait(sm, args.endpoint_name)


def wait(sm, name: str) -> None:
    sm.get_waiter("endpoint_in_service").wait(
        EndpointName=name,
        WaiterConfig={"Delay": 30, "MaxAttempts": STARTUP_TIMEOUT_S // 30 + 20},
    )
    print("InService")


def cmd_status(args, session, sm, rt):
    try:
        d = sm.describe_endpoint(EndpointName=args.endpoint_name)
    except ClientError:
        print(
            f"{args.endpoint_name}: not deployed (model: {exists(sm.describe_model, ModelName=MODEL)}, "
            f"config: {exists(sm.describe_endpoint_config, EndpointConfigName=CONFIG)})"
        )
        return
    print(f"{args.endpoint_name}: {d['EndpointStatus']}")
    if d.get("FailureReason"):
        print("failure:", d["FailureReason"])


def cmd_stop(args, session, sm, rt):
    sm.delete_endpoint(EndpointName=args.endpoint_name)
    print("endpoint deleting; model and config kept. `start` recreates it.")


def cmd_start(args, session, sm, rt):
    if not exists(sm.describe_endpoint_config, EndpointConfigName=CONFIG):
        sys.exit("no kept endpoint config; run `deploy`")
    sm.create_endpoint(EndpointName=args.endpoint_name, EndpointConfigName=CONFIG)
    print("endpoint creating; waiting.")
    wait(sm, args.endpoint_name)


def cmd_destroy(args, session, sm, rt):
    for fn, kw in (
        (sm.delete_endpoint, {"EndpointName": args.endpoint_name}),
        (sm.delete_endpoint_config, {"EndpointConfigName": CONFIG}),
        (sm.delete_model, {"ModelName": MODEL}),
    ):
        try:
            fn(**kw)
        except ClientError as e:
            print("skip:", e.response["Error"]["Message"])
    print("deleted")


def cmd_smoke(args, session, sm, rt):
    results = []
    for text, _ in SAMPLES:
        r = rt.invoke_endpoint(
            EndpointName=args.endpoint_name,
            ContentType="audio/wav",
            Body=polly_wav(session, text),
        )
        out = json.loads(r["Body"].read())
        results.append((out["text"], out["ms"]))
    report(results)
    if not args.en_model_id:
        return
    import base64

    results = []
    for text, _ in SAMPLES_EN:
        body = {"language": "en", "audioBase64": base64.b64encode(polly_wav(session, text, lang="en-IN")).decode()}
        r = rt.invoke_endpoint(
            EndpointName=args.endpoint_name, ContentType="application/json", Body=json.dumps(body)
        )
        out = json.loads(r["Body"].read())
        results.append((out["text"], out["ms"]))
    print("--- English")
    report(results, SAMPLES_EN)


def cmd_local(args, session, sm, rt):
    """Run the handler here (needs code/requirements.txt installed); the token comes from Secrets Manager."""
    import os

    os.environ.setdefault("HF_REVISION", args.revision or "")
    os.environ["HF_SECRET_ID"] = HF_SECRET
    os.environ.setdefault("AWS_PROFILE", args.profile)  # the handler uses default AWS settings, as on SageMaker
    os.environ.setdefault("AWS_DEFAULT_REGION", args.region)
    os.environ["STT_DECODER"] = args.decoder
    spec = importlib.util.spec_from_file_location(
        "stt_inference", CODE / "inference.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    t = time.time()
    model = mod.model_fn(str(CODE))
    print(f"model loaded in {time.time() - t:.0f}s\n")
    results = []
    for text, _ in SAMPLES:
        out = mod.predict_fn(mod.input_fn(polly_wav(session, text), "audio/wav"), model)
        results.append((out["text"], out["ms"]))
    report(results)


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "command",
        choices=["deploy", "status", "stop", "start", "smoke", "local", "destroy"],
    )
    p.add_argument("--profile", default="saans")
    p.add_argument("--region", default="ap-southeast-2")
    p.add_argument("--endpoint-name", default=ENDPOINT)
    p.add_argument("--instance-type", default=INSTANCE)
    p.add_argument("--hf-model-id", default=HF_MODEL_ID)
    p.add_argument(
        "--revision", help="Hugging Face commit to pin (required for deploy)"
    )
    p.add_argument("--decoder", default="rnnt", choices=["rnnt", "ctc"])
    p.add_argument("--en-model-id", default=EN_MODEL_ID, help="English Whisper model ('' disables English)")
    p.add_argument("--en-revision", default=EN_REVISION)
    args = p.parse_args(argv)
    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    sm = session.client("sagemaker")
    rt = session.client(
        "sagemaker-runtime", config=Config(read_timeout=60, retries={"max_attempts": 1})
    )
    globals()[f"cmd_{args.command}"](args, session, sm, rt)


if __name__ == "__main__":
    main()
