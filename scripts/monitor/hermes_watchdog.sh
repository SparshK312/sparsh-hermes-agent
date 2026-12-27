#!/usr/bin/env bash
#
# hermes_watchdog.sh — restarts the Hermes gateway when it is running but not listening.
#
# WHAT IT CATCHES. The gateway can lose its Telegram connection and stop trying to
# reconnect while its process stays up. Scheduled messages may still go out, but nothing
# sent to the bot is read.
#
# WHY systemd MISSES IT. Restart=always acts when a process exits. This one has not exited,
# so the unit still shows `active (running)`.
#
# HOW IT WORKS. A systemd timer runs this every 2 minutes. The gateway writes its connection
# state to gateway_state.json on every change. If a watched platform has been disconnected
# for GRACE_SECONDS, the service is restarted. `retrying`, `paused` and `disabled` only
# alert: the first is being handled, the others were someone's choice.
#
# WHY RESTARTS ARE LIMITED. A restart does not fix a revoked token or a network outage, and
# each one kills the work in progress. After MAX_RESTARTS_PER_HOUR it stops and says so.
#
# WHY "UNKNOWN" ALERTS. If the state cannot be read, this script cannot tell a healthy
# gateway from a dead one. Calling that healthy would switch the watchdog off without
# anyone noticing. It does not restart either, since nothing is known to be wrong.
#
# Install or update it with scripts/monitor/install_watchdog.sh.
# DRY_RUN=1 prints what it would do and changes nothing.

set -uo pipefail   # NOT -e: a probe that fails must not abort the whole run

# Single-instance. systemd serialises the timer, but a manual invocation can
# race it, and both would change the same state files.
if [ "${_WD_LOCKED:-}" != "1" ] && command -v flock >/dev/null 2>&1; then
    export _WD_LOCKED=1
    exec flock -w 30 /var/lock/hermes-watchdog.lock "$0" "$@"
fi

SERVICE="${SERVICE:-hermes-gateway.service}"
STATE_FILE="${STATE_FILE:-/home/hermes/.hermes/gateway_state.json}"
ENV_FILE="${ENV_FILE:-/home/hermes/.hermes/.env}"
LOG="${LOG:-/var/log/hermes-watchdog.log}"
VAR_DIR="${VAR_DIR:-/var/lib/hermes-watchdog}"

# --- Tunables -----------------------------------------------------------------
# Only these platforms can trigger a restart. Restarting the whole gateway
# because another, unpaired platform is down would kill a healthy Telegram for
# something a restart cannot fix.
WATCH_PLATFORMS="${WATCH_PLATFORMS:-telegram}"
# How long a watched platform may be continuously non-connected before we act.
GRACE_SECONDS="${GRACE_SECONDS:-600}"
# Don't judge a gateway that is still starting up.
STARTUP_GRACE="${STARTUP_GRACE:-180}"
# Hard ceiling, so this can never become a restart loop.
MAX_RESTARTS_PER_HOUR="${MAX_RESTARTS_PER_HOUR:-3}"
# Minimum gap between repeats of the same non-restart alert, so a stuck
# condition notifies hourly rather than every 2 minutes.
ALERT_REPEAT_SECONDS="${ALERT_REPEAT_SECONDS:-3600}"
# DRY_RUN=1 evaluates every check and logs the decision it WOULD take. It is
# side-effect free: no restart, no alert, no state written.
DRY_RUN="${DRY_RUN:-0}"

if [ "$DRY_RUN" = "1" ]; then
  LOG=/dev/stdout          # a dry run must not write the log an operator is tailing
else
  mkdir -p "$VAR_DIR" 2>/dev/null
fi

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S%z')" "$*" >>"$LOG"; }

now_epoch="$(date +%s)"

