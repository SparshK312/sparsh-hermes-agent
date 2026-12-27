#!/usr/bin/env bash
# Hermes cron: morning inbox read. Runs BEFORE daily-note-prefill (06:50) so the note
# has something to insert. Registered --no-agent: output goes to the log, stdout stays
# empty, and the agent never sees the raw inbox. A failure exits non-zero.
set -uo pipefail
export HERMES_VAULT="${HERMES_VAULT:-/home/hermes/vault}"
LOG="$HOME/.hermes/health/email_triage.log"
mkdir -p "$(dirname "$LOG")"
{ echo "=== $(date -Is) email-triage ==="
  "$HOME/.hermes/hermes-agent/venv/bin/python" \
    "$HOME/.hermes/scripts/email/email_triage.py" --days 2
} >> "$LOG" 2>&1
