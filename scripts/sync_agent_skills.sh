#!/usr/bin/env bash
#
# sync_agent_skills.sh — bring the agent's own skill edits back from the server.
#
# The agent can edit skills/*/SKILL.md on the server as it learns. Those edits exist only in
# the server's working tree. This copies them into this repo with a 3-way merge, so a deploy
# does not overwrite them:
#
#   base   = the server's committed version (what was last deployed)
#   theirs = the server's working file (base + the agent's edits)
#   ours   = this repo's file (base + your edits)
#
# Edits that don't overlap are merged and committed. If you and the agent changed the same
# lines, nothing is overwritten: the merge is written to <file>.SYNC_CONFLICT and the script
# exits 1. New files are copied in. Files deleted on the server are reported and kept here.
#
# Usage:
#   scripts/sync_agent_skills.sh            # capture and commit (deploy.sh runs this)
#   scripts/sync_agent_skills.sh --dry-run  # say what it would capture, write nothing
#
# Exit: 0 = captured, or nothing to do · 1 = conflicts, or the server could not be read.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
[ -f "$REPO/.env" ] && { set -a; . "$REPO/.env"; set +a; }
: "${VPS_HOST:?set VPS_HOST in .env (see .env.example)}"
: "${VPS_SSH_KEY:?set VPS_SSH_KEY in .env (see .env.example)}"
VPS_REPO_PATH="${VPS_REPO_PATH:-/home/hermes/sparsh-hermes-agent}"
DRY=false
[ "${1:-}" = "--dry-run" ] && DRY=true

# -n: ssh must not read this script's stdin, or it would eat the file list in the loop below
on_server() { ssh -n -i "$VPS_SSH_KEY" "$VPS_HOST" "$@"; }
fail() { echo "[sync] ❌ $*" >&2; exit 1; }

cd "$REPO"
echo "[sync] checking the server for skill edits..."
# An empty list must mean "no edits", never "could not look".
changes="$(on_server "cd '$VPS_REPO_PATH' && git -c core.quotePath=false status --porcelain -uall -- skills/")" \
  || fail "could not read the server's skills folder; nothing was captured"
if [ -z "$changes" ]; then
  echo "[sync] none"
  exit 0
fi

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
captured=0; conflicts=0

while IFS= read -r line; do
  code="${line:0:2}"; path="${line:3}"
  case "$code" in
    *D*) echo "[sync]  kept     $path (deleted on the server)"; continue ;;
    *R*) fail "$path was renamed on the server; copy it by hand" ;;
  esac
  on_server "cat '$VPS_REPO_PATH/$path'" > "$TMP/theirs" || fail "could not read $path"
  if [ ! -f "$path" ]; then
    $DRY || { mkdir -p "$(dirname "$path")"; cp "$TMP/theirs" "$path"; }
    captured=$((captured + 1)); echo "[sync]  new      $path"
    continue
  fi
  # A file the server never committed has no base; merge it against an empty one.
  if [ "$code" = "??" ]; then : > "$TMP/base"
  else on_server "cd '$VPS_REPO_PATH' && git show HEAD:'$path'" > "$TMP/base" || fail "could not read the committed $path"
  fi
  if git merge-file -q -p "$path" "$TMP/base" "$TMP/theirs" > "$TMP/merged"; then
    cmp -s "$TMP/merged" "$path" && continue
    $DRY || cp "$TMP/merged" "$path"
    captured=$((captured + 1)); echo "[sync]  merged   $path"
  else
    $DRY || cp "$TMP/merged" "$path.SYNC_CONFLICT"
    conflicts=$((conflicts + 1)); echo "[sync]  CONFLICT $path"
  fi
done <<< "$changes"

if [ "$conflicts" -gt 0 ]; then
  echo "[sync] $conflicts file(s) were changed on the same lines here and on the server." >&2
  echo "[sync] 1. Merge each .SYNC_CONFLICT file into the real one, delete it and commit." >&2
  echo "[sync] 2. On the server, in $VPS_REPO_PATH: git stash push -u -- skills/" >&2
  echo "[sync] 3. Run deploy.sh again." >&2
  exit 1
fi
if $DRY; then
  echo "[sync] dry run: would capture $captured file(s)"
elif [ -n "$(git status --porcelain -- skills/)" ]; then
  git add skills/
  git commit -q -m "sync: capture the agent's skill edits from the server" -- skills/
  echo "[sync] captured $captured file(s) and committed them"
else
  echo "[sync] nothing new to capture"
fi