# --- State helpers ------------------------------------------------------------
# All reads validate; a corrupt file must degrade to 0, never abort the run
# (`set -u` + arithmetic on a non-numeric string would kill the script).
read_num() {
  local f="$VAR_DIR/$1" v=""
  [ -f "$f" ] && v="$(cat "$f" 2>/dev/null)"
  # Bound the width: a 23-digit value wraps bash's signed 64-bit arithmetic to a
  # large negative number, which disarms both the restart and every alert.
  case "$v" in
    ''|*[!0-9]*) echo 0 ;;
    ?????????????*) echo 0 ;;
    *) echo "$v" ;;
  esac
}
write_num() {
  [ "$DRY_RUN" = "1" ] && return 0
  # Atomic: a partially-written counter reads back as 0, which silently resets
  # the grace window.
  printf '%s\n' "${2:-0}" >"$VAR_DIR/.$1.tmp" 2>/dev/null && \
    mv -f "$VAR_DIR/.$1.tmp" "$VAR_DIR/$1" 2>/dev/null
}
clear_state() {
  [ "$DRY_RUN" = "1" ] && return 0
  rm -f "$VAR_DIR/$1" 2>/dev/null
}

# --- Alerting -----------------------------------------------------------------
# NOTE: if Telegram or the network is the problem, this alert cannot arrive either; the log
# says so. An alert path outside this server would cover that, and "the server is gone".
telegram_alert() {
  local msg="$1" tok chat
  [ "$DRY_RUN" = "1" ] && { log "DRY-RUN would alert: $msg"; return 0; }
  [ -r "$ENV_FILE" ] || { log "alert skipped: $ENV_FILE unreadable"; return 1; }
  # Strip surrounding whitespace and one pair of quotes, nothing else.
  tok="$(grep -m1 '^TELEGRAM_BOT_TOKEN=' "$ENV_FILE" 2>/dev/null | cut -d= -f2- \
         | sed -E 's/^[[:space:]]*//; s/[[:space:]]*$//; s/^"(.*)"$/\1/; s/^'"'"'(.*)'"'"'$/\1/')"
  chat="$(grep -m1 '^TELEGRAM_HOME_CHANNEL=' "$ENV_FILE" 2>/dev/null | cut -d= -f2- \
          | sed -E 's/^[[:space:]]*//; s/[[:space:]]*$//; s/^"(.*)"$/\1/; s/^'"'"'(.*)'"'"'$/\1/')"
  [ -n "$tok" ] && [ -n "$chat" ] || { log "alert skipped: token/channel not found"; return 1; }
  # Strip characters that would break curl's config-file quoting.
  msg="$(printf '%s' "$msg" | tr -d '"\\' | tr '\n' ' ')"
  # --config - keeps the bot token OFF the process command line (it would
  # otherwise be visible to any local user via `ps auxww`; /proc is mounted
  # without hidepid).
  if curl -sS -m 20 -o /dev/null --config - <<CURLCFG
url = "https://api.telegram.org/bot${tok}/sendMessage"
data-urlencode = "chat_id=${chat}"
data-urlencode = "text=${msg}"
CURLCFG
  then log "alerted home channel"; return 0
  else log "ALERT DELIVERY FAILED — nobody received this alert"; return 1
  fi
}

# Rate-limited alert for conditions that persist, keyed so different conditions
# don't suppress each other.
alert_throttled() {
  local key="$1" msg="$2" last
  last="$(read_num "alert_$key")"
  # If the clock moved backwards, a negative delta would mute every alert until it
  # caught up.
  [ "$last" -gt "$now_epoch" ] && last=0
  if [ $(( now_epoch - last )) -ge "$ALERT_REPEAT_SECONDS" ]; then
    write_num "alert_$key" "$now_epoch"
    # Log what is being sent, so a received alert can be traced back to its cause.
    log "ALERT[$key]: $(printf '%s' "$msg" | cut -c1-180)"
    telegram_alert "$msg"
  fi
}

