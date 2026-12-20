#!/bin/bash
# Resume safely after an interrupted console session. All resource names are deterministic.
set -euo pipefail
cd "$(dirname "$0")/../.."
./training/medgemma_ft/Upload-Hackathon.command
export PYTHONPATH="$PWD/backend"
exec backend/.venv/bin/python -u training/medgemma_ft/deploy_hackathon.py
