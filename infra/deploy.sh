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
# Talking-agent model from backend/.env (the key itself is never passed; the API reads it from Secrets Manager)
envval() { [ -f ../backend/.env ] && sed -n "s/^$1=//p" ../backend/.env | tail -1 | tr -d "\"' "; }
CHAT_PROVIDER=$(envval CHAT_PROVIDER); CHAT_PROVIDER=${CHAT_PROVIDER:-fake}
CHAT_MODEL=$(envval CHAT_MODEL); CHAT_MODEL=${CHAT_MODEL:-claude-haiku-4.5}
out() { aws cloudformation describe-stacks --stack-name "$1" --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text; }

aws cloudformation deploy --stack-name "saans-$STAGE-guardrail" --template-file guardrail.yaml \
  --parameter-overrides Stage="$STAGE" --no-fail-on-empty-changeset

sam validate --lint -t api.yaml
sam build -t api.yaml
sam deploy --stack-name "saans-$STAGE-api" --resolve-s3 --capabilities CAPABILITY_IAM \
  --no-confirm-changeset --no-fail-on-empty-changeset --parameter-overrides \
  Stage="$STAGE" \
  VisitsStreamArn="$(out "saans-$STAGE-data" VisitsStreamArn)" \
  VisitEventsStreamArn="$(out "saans-$STAGE-data" VisitEventsStreamArn)" \
  GuardrailId="$(out "saans-$STAGE-guardrail" GuardrailId)" \
  GuardrailVersion="$(out "saans-$STAGE-guardrail" GuardrailVersion)" \
  WebOrigin="$WEB_ORIGIN" \
  ChatProvider="$CHAT_PROVIDER" \
  ChatModel="$CHAT_MODEL"