# --- Mode: --alert-unit <name> (run by hermes-alert@.service) ------------------
if [ "${1:-}" = "--alert-unit" ]; then
  # Report on the unit systemd names, not always the watchdog.
  failed_unit="${2:-unknown.service}"
  res="$(systemctl show "$failed_unit" -p Result --value 2>/dev/null)"
  code="$(systemctl show "$failed_unit" -p ExecMainStatus --value 2>/dev/null)"
  gw="$(systemctl is-active "$SERVICE" 2>/dev/null)"
  tail_lines="$(journalctl -u "$failed_unit" -n 6 --no-pager 2>/dev/null | tail -4 | tr '\n' ' ')"
  body="Hermes: ${failed_unit} FAILED (result=${res:-unknown}, exit=${code:-?}). Gateway is ${gw:-unknown}. Recent: ${tail_lines:-<no journal>}"
  log "UNIT FAILURE: $body"
  telegram_alert "$body"
  exit 0
fi

# --- Guard 1: is the service even supposed to be running? ---------------------
state="$(systemctl is-active "$SERVICE" 2>/dev/null)"
if [ "$state" != "active" ]; then
  log "skip: $SERVICE is '$state' (systemd Restart=always owns this case)"
  clear_state first_bad; clear_state first_unknown
  exit 0
fi

# --- Guard 2: startup grace ---------------------------------------------------
started_us="$(systemctl show "$SERVICE" -p ExecMainStartTimestampMonotonic --value 2>/dev/null)"
now_us="$(cut -d' ' -f1 /proc/uptime | awk '{printf "%d", $1*1000000}')"
if [ -n "$started_us" ] && [ "$started_us" -gt 0 ] 2>/dev/null; then
  age=$(( (now_us - started_us) / 1000000 ))
  if [ "$age" -lt "$STARTUP_GRACE" ]; then
    log "skip: service started ${age}s ago (< ${STARTUP_GRACE}s startup grace)"
    exit 0
  fi
fi

main_pid="$(systemctl show "$SERVICE" -p MainPID --value 2>/dev/null)"

# --- The check: the gateway's own published platform state ----------------------
# The gateway writes this file atomically on every platform transition, BEFORE it
# waits on the disconnect. So the file is right even when that wait never returns.
verdict="$(
python3 - "$STATE_FILE" "$main_pid" "$WATCH_PLATFORMS" 2>>"$LOG" <<'PYEOF'
import json, sys, datetime

path, main_pid, watch = sys.argv[1], sys.argv[2], sys.argv[3]
watched = {w.strip().lower() for w in watch.split(",") if w.strip()}

def unknown(msg):
    print("VERDICT UNKNOWN " + msg); sys.exit(0)

def _crash(exc_type, exc, tb):
    # Any uncaught error must still produce a verdict the shell can classify.
    print(f"VERDICT UNKNOWN probe crashed: {exc_type.__name__}: {exc}")
    sys.exit(0)

sys.excepthook = _crash

try:
    with open(path) as fh:
        data = json.load(fh)
except FileNotFoundError:
    unknown(f"state file missing: {path}")
except Exception as exc:
    unknown(f"state file unreadable: {exc}")

# A state file written by a previous process says nothing about this one.
try:
    if main_pid and int(main_pid) and int(data.get("pid", 0)) != int(main_pid):
        unknown(f"state file pid={data.get('pid')} != MainPID={main_pid}")
except Exception:
    pass

platforms = data.get("platforms") or {}
if not platforms:
    unknown("no platforms recorded in state file")

present = {k.lower() for k in platforms}
missing = watched - present
if missing:
    unknown("watched platform(s) absent from state file: " + ",".join(sorted(missing)))

now = datetime.datetime.now(datetime.timezone.utc)
bad, retrying, operator = [], [], []
for name, info in platforms.items():
    if name.lower() not in watched:
        continue
    info = info or {}
    # A missing "state" key is not evidence of health.
    st = info.get("state", "absent")
    # "disabled" is an operator decision (revoked relay credential); "paused"
    # is an explicit `/platform pause`, which freezes updated_at BY DESIGN
    # (next_retry=inf) and would otherwise look permanently stale.
    if st == "connected":
        continue
    # Operator states: not faults. Tracked separately below so they cannot be
    # silent forever.
    if st in ("disabled", "paused"):
        operator.append(f"{name}={st}")
        continue
    # "retrying" = upstream's reconnect watcher owns this. Alert, never restart.
    if st == "retrying":
        retrying.append(f"{name}={st}")
        continue
    raw = info.get("updated_at")
    when = "no timestamp"
    if raw:
        try:
            secs = int((now - datetime.datetime.fromisoformat(raw)).total_seconds())
            when = f"state written {secs}s ago"
        except Exception:
            when = "timestamp unparseable"
    bad.append(f"{name}={st} ({when})")

