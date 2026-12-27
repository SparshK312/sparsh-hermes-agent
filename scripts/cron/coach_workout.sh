#!/usr/bin/env bash
# Hermes cron: health-workout-check — training reminder.
# coach.py stays SILENT unless the week is behind its planned sessions AND the message
# budget allows. Sends itself via Bot API.
set -uo pipefail
export HERMES_VAULT="${HERMES_VAULT:-/home/hermes/vault}"
exec /usr/bin/python3 "$HOME/.hermes/scripts/fitness/coach.py" --mode workout-check
