#!/usr/bin/env python3.11
"""Deploy and operate the MedGemma SageMaker endpoint (ap-southeast-2).

    python endpoint.py deploy     # create model + endpoint config + endpoint (HF token read from Secrets Manager)
    python endpoint.py status
    python endpoint.py smoke      # one Hindi chat call
    python endpoint.py stop       # delete the endpoint only (keeps model + config); stops the ~$1/h charge
    python endpoint.py start      # recreate the endpoint from the kept config
    python endpoint.py destroy    # delete endpoint, config and model

A second endpoint (e.g. the fine-tuned model) gets its own model/config names, derived from --endpoint-name:

    python endpoint.py deploy --endpoint-name saans-medgemma-ft --hf-model-id <org/merged-model>
    python endpoint.py deploy --endpoint-name saans-medgemma-ft --model-s3-uri s3://bucket/path/model/
    python endpoint.py smoke --endpoint-name saans-medgemma-ft     (same flag on status/stop/start/destroy)

The endpoint speaks the OpenAI chat format: {"messages": [...], "max_tokens", "temperature"} in,
choices[0].message.content out (vLLM container).
"""

from __future__ import annotations

import argparse
import json
import sys
import time

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ENDPOINT = "saans-medgemma"
MODEL = "saans-medgemma-model"
CONFIG = "saans-medgemma-config"
ROLE_STACK = "saans-medgemma-role"
HF_MODEL_ID = "google/medgemma-2-E4B-it"
HF_SECRET = "saans/hf-token"
INSTANCE = "ml.g6.xlarge"
# SageMaker vLLM deep-learning container; the same image JumpStart uses for huggingface-vlm-gemma-4-e4b-it.
IMAGE = "763104351884.dkr.ecr.{region}.amazonaws.com/vllm:0.19.1-gpu-py312-cu129-ubuntu22.04-sagemaker"
STARTUP_TIMEOUT_S = 1800  # image pull + weights download + vLLM warm-up


def names(endpoint_name: str) -> tuple[str, str]:
    """(model, config) names. The default endpoint keeps its historical names; others derive from the endpoint."""
    if endpoint_name == ENDPOINT:
        return MODEL, CONFIG
    return f"{endpoint_name}-model", f"{endpoint_name}-config"


def clients(profile: str, region: str):
    s = boto3.Session(profile_name=profile, region_name=region)
    rt = s.client(
        "sagemaker-runtime",
        config=Config(read_timeout=180, retries={"max_attempts": 1}),
    )
    return s, s.client("sagemaker"), rt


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


def role_arn(session, args) -> str:
    if args.role_arn:
        return args.role_arn
    cf = session.client("cloudformation")
    outs = cf.describe_stacks(StackName=ROLE_STACK)["Stacks"][0]["Outputs"]
    return next(o["OutputValue"] for o in outs if o["OutputKey"] == "RoleArn")


def hf_token(session) -> str:
    """The secret may be a plain token or console key/value JSON such as {"hf-token": "hf_..."}."""
    raw = (
        session.client("secretsmanager")
        .get_secret_value(SecretId=HF_SECRET)["SecretString"]
        .strip()
    )
    if raw.startswith("{"):
        values = [
            v
            for v in json.loads(raw).values()
            if isinstance(v, str) and v.strip().startswith("hf_")
        ]
        if len(values) != 1:
            sys.exit(f"secret {HF_SECRET} is JSON but has no single hf_ token value")
        return values[0].strip()
    return raw


def cmd_deploy(args, session, sm, rt):
    if exists(sm.describe_endpoint, EndpointName=args.endpoint_name):
        sys.exit(
            f"endpoint {args.endpoint_name} already exists; run `stop` first (or `destroy`)"
        )
    model_name, config_name = names(args.endpoint_name)
    if args.model_s3_uri:
        # Merged weights in S3 (uncompressed prefix): vLLM loads them from the local model dir.
        model_ref = "/opt/ml/model"
        env = {"SM_VLLM_MODEL": model_ref}
    else:
        model_ref = args.hf_model_id
        env = {
            "SM_VLLM_MODEL": model_ref,
            "HF_MODEL_ID": model_ref,
            "HF_TOKEN": hf_token(session),
        }
    env |= {
        "SM_VLLM_DTYPE": "bfloat16",
        "SM_VLLM_MAX_MODEL_LEN": "8192",
        # Values below follow JumpStart's own ml.g6.xlarge settings for Gemma 4 E4B.
        "SM_VLLM_GPU_MEMORY_UTILIZATION": "0.85",
        "SM_VLLM_ENABLE_CHUNKED_PREFILL": "true",
        "SM_VLLM_MAX_NUM_SEQS": "16",
        "SM_VLLM_TENSOR_PARALLEL_SIZE": "1",
    }
    for kind, name, fn in (
        ("config", config_name, sm.delete_endpoint_config),
        ("model", model_name, sm.delete_model),
    ):
        try:
            fn(**{"EndpointConfigName" if kind == "config" else "ModelName": name})
            print(f"replaced existing {kind} {name}")
        except ClientError:
            pass
    container = {"Image": IMAGE.format(region=args.region), "Environment": env}
    if args.model_s3_uri:
        container["ModelDataSource"] = {
            "S3DataSource": {
                "S3Uri": args.model_s3_uri,
                "S3DataType": "S3Prefix",
                "CompressionType": "None",
            }
        }
    sm.create_model(
        ModelName=model_name,
        ExecutionRoleArn=role_arn(session, args),
        PrimaryContainer=container,
    )
    create_config(sm, args, model_name, config_name)
    sm.create_endpoint(EndpointName=args.endpoint_name, EndpointConfigName=config_name)
    print(
        "endpoint creating (10-25 min); waiting. Ctrl-C is safe, check with `status`."
    )
    wait(sm, args.endpoint_name)