if bad:
    print("VERDICT BAD " + "; ".join(bad))
elif retrying:
    print("VERDICT RETRYING " + "; ".join(retrying))
elif operator:
    print("VERDICT OPERATOR " + "; ".join(operator))
else:
    print("VERDICT OK")
PYEOF
)" || verdict=""

# FAIL CLOSED. Anything that leaves no parseable verdict (python3 missing, out of memory,
# a changed state-file shape) counts as UNKNOWN, never as healthy.
verdict_kind="$(printf '%s' "${verdict:-}" | awk '{print $2}')"
case "${verdict_kind:-}" in
  OK|BAD|UNKNOWN|RETRYING|OPERATOR) ;;
  *)
    verdict="VERDICT UNKNOWN probe produced no parseable verdict: $(printf '%s' "${verdict:-<empty>}" | tr '\n' ' ' | cut -c1-160)"
    verdict_kind="UNKNOWN"
    ;;
esac
verdict_detail="$(printf '%s' "$verdict" | cut -d' ' -f3-)"

# --- Decide -------------------------------------------------------------------
reason=""

if [ "$verdict_kind" = "UNKNOWN" ]; then
  # The check is effectively OFF. Track how long, and tell someone.
  first_unknown="$(read_num first_unknown)"
  [ "$first_unknown" -eq 0 ] && { first_unknown="$now_epoch"; write_num first_unknown "$now_epoch"; }
  unknown_for=$(( now_epoch - first_unknown ))
  alert_throttled "unknown" "Hermes watchdog cannot evaluate the gateway (${unknown_for}s and counting): ${verdict_detail}. Nothing is watching the gateway until this is fixed."
  log "UNKNOWN for ${unknown_for}s: $verdict_detail"
  clear_state first_bad
  # Deliberately no restart: we do not know anything is wrong.
  exit 0
fi
clear_state first_unknown

if [ "$verdict_kind" = "RETRYING" ]; then
  # Upstream is actively reconnecting. Never restart — but never go silent
  # either: if it is STILL retrying an hour later, that is worth knowing.
  first_bad="$(read_num first_bad)"
  [ "$first_bad" -eq 0 ] && { first_bad="$now_epoch"; write_num first_bad "$now_epoch"; }
  for_secs=$(( now_epoch - first_bad )); [ "$for_secs" -lt 0 ] && for_secs=0
  log "retrying: $verdict_detail (${for_secs}s) — upstream reconnect watcher owns this, not restarting"
  if [ "$for_secs" -ge "$ALERT_REPEAT_SECONDS" ]; then
    alert_throttled "retrying" "Hermes has been reconnecting for ${for_secs}s: ${verdict_detail}. Not restarting (upstream's reconnect watcher owns retryable failures). Worth a look if this persists."
  fi
  exit 0
fi

if [ "$verdict_kind" = "OPERATOR" ]; then
  # Someone ran /platform pause or disable, so a restart would fight a deliberate
  # choice. Remind them after an hour in case it was forgotten.
  first_bad="$(read_num first_bad)"
  [ "$first_bad" -eq 0 ] && { first_bad="$now_epoch"; write_num first_bad "$now_epoch"; }
  for_secs=$(( now_epoch - first_bad )); [ "$for_secs" -lt 0 ] && for_secs=0
  log "operator-disabled: $verdict_detail (${for_secs}s) — not restarting"
  if [ "$for_secs" -ge "$ALERT_REPEAT_SECONDS" ]; then
    alert_throttled "operator" "Hermes platform is ${verdict_detail} and has been for ${for_secs}s — you are not reachable there. Resume with /platform resume, or this stays silent indefinitely."
  fi
  exit 0
fi

