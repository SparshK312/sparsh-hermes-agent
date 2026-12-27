#!/usr/bin/env bash
#
# deploy.sh — ship this repo from your laptop to the server.
#
#   ./scripts/deploy.sh                full deploy
#   ./scripts/deploy.sh --pull-only    skip the skill sync and the push
#   ./scripts/deploy.sh --no-sync      skip only the skill sync
#   ./scripts/deploy.sh --no-restart   don't restart the services
#
# Steps: bring back the agent's skill edits, run the tests, git push, git pull on the server,
# copy the files Hermes runs into ~/.hermes, then restart. Any failure stops the deploy.
#
# Before the first run: push this repo to your own fork, clone that fork on the server
# (docs/HOSTING.md), and fill in the Deploy section of .env (see .env.example).
#
# It never edits ~/.hermes/config.yaml, ~/.hermes/.env or the scheduled jobs.

set -euo pipefail
cd "$(dirname "$0")/.."

PUSH=true; SYNC=true; RESTART=true
for arg in "$@"; do
  case "$arg" in
    --pull-only) PUSH=false; SYNC=false ;;
    --no-sync) SYNC=false ;;
    --no-restart) RESTART=false ;;
    -h|--help) sed -n '3,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (see --help)" >&2; exit 1 ;;
  esac
done

[ -f .env ] && { set -a; . ./.env; set +a; }
: "${VPS_HOST:?set VPS_HOST in .env (see .env.example)}"
: "${VPS_SSH_KEY:?set VPS_SSH_KEY in .env (see .env.example)}"
VPS_REPO_PATH="${VPS_REPO_PATH:-/home/hermes/sparsh-hermes-agent}"
VPS_ROOT_HOST="${VPS_ROOT_HOST:-root@${VPS_HOST#*@}}"      # restarting services needs root
HERMES_SERVICE="${HERMES_SERVICE:-hermes-gateway.service}"

fail() { echo "❌ $*" >&2; exit 1; }
on_server() { ssh -i "$VPS_SSH_KEY" "$VPS_HOST" "$@"; }

if $PUSH && [ -n "$(git status --porcelain)" ]; then
  git status --short
  fail "commit or stash these changes first"
fi

# ----- 1. Skill edits the agent made on the server -----
if $SYNC; then
  echo "[1/5] Skill edits on the server"
  ./scripts/sync_agent_skills.sh || fail "skill sync failed, so nothing was deployed"
fi

# ----- 2. Tests. A missing test file or a missing environment is a failure. -----
echo "[2/5] Tests"
PY=.venv-tests/bin/python
[ -x "$PY" ] || fail "no test environment. Create it:
   python3 -m venv .venv-tests && .venv-tests/bin/pip install pytest pyyaml"
run_test() {
  local out
  if out="$("$PY" "$@" 2>&1)"; then echo "  ✓ $*"
  else echo "$out" | tail -40; fail "failed: $*"
  fi
}
run_test -m pytest tests -q
run_test scripts/vault/test_log_append.py
run_test scripts/hae/test_wearable_invariants.py
run_test scripts/fitness/test_health_cards.py
run_test scripts/fitness/test_exercise_playbook.py
run_test plugins/vault-write-guard/test_decide.py

# ----- 3. Push -----
EXPECT=""
if $PUSH; then
  echo "[3/5] Push"
  git push
  EXPECT="$(git rev-parse HEAD)"
fi

# ----- 4. Pull and copy, on the server -----
echo "[4/5] Copy on $VPS_HOST"
COPY=0
on_server "REPO='$VPS_REPO_PATH' SYNCED=$SYNC EXPECT='$EXPECT' bash -s" <<'REMOTE' || COPY=$?
set -euo pipefail
cd "$REPO"

# The skill edits were merged into the commit we are about to pull. Stash the server's copy
# so the pull can go ahead. The stash is kept as a backup: see `git stash list`.
if [ "$SYNCED" = true ] && [ -n "$(git status --porcelain -- skills/)" ]; then
  git stash push -q -u -m "skill edits before deploy $(date +%F)" -- skills/
