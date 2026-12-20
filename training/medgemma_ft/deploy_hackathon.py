"""Deploy the verified Hackathon adapter in Sydney using the existing Saans production stack."""

import json
import time
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from saans.agents.clinical import CLINICAL_SYSTEM, clinical_opinion_checked
from saans.llm.sagemaker import SageMakerChatClient

REGION = "ap-southeast-2"
ACCOUNT = "790072401500"
BUCKET = f"saans-ft-{ACCOUNT}-{REGION}"
SOURCE = "saans-merge-g5-2xlarge-174201"
JOB = "saans-merge-hackathon-35533434"
ADAPTER = "imports/hackathon-35533434/adapter/"
OUTPUT = f"output/{JOB}/output/"
MODEL_PATH = OUTPUT + "model/"
ENDPOINT = "saans-medgemma-hackathon-35533434"
BASE = "saans-medgemma-base-bench"
STACK = "saans-prod-api"
ROLE = "saans-medgemma-sagemaker-role"
POLICY = "ReadSaansHackathon35533434"
CHECKSUMS = {
    "adapter_config.json": "GoUTDrNeX9zTZk5PNDqGMS8Q0lKD8HdtiY9ikOdVv3Q=",
    "adapter_model.safetensors": "uwsmCMYjvktCF3ZDCt7a5kFVvhoHqVfbi7il0G/ogV4=",
}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def existing(describe, **params):
    try:
        return describe(**params)
    except ClientError as exc:
        detail = exc.response["Error"]
        if detail["Code"] in ("ResourceNotFound", "NoSuchEntity") or (
            detail["Code"] == "ValidationException"
            and "could not find" in detail["Message"].lower()
        ):
            return None
        raise


def merge(sm, s3):
    keys = {
        o["Key"]
        for o in s3.list_objects_v2(Bucket=BUCKET, Prefix=ADAPTER).get("Contents", [])
    }
    require(keys == {ADAPTER + k for k in CHECKSUMS}, "Unexpected adapter folder")
    for key, expected in CHECKSUMS.items():
        head = s3.head_object(Bucket=BUCKET, Key=ADAPTER + key, ChecksumMode="ENABLED")
        require(head.get("ChecksumSHA256") == expected, "Wrong S3 adapter checksum")
    job = existing(sm.describe_training_job, TrainingJobName=JOB)
    if job is None:
        src = sm.describe_training_job(TrainingJobName=SOURCE)
        require(
            src["TrainingJobStatus"] == "Completed"
            and src["Environment"]["MODE"] == "merge_only",
            "Invalid source job",
        )
        require(
            src["HyperParameters"]["sagemaker_submit_directory"]
            == json.dumps(f"s3://{BUCKET}/code/sourcedir-1797768724.tar.gz"),
            "Unexpected merge code",
        )
        channels = [
            c for c in src["InputDataConfig"] if c["ChannelName"] in ("test", "adapter")
        ]
        require(len(channels) == 2, "Missing test or adapter channel")
        for c in channels:
            if c["ChannelName"] == "adapter":
                c["DataSource"]["S3DataSource"]["S3Uri"] = f"s3://{BUCKET}/{ADAPTER}"
        sm.create_training_job(
            TrainingJobName=JOB,
            AlgorithmSpecification=src["AlgorithmSpecification"],
            RoleArn=src["RoleArn"],
            InputDataConfig=channels,
            HyperParameters=src["HyperParameters"],
            Environment={**src["Environment"], "N_EVAL": "48"},
            ResourceConfig={
                "InstanceType": "ml.g5.2xlarge",
                "InstanceCount": 1,
                "VolumeSizeInGB": 300,
            },
            OutputDataConfig={
                "S3OutputPath": f"s3://{BUCKET}/output/",
                "CompressionType": "NONE",
            },
            StoppingCondition={"MaxRuntimeInSeconds": 3600},
            Tags=[{"Key": "project", "Value": "saans"}],
        )
    for _ in range(240):
        job = sm.describe_training_job(TrainingJobName=JOB)
        require(
            job["Environment"].get("MODE") == "merge_only"
            and any(
                c["ChannelName"] == "adapter"
                and c["DataSource"]["S3DataSource"]["S3Uri"]
                == f"s3://{BUCKET}/{ADAPTER}"
                for c in job["InputDataConfig"]
            ),
            "Existing job is for a different adapter",
        )
        status = job["TrainingJobStatus"]
        print(JOB, status, job.get("SecondaryStatus", ""))
        if status == "Completed":
            require(
                job["ModelArtifacts"]["S3ModelArtifacts"].rstrip("/")
                == f"s3://{BUCKET}/{MODEL_PATH}".rstrip("/"),
                "Unexpected output location",
            )
            return
        require(status == "InProgress", job.get("FailureReason", status))
        time.sleep(20)
    raise TimeoutError("Merge is still pending. Check SageMaker before retrying.")