if [ "$verdict_kind" = "BAD" ]; then
  # Measure OUR OWN observed duration, not the age of the last state write: every
  # reconnect attempt refreshes updated_at, so that age may never pass the grace.
  first_bad="$(read_num first_bad)"
  [ "$first_bad" -eq 0 ] && { first_bad="$now_epoch"; write_num first_bad "$now_epoch"; }
  bad_for=$(( now_epoch - first_bad ))
  # An NTP step correction, VM snapshot restore or host migration can move the
  # clock backwards, making this negative — which never reaches GRACE_SECONDS,
  # so the restart is disarmed indefinitely. Re-anchor instead.
  if [ "$bad_for" -lt 0 ]; then
    log "clock moved backwards (bad_for=${bad_for}s); re-anchoring the bad-since marker"
    first_bad="$now_epoch"; write_num first_bad "$now_epoch"; bad_for=0
  fi
  if [ "$bad_for" -ge "$GRACE_SECONDS" ]; then
    reason="$verdict_detail — non-connected for ${bad_for}s"
  else
    log "watching: $verdict_detail — non-connected for ${bad_for}s (< ${GRACE_SECONDS}s grace)"
    exit 0
  fi
else
  # Healthy.
  if [ "$(read_num first_bad)" -ne 0 ]; then
    log "ok: all watched platforms connected again; clearing bad-since marker"
  fi
  clear_state first_bad
  # One green line per hour, so the log can distinguish "healthy" from "not
  # running at all".
  hb="$(read_num heartbeat)"
  [ "$hb" -gt "$now_epoch" ] && hb=0
  if [ $(( now_epoch - hb )) -ge 3600 ]; then
    write_num heartbeat "$now_epoch"
    log "ok: $WATCH_PLATFORMS connected"
  fi
  exit 0
fi

# --- Rate limit ---------------------------------------------------------------
cutoff=$(( now_epoch - 3600 ))
recent=""
[ -f "$VAR_DIR/restarts" ] && recent="$(awk -v c="$cutoff" '$1 ~ /^[0-9]+$/ && $1 > c' "$VAR_DIR/restarts" 2>/dev/null)"
recent_count="$(printf '%s' "$recent" | grep -c . )"

if [ "$recent_count" -ge "$MAX_RESTARTS_PER_HOUR" ]; then
  # Giving up must be louder than anything else here: from outside it looks the
  # same as the outage this script exists to prevent.
  log "SUPPRESSED restart ($reason) — $recent_count restarts already in the last hour (cap $MAX_RESTARTS_PER_HOUR). RESTARTS ARE NOT FIXING THIS."
  alert_throttled "suppressed" "Hermes is DOWN and restarting is not fixing it. ${reason}. Watchdog has given up after ${recent_count} restarts this hour and needs you to look. Check: journalctl -u hermes-gateway -n 100"
  exit 0
fi

# --- Act ----------------------------------------------------------------------
if [ "$DRY_RUN" = "1" ]; then
  log "DRY-RUN would restart $SERVICE — $reason (restarts in last hour: $recent_count/$MAX_RESTARTS_PER_HOUR)"
  exit 0
fi

log "RESTARTING $SERVICE — $reason"
# Written BEFORE the restart so a killed script still counts its attempt.
{ printf '%s\n' "$recent"; echo "$now_epoch"; } | grep -E '^[0-9]+$' >"$VAR_DIR/restarts" 2>/dev/null
clear_state first_bad

# Keep the evidence: the restarted gateway overwrites this file.
cp -f "$STATE_FILE" "$VAR_DIR/last_unhealthy_state.json" 2>/dev/null

if systemctl restart "$SERVICE" 2>>"$LOG"; then
  sleep 25
  after="$(systemctl is-active "$SERVICE" 2>/dev/null)"
  log "restart issued; service is now '$after'"
else
  after="restart-failed"
  log "ERROR: systemctl restart failed"
fi

telegram_alert "Watchdog restarted Hermes. Reason: ${reason}. Service is now '${after}'. Restarts this hour: $((recent_count + 1))/${MAX_RESTARTS_PER_HOUR}."
exit 0
