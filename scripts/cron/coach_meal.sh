#!/usr/bin/env bash
# Hermes cron: health-intake-check — midday intake check.
# coach.py stays SILENT (just the wakeAgent gate) unless intake is behind the day's pace
# AND the message budget allows. Sends itself via Bot API.
set -uo pipefail
export HERMES_VAULT="${HERMES_VAULT:-/home/hermes/vault}"
exec /usr/bin/python3 "$HOME/.hermes/scripts/fitness/coach.py" --mode intake-check
