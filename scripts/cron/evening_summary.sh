#!/usr/bin/env bash
# Hermes cron job: health-evening-summary-nudge — CONTEXT-AWARE end-of-day check-in.
#
# Fires in the evening (schedule in jobs.json, evaluated in the Hermes-configured
# timezone — see config/cron_additions.json).
#
# Emits the day's logged state + the remaining gaps (dinner / water / vitamins / macros);
# the agent composes an adaptive check-in per the job `prompt` in cron_additions.json,
# mentioning ONLY what is actually missing. If nothing is missing the agent keeps it to one
# line. A day with NOTHING logged is silent: the wake gate skips the agent.
set -uo pipefail

/usr/bin/python3 - <<'PY'
import datetime, os, re
from pathlib import Path
from zoneinfo import ZoneInfo


def vault() -> Path:
    env = os.environ.get("HERMES_VAULT")
    if env:
        return Path(env)
    vps = Path("/home/hermes/vault")
    return vps if vps.exists() else Path.home() / "Documents" / "Vault"


V = vault()
# Example daily targets: set your own.
KCAL_TARGET, PROTEIN_TARGET_G, WATER_TARGET_L = 2500, 150, 2.5
today = datetime.datetime.now(ZoneInfo(os.environ.get("HERMES_TIMEZONE") or "America/New_York")).strftime("%Y-%m-%d")


def daily_fm(date: str) -> dict:
    try:
        txt = (V / "04 - Daily Notes" / f"{date}.md").read_text(encoding="utf-8")
    except Exception:
        return {}
    parts = txt.split("---")
    if len(parts) < 3:
        return {}
    fm = {}
    for ln in parts[1].splitlines():
        if ":" in ln and not ln.startswith((" ", "\t", "#")):
            k, v = ln.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm


def meals(date: str) -> set:
    try:
        txt = (V / "07 - Health" / "Food Log" / f"{date}.md").read_text(encoding="utf-8")
    except Exception:
        return set()
    return {m.lower() for m in re.findall(r"^##\s+.*·\s*(\w+)", txt, re.M)}


fm = daily_fm(today)
ml = meals(today)


def fnum(k):
    try:
        return float(fm.get(k))
    except (TypeError, ValueError):
        return None


water = fnum("water_l")
kcal = fnum("kcal")
protein = fnum("protein_g")
dinner = "dinner" in ml
vitamins = fm.get("vitamins_taken", "").lower() == "true"
# A BLANK field is "not logged", never 0. With nothing logged at all there is nothing to say:
# the wake gate as the LAST line skips the agent.
if not ml and all(v is None for v in (water, kcal, protein)):
    print(f"[evening-nudge state · {today}] nothing logged — silent")
    print('{"wakeAgent": false}')
    raise SystemExit(0)


def _num(v, unit=""):
    return f"{int(v) if float(v).is_integer() else v}{unit}" if v is not None else "not logged"


missing = []
if not dinner:
    missing.append("dinner")
if water is None or water < WATER_TARGET_L:
    missing.append("water")

L = [
    f"[evening-nudge state · {today}]",
    f"dinner_logged: {'yes' if dinner else 'no'}",
    f"water_l: {_num(water)} (target {WATER_TARGET_L:g})",
    f"vitamins: {'taken (logged)' if vitamins else 'unknown — ask as a question; only a yes is ever recorded'}",
    f"kcal_so_far: {_num(kcal)} (target {KCAL_TARGET})",
    f"protein_so_far_g: {_num(protein)} (target {PROTEIN_TARGET_G})",
    f"missing: {', '.join(missing) or 'nothing'}",
]
print("\n".join(L))
PY
