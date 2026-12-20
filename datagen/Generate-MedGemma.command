#!/bin/zsh
set -eu
cd "$(dirname "$0")/../backend"
export AWS_STS_REGIONAL_ENDPOINTS=regional
echo "Saans | 10,000 synthetic MedGemma advisories | hackathon-mfa | us-east-1"
echo "Uses billable Bedrock calls. Approved examples are checkpointed locally."
if [[ ! -f ../datagen/data/medgemma-advisory-10k/rules_reference/all.jsonl ]]; then
  .venv/bin/python -u -m eval.medgemma_data
fi
exec /usr/bin/caffeinate -i .venv/bin/python -u -m eval.medgemma_bedrock