def validate(s3):
    def fetch(key):
        return s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()

    report = json.loads(fetch(OUTPUT + "output/eval_results.json"))["fine_tuned"]
    print("Synthetic evaluation", report)
    require(
        report["n"] == 48
        and all(
            report[k] == 1
            for k in (
                "json_ok",
                "keys_exact",
                "condition_exact",
                "precautions_ok",
                "no_drug_or_dose",
                "no_softening_referral",
            )
        ),
        "Evaluation check failed. Leaving production unchanged.",
    )
    files = {
        o["Key"][len(MODEL_PATH) :]: o["Size"]
        for o in s3.list_objects_v2(Bucket=BUCKET, Prefix=MODEL_PATH)["Contents"]
    }
    expected = [5637144744, 3956309782, 3972084802, 2316935660]
    require(
        [files.get(f"model-{i:05d}-of-00004.safetensors") for i in range(1, 5)]
        == expected,
        "Missing or unexpected model shards",
    )
    require(
        all(
            files.get(k)
            for k in [
                "config.json",
                "tokenizer.json",
                "model.safetensors.index.json",
                "chat_template.jinja",
            ]
        ),
        "Model metadata is incomplete",
    )


def grant_read(iam):
    # No bucket-wide reads or writes. The AWS-managed S3 encryption key needs no custom KMS grant.
    arn = f"arn:aws:s3:::{BUCKET}"
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": "s3:GetObject",
                "Resource": arn + "/" + MODEL_PATH + "*",
            },
            {
                "Effect": "Allow",
                "Action": "s3:ListBucket",
                "Resource": arn,
                "Condition": {"StringLike": {"s3:prefix": MODEL_PATH + "*"}},
            },
            {"Effect": "Allow", "Action": "s3:GetBucketLocation", "Resource": arn},
        ],
    }
    args = {"RoleName": ROLE, "PolicyName": POLICY}
    old = existing(iam.get_role_policy, **args)
    if old:
        require(old["PolicyDocument"] == policy, "Conflicting role policy")
    else:
        iam.put_role_policy(**args, PolicyDocument=json.dumps(policy))
        time.sleep(10)


def serve(sm):
    name = ENDPOINT + "-model"
    cfg = ENDPOINT + "-config"
    uri = f"s3://{BUCKET}/{MODEL_PATH}"
    model = existing(sm.describe_model, ModelName=name)
    if not model:
        base = sm.describe_model(ModelName=BASE + "-model")
        require(
            base["ExecutionRoleArn"] == f"arn:aws:iam::{ACCOUNT}:role/{ROLE}",
            "Unexpected model role",
        )
        container = base["PrimaryContainer"]
        env = {
            k: v
            for k, v in container["Environment"].items()
            if k.startswith("SM_VLLM_")
        }
        env["SM_VLLM_MODEL"] = "/opt/ml/model"
        sm.create_model(
            ModelName=name,
            ExecutionRoleArn=base["ExecutionRoleArn"],
            PrimaryContainer={
                "Image": container["Image"],
                "Environment": env,
                "ModelDataSource": {
                    "S3DataSource": {
                        "S3Uri": uri,
                        "S3DataType": "S3Prefix",
                        "CompressionType": "None",
                    }
                },
            },
        )
    else:
        require(
            model["PrimaryContainer"]["ModelDataSource"]["S3DataSource"]["S3Uri"]
            == uri,
            "Model name in use",
        )
    config = existing(sm.describe_endpoint_config, EndpointConfigName=cfg)
    if not config:
        variant = sm.describe_endpoint_config(EndpointConfigName=BASE + "-config")[
            "ProductionVariants"
        ][0]
        sm.create_endpoint_config(
            EndpointConfigName=cfg,
            ProductionVariants=[
                {**variant, "ModelName": name, "InitialInstanceCount": 1}
            ],
        )
    else:
        require(
            [v["ModelName"] for v in config["ProductionVariants"]] == [name],
            "Config name in use",
        )
    endpoint = existing(sm.describe_endpoint, EndpointName=ENDPOINT)
    if not endpoint:
        sm.create_endpoint(EndpointName=ENDPOINT, EndpointConfigName=cfg)
    for _ in range(150):
        desc = sm.describe_endpoint(EndpointName=ENDPOINT)
        require(desc["EndpointConfigName"] == cfg, "Endpoint name in use")
        print(ENDPOINT, desc["EndpointStatus"])
        if desc["EndpointStatus"] == "InService":
            return
        require(
            desc["EndpointStatus"] == "Creating",
            desc.get("FailureReason", desc["EndpointStatus"]),
        )
        time.sleep(20)
    raise TimeoutError("Endpoint provisioning is still pending. Check SageMaker.")


