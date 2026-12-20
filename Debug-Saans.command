#!/bin/bash
set -eu
cd "$(dirname "$0")"
exec ./Install-Saans.command --watch "$@"
