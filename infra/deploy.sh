#!/usr/bin/env bash
# Build and deploy the guardrail + API stacks (ap-southeast-2). Usage: infra/deploy.sh [stage] [web-origin]
# Needs: aws login (profile saans), uv. Web origin = the Amplify site, e.g. https://main.<appId>.amplifyapp.com
set -euo pipefail
cd "$(dirname "$0")"
STAGE=${1:-dev}
WEB_ORIGIN=${2:-http://localhost:5173}
export AWS_PROFILE=${AWS_PROFILE:-saans} AWS_DEFAULT_REGION=ap-southeast-2
PY312=$(uv python find 3.12)
export PATH="$(dirname "$PY312"):$PATH"
sam() { uvx --from aws-sam-cli sam "$@"; }
# A local developer .env must never select the production chat model.
if [[ "$STAGE" == prod ]]; then
  GNANI_SECRET_ID=${GNANI_SECRET_ID:-saans_prod/GNANI_API_KEY}
  CHAT_PROVIDER=bedrock
  CHAT_MODEL=${DEPLOY_CHAT_MODEL:-qwen3-235b}
  if [[ "${DEPLOY_CHAT_PROVIDER:-bedrock}" != bedrock ]]; then
    echo "Production chat requires Bedrock." >&2
    exit 1
  fi
else
  envval() { [ -f ../backend/.env ] && sed -n "s/^$1=//p" ../backend/.env | tail -1 | tr -d "\"' "; }
  CHAT_PROVIDER=${DEPLOY_CHAT_PROVIDER:-$(envval CHAT_PROVIDER)}; CHAT_PROVIDER=${CHAT_PROVIDER:-fake}
  CHAT_MODEL=${DEPLOY_CHAT_MODEL:-$(envval CHAT_MODEL)}; CHAT_MODEL=${CHAT_MODEL:-qwen3-235b}
fi
# Optional CloudFormation service role (CFN_ROLE_ARN), needed when the login session cannot be forwarded
ROLE=(); [ -n "${CFN_ROLE_ARN:-}" ] && ROLE=(--role-arn "$CFN_ROLE_ARN")
out() { aws cloudformation describe-stacks --stack-name "$1" --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text; }

aws cloudformation deploy --stack-name "saans-$STAGE-guardrail" --template-file guardrail.yaml ${ROLE[@]+"${ROLE[@]}"} \
  --parameter-overrides Stage="$STAGE" --no-fail-on-empty-changeset

sam validate --lint -t api.yaml
sam build -t api.yaml
PARAMS=(
  Stage="$STAGE"
  ConsentsStreamArn="$(out "saans-$STAGE-data" ConsentsStreamArn)"
  VisitsStreamArn="$(out "saans-$STAGE-data" VisitsStreamArn)"
  VisitEventsStreamArn="$(out "saans-$STAGE-data" VisitEventsStreamArn)"
  GuardrailId="$(out "saans-$STAGE-guardrail" GuardrailId)"
  GuardrailVersion="$(out "saans-$STAGE-guardrail" GuardrailVersion)"
  WebOrigin="$WEB_ORIGIN"
  ChatProvider="$CHAT_PROVIDER"
  ChatModel="$CHAT_MODEL"
  GnaniSecretId="${GNANI_SECRET_ID:-saans/gnani-key}"
)
if [ -n "${CFN_ROLE_ARN:-}" ]; then
  # Package with SAM, then deploy with the template inline: CloudFormation fetches an S3 template URL with the
  # caller's (forwarded) credentials, which fails for some login sessions even with a service role.
  sam package --resolve-s3 --output-template-file .aws-sam/packaged.yaml
  aws cloudformation deploy --stack-name "saans-$STAGE-api" --template-file .aws-sam/packaged.yaml "${ROLE[@]}" \
    --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND --no-fail-on-empty-changeset --parameter-overrides "${PARAMS[@]}"
else
  sam deploy --stack-name "saans-$STAGE-api" --resolve-s3 --capabilities CAPABILITY_IAM \
    --no-confirm-changeset --no-fail-on-empty-changeset --parameter-overrides "${PARAMS[@]}"
fi
