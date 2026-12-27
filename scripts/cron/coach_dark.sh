#!/usr/bin/env bash
# Hermes cron: health-logging-gap — a message when food logging has stopped for a while.
# It speaks only on day 2, 5, 10 and 20 of a gap, then at most every 14 days, and only if
# the daily message budget allows. Sends itself via the Bot API.
# Registered --no-agent, so all output goes to the log and stdout stays empty (= silent).
set -uo pipefail
export HERMES_VAULT="${HERMES_VAULT:-/home/hermes/vault}"
LOG="$HOME/.hermes/health/coach.log"
mkdir -p "$(dirname "$LOG")"
{ echo "=== $(date -Is) logging-gap ==="; /usr/bin/python3 "$HOME/.hermes/scripts/fitness/coach.py" --mode logging-gap; } >> "$LOG" 2>&1
# no stdout on purpose (--no-agent → empty = silent; the message, if any, was already sent)
