#!/usr/bin/env bash
# Point the deployed API at a different MedGemma SageMaker endpoint (e.g. the fine-tuned one).
# Usage: infra/use-model.sh <endpoint-name> [stage] [--dry-run]
# Updates only the MedgemmaEndpointName parameter of saans-<stage>-api (all other parameters keep their
# previous value, same template), which sets the Lambda env MEDGEMMA_ENDPOINT and the IAM invoke permission.
# Needs: aws login (profile saans). Roll back by running it again with the old endpoint name.
set -euo pipefail
ENDPOINT=${1:?usage: use-model.sh <endpoint-name> [stage] [--dry-run]}
STAGE=${2:-dev}
DRY=${3:-}
[ "$STAGE" = "--dry-run" ] && { STAGE=dev; DRY=--dry-run; }
export AWS_PROFILE=${AWS_PROFILE:-saans} AWS_DEFAULT_REGION=ap-southeast-2
STACK="saans-$STAGE-api"
param() { aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Parameters[?ParameterKey=='$1'].ParameterValue" --output text; }

BEFORE=$(param MedgemmaEndpointName)
STATUS=$(aws sagemaker describe-endpoint --endpoint-name "$ENDPOINT" --query EndpointStatus --output text 2>/dev/null || echo MISSING)
echo "stack:    $STACK"
echo "before:   MedgemmaEndpointName=$BEFORE"
echo "after:    MedgemmaEndpointName=$ENDPOINT  (endpoint status: $STATUS)"
[ "$STATUS" = "InService" ] || echo "warning: $ENDPOINT is not InService; the API would fall back to template text until it is." >&2
[ "$BEFORE" = "$ENDPOINT" ] && { echo "already set; nothing to do"; exit 0; }
[ "$DRY" = "--dry-run" ] && { echo "dry run: no change made"; exit 0; }

PARAMS=()
for key in $(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Parameters[].ParameterKey" --output text); do
  if [ "$key" = MedgemmaEndpointName ]; then
    PARAMS+=("ParameterKey=$key,ParameterValue=$ENDPOINT")
  else
    PARAMS+=("ParameterKey=$key,UsePreviousValue=true")
  fi
done

aws cloudformation update-stack --stack-name "$STACK" --use-previous-template \
  --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND --parameters "${PARAMS[@]}" >/dev/null
echo "updating $STACK ..."
aws cloudformation wait stack-update-complete --stack-name "$STACK"
echo "done:     MedgemmaEndpointName $BEFORE -> $(param MedgemmaEndpointName)"
