# Infrastructure

Region **ap-southeast-2** (Sydney) for everything; use `--profile saans`.

| File | What |
|---|---|
| `template.yaml` | DynamoDB tables, stack `saans-dev-data` (already deployed) |
| `api.yaml` | SAM: HTTP API, Cognito PIN sign-in, API + pipeline Lambdas, S3 buckets, HMAC secret |
| `medgemma/role.yaml` | SageMaker execution role for the model endpoint |
| `medgemma/endpoint.py` | deploy / status / smoke / stop / start / destroy for the MedGemma endpoint |

## 1. Serving stack (`api.yaml`)

```bash
python3 -m venv ~/.sam-venv && ~/.sam-venv/bin/pip install aws-sam-cli   # or: brew install aws-sam-cli
export AWS_PROFILE=saans AWS_DEFAULT_REGION=ap-southeast-2

VISITS=$(aws cloudformation describe-stacks --stack-name saans-dev-data \
  --query "Stacks[0].Outputs[?OutputKey=='VisitsStreamArn'].OutputValue" --output text)
EVENTS=$(aws cloudformation describe-stacks --stack-name saans-dev-data \
  --query "Stacks[0].Outputs[?OutputKey=='VisitEventsStreamArn'].OutputValue" --output text)

cd infra
sam validate --lint -t api.yaml
sam build -t api.yaml                  # needs python3.12 on PATH; otherwise add --use-container (needs Docker)
sam deploy --stack-name saans-dev-api --resolve-s3 --capabilities CAPABILITY_IAM \
  --region ap-southeast-2 --parameter-overrides \
  Stage=dev VisitsStreamArn=$VISITS VisitEventsStreamArn=$EVENTS
```

Optional parameters: `MedgemmaEndpointName` (default `saans-medgemma`), `GuardrailId`, `GuardrailVersion`.
The pipeline Lambda (`saans.pipeline.deidentify.handler`) and the API Lambda (`saans.api.app.handler`) must
exist in `backend/` before `sam deploy` succeeds.

**Packaging and symlinks.** `backend/rules` and `backend/datagen` are symlinks to `../datagen/...`. `sam build`
follows them and copies the real files into the package (checked with SAM CLI 1.x: both folders appear as
directories in `.aws-sam/build/ApiFunction`). No extra build step is needed. The package also contains
`tests/` and the dev requirements (harmless, ~1 MB); `.venv` is skipped.
Dependencies come from `backend/requirements.txt` and are built for arm64 Linux wheels.

Outputs: `ApiUrl`, `UserPoolId`, `UserPoolClientId`, `OutputsBucketName`, `DataLakeBucketName`, `HmacSecretArn`.
The data-lake bucket is retained if the stack is deleted.

## 2. First health worker

Workers sign in with phone number + 4-digit PIN (Cognito custom auth, no self sign-up). Create one (writes the
Cognito user and the DynamoDB row; `workerId` is the Cognito `sub`):

```bash
cd backend && .venv/bin/python -m saans.auth.admin --profile saans \
  --user-pool-id <UserPoolId> --phone 9876543210 --name "Sunita Devi" \
  --role ANM --facility-id <facilityId> --pin 1234
```

The app signs in with `InitiateAuth(AuthFlow=CUSTOM_AUTH, USERNAME=+919876543210)` then
`RespondToAuthChallenge(CUSTOM_CHALLENGE, ANSWER=<pin>)`. Three wrong PINs fail the attempt. The PIN is stored only
as `pbkdf2$<iterations>$<salt_b64>$<hash_b64>` in `custom:pin_hash`, which the app client cannot read or write.

## 3. MedGemma endpoint

Container: SageMaker **vLLM deep-learning container** `763104351884.dkr.ecr.ap-southeast-2.amazonaws.com/vllm:0.19.1-gpu-py312-cu129-ubuntu22.04-sagemaker`,
the image JumpStart uses for `huggingface-vlm-gemma-4-e4b-it` (confirmed present in ECR for this Region). vLLM serves
the OpenAI chat format on `/invocations`: request `{"messages":[...],"max_tokens","temperature"}`, reply
`choices[0].message.content`. Instance `ml.g6.xlarge` (L4 24 GB).

Prerequisites: secret `saans/hf-token` (plain-string Hugging Face token, with the MedGemma terms accepted) exists in ap-southeast-2.

```bash
aws cloudformation deploy --stack-name saans-medgemma-role --template-file medgemma/role.yaml \
  --capabilities CAPABILITY_NAMED_IAM --region ap-southeast-2 --profile saans

python3.11 -m venv /tmp/mg && /tmp/mg/bin/pip install boto3   # or use backend/.venv
python medgemma/endpoint.py deploy     # 10-25 min: image pull, weights download, vLLM warm-up
python medgemma/endpoint.py smoke      # one Hindi chat call
python medgemma/endpoint.py status
python medgemma/endpoint.py stop       # delete the endpoint, keep model + config
python medgemma/endpoint.py start      # recreate from the kept config (another 10-25 min)
python medgemma/endpoint.py destroy    # remove everything
```

**Cost:** about $1/hour while the endpoint exists (ml.g6.xlarge), nothing when stopped. Stop it when not
demoing or testing. Allow ~15-25 min after `start` before the first request.

Notes: the HF token is read from Secrets Manager at deploy time and stored as a container environment variable in
the SageMaker model (visible to anyone with `sagemaker:DescribeModel`); it is never printed. The model id defaults to
`google/medgemma-2-E4B-it` (`--hf-model-id` to change). To swap in the fine-tuned model later, point
`--hf-model-id` at the merged weights or add a LoRA module and redeploy.