fi
git pull --ff-only --quiet </dev/null
if [ -n "$EXPECT" ] && [ "$(git rev-parse HEAD)" != "$EXPECT" ]; then
  echo "❌ the server pulled $(git rev-parse --short HEAD), not the commit you pushed." >&2
  echo "   Is the server's clone from the same fork ($(git remote get-url origin)) and branch?" >&2
  exit 1
fi
echo "  at $(git log -1 --format='%h %s')"

# The Python that Hermes itself runs on: its venv, or whatever the launcher points at.
HPY=~/.hermes/hermes-agent/venv/bin/python3
if [ ! -x "$HPY" ]; then
  HPY="$(head -1 "$(command -v hermes || echo ~/.local/bin/hermes)" | sed 's/^#!//')"
fi
[ -x "$HPY" ] || { echo "❌ cannot find the Python that Hermes runs on" >&2; exit 1; }

# Everything below replaces a live copy, so check the new one is complete before removing
# anything. The old copies are moved to ~/.hermes/deploy-previous/<time>, not deleted. Older ones
# are cleared only after a deploy succeeds, so a failed one can be run again without losing them.
for d in scripts/{assistant,cron,dashboard,email,fitness,hae,monitor,vault} \
         plugins/{assistant-context,spend-guard,turn-context,vault-write-guard}; do
  [ -d "$d" ] || { echo "❌ $d is missing from the repo; nothing was changed" >&2; exit 1; }
done
old=~/.hermes/deploy-previous/$(date +%Y%m%d-%H%M%S)
trap 'rc=$?; [ $rc = 0 ] || [ $rc = 3 ] || echo "❌ the copy stopped half way. The previous version is in $old" >&2' EXIT
mkdir -p "$old/scripts" "$old/plugins" ~/.hermes/scripts ~/.hermes/plugins ~/.hermes/assistant
for d in scripts/{assistant,dashboard,email,fitness,monitor,vault} \
         plugins/{assistant-context,spend-guard,turn-context,vault-write-guard}; do
  if [ -e ~/.hermes/"$d" ]; then mv ~/.hermes/"$d" "$old/$d"; fi
done

# Hermes only runs scheduled scripts that are inside ~/.hermes/scripts.
cp -r scripts/assistant ~/.hermes/scripts/assistant
cp -r scripts/dashboard ~/.hermes/scripts/dashboard
cp -r scripts/email ~/.hermes/scripts/email
cp -r scripts/fitness ~/.hermes/scripts/fitness
cp -r scripts/vault ~/.hermes/scripts/vault
cp -r plugins/assistant-context ~/.hermes/plugins/assistant-context
cp -r plugins/spend-guard ~/.hermes/plugins/spend-guard
cp -r plugins/turn-context ~/.hermes/plugins/turn-context
cp -r plugins/vault-write-guard ~/.hermes/plugins/vault-write-guard

# Only these two. hermes_watchdog.sh and db_snapshot.py run from /usr/local/bin and have
# their own install scripts; a copy here would never run and would only confuse.
mkdir ~/.hermes/scripts/monitor
cp scripts/monitor/{cost_monitor.py,sync_watchdog.py} ~/.hermes/scripts/monitor/

# The wearable scripts import each other, so they sit side by side.
for f in scripts/hae/*.py; do
  case "$f" in */test_*) ;; *) cp "$f" ~/.hermes/scripts/ ;; esac
done

# Job wrappers. Three of them get a health_ prefix on the server.
cp scripts/cron/lunch_check.sh ~/.hermes/scripts/health_lunch_check.sh
cp scripts/cron/evening_summary.sh ~/.hermes/scripts/health_evening_summary.sh
cp scripts/cron/hae_sync.sh ~/.hermes/scripts/health_hae_sync.sh
for f in scripts/cron/*.sh; do
  case "$f" in
    */lunch_check.sh|*/evening_summary.sh|*/hae_sync.sh) ;;
    *) cp "$f" ~/.hermes/scripts/ ;;
  esac
