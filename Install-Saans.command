#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/Library/Android/sdk/platform-tools:$PATH"
if [ -x backend/.venv/bin/python ]; then
  exec backend/.venv/bin/python mobile/phone/check.py "$@"
fi
exec python3 mobile/phone/check.py "$@"
