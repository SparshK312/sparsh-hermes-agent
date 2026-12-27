#!/usr/bin/env bash
# Hermes cron job: health-lunch-check — CONTEXT-AWARE midday nudge.
#
# Fires around midday (schedule in jobs.json, evaluated in the Hermes-configured
# timezone — see config/cron_additions.json).
#
# If lunch is already logged it hard-suppresses (prints the {"wakeAgent": false} gate →
# no LLM, no message). Otherwise it emits a STATE block and the agent composes the reminder
# per the job `prompt` in cron_additions.json (so it can reference the day so far).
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
KCAL_TARGET, PROTEIN_TARGET_G = 2500, 150        # example daily targets: set your own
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


ml = meals(today)
if "lunch" in ml:
    print('{"wakeAgent": false}')   # lunch already logged → no message
    raise SystemExit

fm = daily_fm(today)


def _num_or_none(v):
    """A BLANK frontmatter field means UNLOGGED, not zero: a made-up 0 would become a
    confident, wrong sentence in the reminder."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


kcal, prot = _num_or_none(fm.get("kcal")), _num_or_none(fm.get("protein_g"))

# Nothing logged at all -> intake is UNKNOWN. Stay silent rather than assert a
# shortfall we cannot know; coach.py --mode logging-gap covers a long gap.
if not ml and kcal is None:
    print('{"wakeAgent": false}')
    raise SystemExit

L = [
    f"[lunch-nudge state · {today}]",
    "lunch_logged: no",
    f"meals_logged: {', '.join(sorted(ml)) or 'none'}",
    f"kcal_so_far: {'unknown (nothing logged yet)' if kcal is None else int(kcal)}",
    f"protein_so_far_g: {'unknown (nothing logged yet)' if prot is None else int(prot)}",
    f"kcal_target: {KCAL_TARGET}",
    f"protein_target_g: {PROTEIN_TARGET_G}",
    "NOTE: where a value reads 'unknown', do NOT state or imply a number for it.",
]
print("\n".join(L))
PY