done
chmod +x ~/.hermes/scripts/*.sh ~/.hermes/scripts/health_morning_brief_gate.py

mkdir -p ~/.hermes/memories/observations
cp config/observations-README.md ~/.hermes/memories/observations/README.md

# The agent's instructions for working in the vault. Checked first: Hermes ignores a file
# its safety scan flags, and would then run with no instructions at all.
vault="$(sed -n 's/^HERMES_VAULT=//p' ~/.hermes/.env | tail -1 | tr -d "\"'")"
vault="${vault:-$HOME/vault}"
if [ -d "$vault" ]; then
  "$HPY" scripts/vault/check_context_file.py vault-context/.hermes.md </dev/null
  cp vault-context/.hermes.md "$vault/.hermes.md"
else
  echo "  ⚠ no notes folder at $vault, so vault-context/.hermes.md was not installed"
fi

# Small fixes to Hermes itself, applied again each time because an upgrade undoes them. A new
# Hermes version can move the code they change, so a failure here is reported at the end
# (exit 3) and does not block the rest.
patches=0
"$HPY" scripts/patch/image_routing_patch.py </dev/null || patches=3
if [ -d ~/.hermes/skills/productivity/google-workspace ]; then
  python3 scripts/patch/gmail_body_patch.py </dev/null || patches=3
else
  echo "  ⚠ google-workspace skill not installed, so the Gmail patch was not applied"
fi

# Hermes loads a plugin or an outside skills folder only if config.yaml names it.
for p in assistant-context spend-guard turn-context vault-write-guard; do
  grep -q -- "$p" ~/.hermes/config.yaml 2>/dev/null || echo "  ⚠ plugin $p is copied but not switched on: hermes plugins enable $p"
done
grep -q "$REPO/skills" ~/.hermes/config.yaml 2>/dev/null \
  || echo "  ⚠ skills are not loaded: add $REPO/skills to skills.external_dirs in ~/.hermes/config.yaml"

ls -1d ~/.hermes/deploy-previous/*/ | sort -r | tail -n +4 | while read -r d; do rm -rf "$d"; done
exit $patches
REMOTE
case "$COPY" in 0|3) ;; *) fail "the copy failed (see above); nothing was restarted" ;; esac

# SOUL.md is the agent's system prompt. Yours is gitignored, so it goes over scp. Without one,
# the example is used, but only if the server has none.
SERVER_HAS_SOUL="$(on_server 'if [ -e ~/.hermes/SOUL.md ]; then echo yes; else echo no; fi')"
if [ -f config/SOUL.md ]; then
  scp -q -i "$VPS_SSH_KEY" config/SOUL.md "$VPS_HOST:.hermes/SOUL.md.new"
  on_server 'cd ~/.hermes
    if [ -f SOUL.md ] && ! cmp -s SOUL.md SOUL.md.new; then cp SOUL.md SOUL.md.bak; fi
    mv SOUL.md.new SOUL.md'
  echo "  SOUL.md shipped (the previous one is SOUL.md.bak)"
elif [ "$SERVER_HAS_SOUL" = no ]; then
  scp -q -i "$VPS_SSH_KEY" config/SOUL.public.md "$VPS_HOST:.hermes/SOUL.md"
  echo "  SOUL.public.md shipped as the starting SOUL.md"
else
  echo "  kept the server's SOUL.md (create config/SOUL.md to ship your own)"
fi

# ----- 5. Restart -----
if $RESTART; then
  echo "[5/5] Restart"
  ssh -i "$VPS_SSH_KEY" "$VPS_ROOT_HOST" "HERMES_SERVICE='$HERMES_SERVICE' bash -s" <<'REMOTE'
set -euo pipefail
systemctl restart "$HERMES_SERVICE"
for unit in hae-ingest.service hermes-dashboard.service; do      # optional services
  if systemctl is-enabled --quiet "$unit" 2>/dev/null; then systemctl restart "$unit"; fi
done
sleep 3
for unit in "$HERMES_SERVICE" hae-ingest.service hermes-dashboard.service; do
  systemctl is-enabled --quiet "$unit" 2>/dev/null || [ "$unit" = "$HERMES_SERVICE" ] || continue
  systemctl is-active --quiet "$unit" || { echo "❌ $unit did not start: journalctl -u $unit" >&2; exit 1; }
  echo "  ✓ $unit"
done
REMOTE
fi
[ "$COPY" = 0 ] || fail "deployed, but a patch to Hermes did not apply (see step 4)"
echo "Done."