def smoke(client):
    seen = set()
    with Path(__file__).with_name("data.jsonl").open() as records:
        for line in records:
            row = json.loads(line)
            label = row["meta"]["class"]
            if row["meta"]["split"] != "test_synthetic" or label in seen:
                continue
            system, user, reference = row["messages"]
            require(
                system["content"] == CLINICAL_SYSTEM, "Live and test prompts differ"
            )
            case = json.loads(user["content"].split("<case>")[1].split("</case>")[0])
            opinion, error = clinical_opinion_checked(client, case)
            require(
                opinion and opinion.consistent_with_rules,
                error or "Conflicting opinion",
            )
            require(
                opinion.probable_condition
                == json.loads(reference["content"])["probable_condition"],
                "Unexpected advisory label for " + label,
            )
            print("Verified", label, opinion.latency_ms, "ms")
            seen.add(label)
            if len(seen) == 5:
                break
    require(
        seen == {"REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL"},
        "Incomplete live check",
    )


def switch(cf, functions):
    stack = cf.describe_stacks(StackName=STACK)["Stacks"][0]
    require(
        stack["StackStatus"]
        in ("CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE"),
        "A deployment is in progress",
    )
    key = "MedgemmaEndpointName"
    params = {p["ParameterKey"]: p["ParameterValue"] for p in stack["Parameters"]}
    require(
        params[key] in ("saans-medgemma", ENDPOINT),
        "Another model was selected during deployment",
    )
    if params[key] != ENDPOINT:
        cf.update_stack(
            StackName=STACK,
            UsePreviousTemplate=True,
            Capabilities=["CAPABILITY_IAM", "CAPABILITY_AUTO_EXPAND"],
            Parameters=[
                {
                    "ParameterKey": k,
                    **(
                        {"ParameterValue": ENDPOINT}
                        if k == key
                        else {"UsePreviousValue": True}
                    ),
                }
                for k in params
            ],
        )
        cf.get_waiter("stack_update_complete").wait(
            StackName=STACK, WaiterConfig={"Delay": 10, "MaxAttempts": 100}
        )
    fn = cf.describe_stack_resource(StackName=STACK, LogicalResourceId="ApiFunction")[
        "StackResourceDetail"
    ]
    config = functions.get_function_configuration(FunctionName=fn["PhysicalResourceId"])
    require(
        config["Environment"]["Variables"]["MEDGEMMA_ENDPOINT"] == ENDPOINT
        and config["LastUpdateStatus"] == "Successful",
        "Could not verify production Lambda",
    )
    print("Production API verified against", ENDPOINT)


def main():
    session = boto3.Session(profile_name="default", region_name=REGION)
    require(
        session.client("sts").get_caller_identity()["Account"] == ACCOUNT,
        "Wrong account",
    )
    sm, s3 = session.client("sagemaker"), session.client("s3")
    merge(sm, s3)
    validate(s3)
    grant_read(session.client("iam"))
    serve(sm)
    smoke(
        SageMakerChatClient(
            ENDPOINT,
            region=REGION,
            client=session.client(
                "sagemaker-runtime",
                config=Config(
                    read_timeout=9, connect_timeout=1, retries={"total_max_attempts": 1}
                ),
            ),
            timeout_s=9,
            retries=0,
        )
    )
    switch(session.client("cloudformation"), session.client("lambda"))


if __name__ == "__main__":
    main()
