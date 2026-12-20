"""Launch the MedGemma LoRA fine-tune on SageMaker. Account from AWS_PROFILE, region from FT_REGION (default us-east-1).

    uv run --with boto3 python training/medgemma_ft/launch.py setup  --data <jsonl>   # bucket, role, data splits
    uv run --with boto3 python training/medgemma_ft/launch.py start  [--instance ml.g6e.12xlarge]
    uv run --with boto3 python training/medgemma_ft/launch.py status [--job NAME]

Needs a Secrets Manager secret ``saans-ft/hf-token`` (the Hugging Face token that can read the gated
google/medgemma-2-E4B-it) in the same account and region. The token is never put in the job's environment.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import tarfile
import time

import boto3

PROFILE = os.environ.get("AWS_PROFILE", "hackathon-mfa")
REGION = os.environ.get("FT_REGION", "us-east-1")
ROLE = "saans-ft-execution"
SECRET = "saans-ft/hf-token"
IMAGE = f"763104351884.dkr.ecr.{REGION}.amazonaws.com/pytorch-training:2.7-gpu-py312"
HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = ("entry.py", "train.py", "merge_eval.py", "common.py", "requirements.txt")

s = boto3.Session(profile_name=PROFILE, region_name=REGION)
ACCOUNT = s.client("sts").get_caller_identity()["Account"]
BUCKET = f"saans-ft-{ACCOUNT}-{REGION}"


def setup(data: str) -> None:
    s3, iam = s.client("s3"), s.client("iam")
    try:
        s3.head_bucket(Bucket=BUCKET)
    except Exception:  # noqa: BLE001
        if REGION == "us-east-1":
            s3.create_bucket(Bucket=BUCKET)
        else:
            s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION})
        s3.put_public_access_block(Bucket=BUCKET, PublicAccessBlockConfiguration={
            "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
    print(f"bucket s3://{BUCKET}")

    trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "sagemaker.amazonaws.com"},
                                                     "Action": "sts:AssumeRole"}]}
    try:
        iam.get_role(RoleName=ROLE)
    except iam.exceptions.NoSuchEntityException:
        iam.create_role(RoleName=ROLE, AssumeRolePolicyDocument=json.dumps(trust), Description="Saans MedGemma fine-tune")
        iam.attach_role_policy(RoleName=ROLE, PolicyArn="arn:aws:iam::aws:policy/AmazonSageMakerFullAccess")
    iam.put_role_policy(RoleName=ROLE, PolicyName="saans-ft", PolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:ListBucket", "s3:DeleteObject"],
         "Resource": [f"arn:aws:s3:::{BUCKET}", f"arn:aws:s3:::{BUCKET}/*"]},
        {"Effect": "Allow", "Action": "secretsmanager:GetSecretValue",
         "Resource": f"arn:aws:secretsmanager:{REGION}:{ACCOUNT}:secret:{SECRET}-*"},
    ]}))
    print(f"role {ROLE}")

    splits: dict[str, list[str]] = {"train": [], "val": [], "test": []}
    for line in open(data):
        row = json.loads(line)
        split = {"train": "train", "val": "val", "test_synthetic": "test"}[row["meta"]["split"]]
        splits[split].append(json.dumps({"messages": row["messages"], "meta": row["meta"]}, ensure_ascii=False))
    for name, rows in splits.items():
        s3.put_object(Bucket=BUCKET, Key=f"data/{name}/{name}.jsonl", Body=("\n".join(rows) + "\n").encode())
        print(f"data/{name}: {len(rows)} rows")


def upload_source(s3) -> str:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for f in SOURCES:
            tar.add(os.path.join(HERE, f), arcname=f)
    key = f"code/sourcedir-{int(time.time())}.tar.gz"
    s3.put_object(Bucket=BUCKET, Key=key, Body=buf.getvalue())
    return f"s3://{BUCKET}/{key}"


def start(instance: str, epochs: str, name: str | None, batch: str = "4", grad_acc: str = "2", four_bit: bool = False, auto: bool = False, adapter_s3: str | None = None, n_eval: str = "400", eval_batch: str = "8") -> None:
    sm, s3 = s.client("sagemaker"), s.client("s3")
    sm_secret = s.client("secretsmanager")
    try:
        sm_secret.describe_secret(SecretId=SECRET)
    except sm_secret.exceptions.ResourceNotFoundException:
        raise SystemExit(f"missing secret {SECRET} in {REGION}: create it with the Hugging Face token first")
    role = s.client("iam").get_role(RoleName=ROLE)["Role"]["Arn"]
    job = name or f"saans-medgemma-ft-{instance.split('.')[1]}-{time.strftime('%m%d-%H%M%S')}"
    src = upload_source(s3)
    channel = lambda n: {"ChannelName": n, "DataSource": {"S3DataSource": {  # noqa: E731
        "S3DataType": "S3Prefix", "S3Uri": f"s3://{BUCKET}/data/{n}/", "S3DataDistributionType": "FullyReplicated"}}}
    env_extra = {"MODE": "merge_only", "ADAPTER_DIR": "/opt/ml/input/data/adapter"} if adapter_s3 else {}
    sm.create_training_job(
        TrainingJobName=job,
        RoleArn=role,
        AlgorithmSpecification={"TrainingImage": IMAGE, "TrainingInputMode": "File"},
        HyperParameters={"sagemaker_program": json.dumps("entry.py"), "sagemaker_submit_directory": json.dumps(src),
                         "sagemaker_region": json.dumps(REGION)},
        Environment={"HF_TOKEN_SECRET": SECRET, "EPOCHS": epochs, "LORA_R": "64", "LORA_ALPHA": "128", "LR": "1e-4",
                     "BATCH": batch, "GRAD_ACC": grad_acc, "EVAL_BATCH_TRAIN": batch, "LOAD_4BIT": "1" if four_bit else "0", "AUTO_SIZE": "1" if auto else "0", "EVAL_BATCH": eval_batch, "MAX_LEN": "1280", "N_EVAL": n_eval, "HF_HUB_ENABLE_HF_TRANSFER": "0"} | env_extra,
        InputDataConfig=[channel("train"), channel("val"), channel("test")] + ([{"ChannelName": "adapter", "DataSource": {"S3DataSource": {
            "S3DataType": "S3Prefix", "S3Uri": adapter_s3, "S3DataDistributionType": "FullyReplicated"}}}] if adapter_s3 else []),
        OutputDataConfig={"S3OutputPath": f"s3://{BUCKET}/output/", "CompressionType": "NONE"},
        CheckpointConfig={"S3Uri": f"s3://{BUCKET}/checkpoints/{job}/", "LocalPath": "/opt/ml/checkpoints"},
        ResourceConfig={"InstanceType": instance, "InstanceCount": 1, "VolumeSizeInGB": 300},
        StoppingCondition={"MaxRuntimeInSeconds": 6 * 3600},
        Tags=[{"Key": "project", "Value": "saans"}],
    )
    print(f"started {job} on {instance}\noutput: s3://{BUCKET}/output/{job}/")


def status(job: str | None) -> None:
    sm = s.client("sagemaker")
    if not job:
        job = sm.list_training_jobs(NameContains="saans-medgemma-ft", SortBy="CreationTime", SortOrder="Descending",
                                    MaxResults=1)["TrainingJobSummaries"][0]["TrainingJobName"]
    d = sm.describe_training_job(TrainingJobName=job)
    print(job, d["TrainingJobStatus"], d.get("SecondaryStatus"), d.get("FailureReason", ""))
    for t in d.get("SecondaryStatusTransitions", [])[-3:]:
        print(" ", t["Status"], t.get("StatusMessage", ""))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["setup", "start", "status"])
    p.add_argument("--data", default=os.path.expanduser("~/Desktop/saans-medgemma-bedrock-9993.jsonl"))
    p.add_argument("--instance", default="ml.g6e.12xlarge")
    p.add_argument("--epochs", default="2")
    p.add_argument("--job")
    p.add_argument("--batch", default="4")
    p.add_argument("--grad-acc", default="2")
    p.add_argument("--four-bit", action="store_true", help="QLoRA, for 24 GB GPUs")
    p.add_argument("--auto", action="store_true", help="choose bf16/QLoRA and batch from the GPUs at run time")
    p.add_argument("--adapter-s3", help="skip training: merge + evaluate this saved adapter (S3 prefix)")
    p.add_argument("--n-eval", default="400")
    p.add_argument("--eval-batch", default="8")
    a = p.parse_args()
    {"setup": lambda: setup(a.data), "start": lambda: start(a.instance, a.epochs, a.job, a.batch, a.grad_acc, a.four_bit, a.auto, a.adapter_s3, a.n_eval, a.eval_batch), "status": lambda: status(a.job)}[a.cmd]()
