#!/usr/bin/env bash
# Build the web app against the deployed API and publish it to Amplify Hosting (manual deployment, no GitHub).
# Usage: infra/deploy-web.sh [stage] [branch]    Needs: aws login (profile saans), npm, zip, an Amplify app named saans-check-web.
set -euo pipefail
cd "$(dirname "$0")/.."
STAGE=${1:-dev}
BRANCH=${2:-main}
export AWS_PROFILE=${AWS_PROFILE:-saans} AWS_DEFAULT_REGION=ap-southeast-2
out() { aws cloudformation describe-stacks --stack-name "saans-$STAGE-api" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }

APP_ID=$(aws amplify list-apps --query "apps[?name=='saans-check-web'].appId | [0]" --output text)
if [ "$APP_ID" = "None" ]; then
  APP_ID=$(aws amplify create-app --name saans-check-web --platform WEB --query app.appId --output text \
    --custom-rules '[{"source":"</^[^.]+$|\\.(?!(css|gif|ico|jpg|js|mjs|wasm|onnx|png|txt|svg|woff|woff2|ttf|map|json|webp|mp3)$)([^.]+$)/>","target":"/index.html","status":"200"}]')
fi
aws amplify get-branch --app-id "$APP_ID" --branch-name "$BRANCH" >/dev/null 2>&1 || \
  aws amplify create-branch --app-id "$APP_ID" --branch-name "$BRANCH" --stage DEVELOPMENT >/dev/null

(cd frontend && VITE_API_URL="$(out ApiUrl)" VITE_COGNITO_REGION=ap-southeast-2 VITE_COGNITO_CLIENT_ID="$(out UserPoolClientId)" npm run build)

ZIP=$(mktemp -d)/site.zip
(cd frontend/dist && zip -qr "$ZIP" .)
read -r JOB URL < <(aws amplify create-deployment --app-id "$APP_ID" --branch-name "$BRANCH" \
  --query '[jobId,zipUploadUrl]' --output text)
curl -sf -X PUT -H "Content-Type: application/zip" --data-binary "@$ZIP" "$URL"
aws amplify start-deployment --app-id "$APP_ID" --branch-name "$BRANCH" --job-id "$JOB" >/dev/null
for _ in $(seq 60); do
  S=$(aws amplify get-job --app-id "$APP_ID" --branch-name "$BRANCH" --job-id "$JOB" --query job.summary.status --output text)
  [ "$S" = SUCCEED ] && break
  [ "$S" = FAILED ] && { echo "deployment failed" >&2; exit 1; }
  sleep 3
done
echo "https://$BRANCH.$APP_ID.amplifyapp.com"