def variant(args, model_name: str) -> dict:
    """One instance; when the first type has no capacity, SageMaker tries the fallbacks in order."""
    v = {
        "VariantName": "AllTraffic",
        "ModelName": model_name,
        "InitialInstanceCount": 1,
        "ContainerStartupHealthCheckTimeoutInSeconds": STARTUP_TIMEOUT_S,
        "ModelDataDownloadTimeoutInSeconds": STARTUP_TIMEOUT_S,
    }
    if args.ami:  # the vLLM image is built on CUDA 12.9 and needs a recent NVIDIA driver on the host
        v["InferenceAmiVersion"] = args.ami
    types = [
        args.instance_type,
        *[t for t in args.fallback_instance_types if t != args.instance_type],
    ]
    if len(types) == 1:
        v["InstanceType"] = types[0]
    else:
        v["InstancePools"] = [
            {"InstanceType": t, "Priority": i + 1} for i, t in enumerate(types)
        ]
    return v


def create_config(sm, args, model_name: str, config_name: str) -> None:
    sm.create_endpoint_config(
        EndpointConfigName=config_name, ProductionVariants=[variant(args, model_name)]
    )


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
        model_name, config_name = names(args.endpoint_name)
        print(
            f"{args.endpoint_name}: not deployed (model: {exists(sm.describe_model, ModelName=model_name)}, "
            f"config: {exists(sm.describe_endpoint_config, EndpointConfigName=config_name)})"
        )
        return
    print(f"{args.endpoint_name}: {d['EndpointStatus']}")
    if d.get("FailureReason"):
        print("failure:", d["FailureReason"])


def cmd_stop(args, session, sm, rt):
    sm.delete_endpoint(EndpointName=args.endpoint_name)
    print("endpoint deleting; model and config kept. `start` recreates it.")


def cmd_start(args, session, sm, rt):
    model_name, config_name = names(args.endpoint_name)
    if not exists(sm.describe_model, ModelName=model_name):
        sys.exit("no kept model; run `deploy`")
    try:  # a failed endpoint (e.g. no GPU capacity) must be removed before it can be recreated
        if (
            sm.describe_endpoint(EndpointName=args.endpoint_name)["EndpointStatus"]
            == "Failed"
        ):
            sm.delete_endpoint(EndpointName=args.endpoint_name)
            sm.get_waiter("endpoint_deleted").wait(EndpointName=args.endpoint_name)
            print("removed the failed endpoint")
    except ClientError:
        pass
    # Rebuild the config so the current instance types and fallbacks apply.
    if exists(sm.describe_endpoint_config, EndpointConfigName=config_name):
        sm.delete_endpoint_config(EndpointConfigName=config_name)
    create_config(sm, args, model_name, config_name)
    sm.create_endpoint(EndpointName=args.endpoint_name, EndpointConfigName=config_name)
    print("endpoint creating; waiting.")
    wait(sm, args.endpoint_name)


def cmd_destroy(args, session, sm, rt):
    model_name, config_name = names(args.endpoint_name)
    for fn, kw in (
        (sm.delete_endpoint, {"EndpointName": args.endpoint_name}),
        (sm.delete_endpoint_config, {"EndpointConfigName": config_name}),
        (sm.delete_model, {"ModelName": model_name}),
    ):
        try:
            fn(**kw)
        except ClientError as e:
            print("skip:", e.response["Error"]["Message"])
    print("deleted")


def cmd_smoke(args, session, sm, rt):
    body = {
        "messages": [
            {
                "role": "system",
                "content": "आप एक सहायक स्वास्थ्य सहायक हैं। हिंदी में छोटा उत्तर दें।",
            },
            {
                "role": "user",
                "content": "बच्चे को तीन दिन से खांसी है और वह तेज़ साँस ले रहा है। मुझे क्या पूछना चाहिए?",
            },
        ],
        "max_tokens": 200,
        "temperature": 0.2,
    }
    t = time.time()
    r = rt.invoke_endpoint(
        EndpointName=args.endpoint_name,
        ContentType="application/json",
        Body=json.dumps(body),
    )
    out = json.loads(r["Body"].read())
    print(out["choices"][0]["message"]["content"])
    print(f"({time.time() - t:.1f}s)")


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "command", choices=["deploy", "status", "stop", "start", "smoke", "destroy"]
    )
    p.add_argument("--profile", default="saans")
    p.add_argument("--region", default="ap-southeast-2")
    p.add_argument("--endpoint-name", default=ENDPOINT)
    p.add_argument("--instance-type", default=INSTANCE)
    p.add_argument(
        "--ami",
        default="al2023-ami-sagemaker-inference-gpu-4-1",
        help="host image for the GPU instance ('' = SageMaker's default)",
    )
    p.add_argument(
        "--fallback-instance-types",
        nargs="*",
        default=["ml.g5.xlarge"],
        help="tried in order when the first type has no capacity (same 24 GB GPU memory)",
    )
    p.add_argument("--hf-model-id", default=HF_MODEL_ID)
    p.add_argument("--hf-secret", default=HF_SECRET, help="Secrets Manager secret holding the HF token")
    p.add_argument(
        "--model-s3-uri",
        help="deploy merged weights from this S3 prefix instead of --hf-model-id",
    )
    p.add_argument(
        "--role-arn", help=f"default: RoleArn output of the {ROLE_STACK} stack"
    )
    args = p.parse_args(argv)
    session, sm, rt = clients(args.profile, args.region)
    globals()["HF_SECRET"] = args.hf_secret
    globals()[f"cmd_{args.command}"](args, session, sm, rt)


if __name__ == "__main__":
    main()
