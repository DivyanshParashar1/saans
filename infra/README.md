# Infrastructure

Region **ap-southeast-2** (Sydney) for everything; use `--profile saans`.

| File | What |
|---|---|
| `template.yaml` | DynamoDB tables, stack `saans-dev-data` (already deployed) |
| `api.yaml` | SAM: HTTP API, Cognito PIN sign-in, API + pipeline Lambdas, S3 buckets, HMAC secret |
| `guardrail.yaml` | Bedrock Guardrail (denied topics: doses, other diagnoses, delaying referral; PII), stack `saans-dev-guardrail` |
| `deploy.sh`, `seed_demo.py`, `deploy-web.sh` | one-command deploy of the stacks, demo data + sign-in users, and the Amplify site |
| `medgemma/role.yaml` | SageMaker execution role for the model endpoint |
| `medgemma/endpoint.py` | deploy / status / smoke / stop / start / destroy for the MedGemma endpoint |

## Deploy runbook (dev, ap-southeast-2)

Needs `aws login` (profile `saans`, session ~2 h), `uv`, Docker not required (uses uv's Python 3.12), `npm`, `zip`.
The SageMaker endpoints stay stopped; the API works without them (intake gives keyword chips for danger signs only,
the slip uses the vetted template text, audio intake returns `speech_unavailable`).

```bash
# 0. once: data stack (template.yaml) is already deployed as saans-dev-data
# 1. guardrail + API (build, deploy). Second argument = the web origin allowed by CORS (the Amplify site)
infra/deploy.sh dev https://main.<amplifyAppId>.amplifyapp.com
# 2. demo data + Cognito sign-in users (refuses to run on non-empty tables). Random PINs go to the
#    gitignored infra/.demo-credentials
backend/.venv/bin/python infra/seed_demo.py --profile saans
# 3. build the web app against the deployed API and publish it to Amplify Hosting (creates the app and branch
#    on first run; SPA rewrite included; no GitHub connection)
infra/deploy-web.sh dev main        # prints the site URL
```

The Amplify app id is in the printed URL (`aws amplify list-apps --region ap-southeast-2`). Deploy order for a
fresh account: step 3's app creation first (to learn the URL), then step 1 with that origin, then 2, then 3.

Web build variables (set by `deploy-web.sh` from the stack outputs): `VITE_API_URL`, `VITE_COGNITO_REGION`,
`VITE_COGNITO_CLIENT_ID`. Without a client id (or with `VITE_AUTH=dev`) the app shows the local demo-worker picker.

**Cost (standing, per day):** Lambda, API Gateway, Cognito, Amplify and DynamoDB (on-demand) are idle-free; the
KMS key (~$0.03/day), two Secrets Manager secrets (~$0.03/day each) and Bedrock Guardrail (per use) are the fixed
items, about $0.15/day in total. A running MedGemma endpoint adds about $24/day: stop it when not in use.

**Tear down:**

```bash
export AWS_PROFILE=saans AWS_DEFAULT_REGION=ap-southeast-2
aws amplify delete-app --app-id <amplifyAppId>
aws cloudformation delete-stack --stack-name saans-dev-api         # DataLakeBucket is retained; empty + delete it by hand
aws cloudformation delete-stack --stack-name saans-dev-guardrail
# tables and sagemaker roles: saans-dev-data, saans-medgemma-role, saans-stt-role (only if you want them gone)
```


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

## Swapping in the fine-tuned model

The API never hard-codes a model: `saans.llm.factory.get_model_client()` reads `MEDGEMMA_ENDPOINT` (set from the
`MedgemmaEndpointName` stack parameter, which also scopes the Lambda's `sagemaker:InvokeEndpoint` permission).
The request is the OpenAI chat body `{"messages","max_tokens","temperature"}` and the reply is read from
`choices[0].message.content`; a fine-tuned (merged) MedGemma on the same vLLM container is identical. The prompts
and safety gates are the same for both models. (A LoRA module served by vLLM would additionally need a model name in
the request body; merge the adapter instead.)

1. Deploy the fine-tuned model as a second endpoint, leaving the base one untouched:

   ```bash
   python medgemma/endpoint.py deploy --endpoint-name saans-medgemma-ft --hf-model-id <org/merged-model>
   # or merged weights in S3 (the role in medgemma/role.yaml must be able to read the prefix):
   python medgemma/endpoint.py deploy --endpoint-name saans-medgemma-ft --model-s3-uri s3://<bucket>/<prefix>/
   python medgemma/endpoint.py smoke --endpoint-name saans-medgemma-ft
   ```

   Its SageMaker model and config are named `saans-medgemma-ft-model` / `-config`. Both endpoints cost ~$1/h each
   while running; `stop --endpoint-name ...` the one you do not use.

2. Switch the API (config only, no code change, no rebuild):

   ```bash
   infra/use-model.sh saans-medgemma-ft dev            # prints before/after; add --dry-run to only look
   infra/use-model.sh saans-medgemma dev               # roll back
   ```

   It runs `aws cloudformation update-stack --use-previous-template` on `saans-<stage>-api`, setting only
   `MedgemmaEndpointName` and keeping every other parameter (`UsePreviousValue`). Warns if the target endpoint is not
   `InService`.
