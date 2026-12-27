#!/usr/bin/env python3
"""
coach_engine.py — the shared engine behind coach.py.

The deterministic and IO layer every coaching message reuses: collect the numbers, ask the
model to word them, validate the answer, send, record. Keeping it in one module means the
weekly review, the midday intake check, the workout check and the pre-workout preview all
share one evidence packet and one set of guardrails.

Pure stdlib (urllib), so it runs on the system python. Numbers are computed HERE; the model
gets a compact evidence packet and is never asked to calculate or recall one.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
import urllib.request
import urllib.parse
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from muscle_volume import parse_workouts, LANDMARKS, ORDER, VAULT, _norm  # noqa: E402

HOME = Path.home()
ENV_FILE = HOME / ".hermes" / ".env"
DAILY_DIR = VAULT / "04 - Daily Notes"
HEALTH = VAULT / "07 - Health"
WORKOUTS = HEALTH / "Workouts"
CSVP = HEALTH / "Metrics" / "metrics.csv"
TZ = ZoneInfo(os.environ.get("HERMES_TIMEZONE") or "America/New_York")

# Coaching needs judgment about what matters most this week, so it uses the larger model.
COACH_MODEL = "claude-sonnet-4-6"

# Example targets: edit them for yourself, together with the same three in nutrition_card.py.
DEFAULT_SESSIONS_PER_WEEK = 3


def planned_sessions_per_week() -> int:
    """`sessions_per_week:` from the Training Plan's frontmatter, so changing the plan changes
    what counts as an open week. A missing or unreadable value gives the default."""
    try:
        txt = (HEALTH / "Training Plan.md").read_text(encoding="utf-8")
        m = re.search(r"(?m)^sessions_per_week:\s*(\d+)\s*$", txt.split("---")[1])
        n = int(m.group(1)) if m else 0
        return n if 1 <= n <= 7 else DEFAULT_SESSIONS_PER_WEEK
    except Exception:  # noqa: BLE001
        return DEFAULT_SESSIONS_PER_WEEK


TARGETS = {"kcal": 2500, "protein_g": 150, "water_l": 2.5, "sleep_h": 7.0,
           "training_days_per_week": planned_sessions_per_week()}
LOW_INTAKE_KCAL = 1500        # a logged day under this counts as a low-intake day


# ---------------------------------------------------------------- env / io
def env(key: str) -> str | None:
    v = os.environ.get(key)
    if v:
        return v
    try:
        for ln in ENV_FILE.read_text().splitlines():
            if ln.startswith(f"{key}="):
                return ln.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:  # noqa: BLE001
        pass
    return None


# The same variable the Hermes gateway uses for its home chat.
CHAT_ID = env("TELEGRAM_HOME_CHANNEL") or ""


def now() -> datetime.datetime:
    return datetime.datetime.now(TZ)


def read(path: Path, limit: int | None = 4000) -> str:
    try:
        txt = path.read_text(encoding="utf-8")
        return txt if limit is None else txt[:limit]
    except Exception:  # noqa: BLE001
        return ""


def daily_fm(date: str) -> dict:
    """Top-level frontmatter of a daily note as {key: str}."""
    try:
        txt = (DAILY_DIR / f"{date}.md").read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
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


def meals_logged(date: str) -> set:
    """Meal types present in a day's food log (breakfast/lunch/dinner/snack)."""
    try:
        txt = (HEALTH / "Food Log" / f"{date}.md").read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        return set()
    return {m.lower() for m in re.findall(r"^##\s+.*·\s*(\w+)", txt, re.M)}


def _f(d: dict, k: str):
    try:
        return float(d.get(k))
    except (TypeError, ValueError):
        return None


def has_value(d: dict, k: str) -> bool:
    """True only if the frontmatter key exists AND carries a parseable number.

    A blank field means "not logged". Reading it as 0 would let a check report a shortfall
    nobody measured."""
    return _f(d, k) is not None


def logging_dark_days(max_days: int = 400) -> int:
    """Consecutive days ending TODAY with no food logged at all (0 = logged today).

    Lets the checks tell "ate little" from "stopped logging". The cap is far above any real
    gap: if it were reached, the count would stop climbing and the periodic reminder that
    depends on it would never come round again."""
    today = now().date()
    for i in range(max_days):
        d = (today - datetime.timedelta(days=i)).isoformat()
        if meals_logged(d) or has_value(daily_fm(d), "kcal"):
            return i
    return max_days


def intake_is_tracked(date: str | None = None) -> bool:
    """Is ANY food logged for the day? If not, today's kcal/protein are unknown, not zero,
    and no check may assert a numeric shortfall."""
    date = date or now().date().isoformat()
    return bool(meals_logged(date)) or has_value(daily_fm(date), "kcal")


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def _dates(days: int, end: datetime.date | None = None) -> list[str]:
    end = end or now().date()
    return [(end - datetime.timedelta(days=i)).isoformat() for i in range(days)]


# ---------------------------------------------------------------- last lift (unbounded)
def last_lift_days_ago() -> int | None:
    """Days since the most recent workout file, with NO window bound.

    None means no workout was ever logged, which is a different state from "not for a while"
    and must not be conflated with it (see build_evidence and coach.run_workout_check)."""
    import glob
    latest = None
    for fpath in glob.glob(str(WORKOUTS / "*.md")):
        try:
            d = datetime.date.fromisoformat(Path(fpath).stem)
        except ValueError:
            continue                      # not a YYYY-MM-DD workout file
        if latest is None or d > latest:
            latest = d
    return None if latest is None else (now().date() - latest).days


# ---------------------------------------------------------------- per-lift progression
def lift_progression(days: int) -> list[dict]:
    """Per-exercise top-set trend over the window: last vs previous session."""
    import glob
    hist: dict[str, list[tuple[str, float]]] = {}
    today = now().date()
    start = today - datetime.timedelta(days=days - 1)
    for fpath in sorted(glob.glob(str(WORKOUTS / "*.md"))):
        date_s = Path(fpath).stem
        try:
            d = datetime.date.fromisoformat(date_s)
        except ValueError:
            continue
        if not (start <= d <= today):
            continue
        txt = read(Path(fpath), limit=20000)
        fm = txt.split("---")[1] if txt.count("---") >= 2 else txt
        cur, weights = None, []

        def flush():
            if cur and weights:
                hist.setdefault(_norm(cur), []).append((date_s, max(weights)))
        for ln in fm.split("\n"):
            m = re.match(r"^  - name:\s*(.+)$", ln)
            if m:
                flush()
                cur, weights = m.group(1).strip(), []
            else:
                wm = re.search(r"weight_lb:\s*([\d.]+)", ln)
                if cur and wm:
                    try:
                        weights.append(float(wm.group(1)))
                    except ValueError:
                        pass
        flush()
    out = []
    for lift, sessions in hist.items():
        sessions.sort()
        last = sessions[-1][1]
        prev = sessions[-2][1] if len(sessions) >= 2 else None
        status = "new" if prev is None else ("up" if last > prev else "down" if last < prev else "flat")
        out.append({"lift": lift, "last_top_lb": last, "prev_top_lb": prev, "status": status})
    return out


# ---------------------------------------------------------------- metrics.csv (recovery)
def _metrics_rows() -> list[dict]:
    import csv
    if not CSVP.exists():
        return []
    with CSVP.open(newline="") as fh:
        return list(csv.DictReader(fh))


BASELINE_MIN_DAYS = 7


def recovery_baseline() -> dict:
    """Today's HRV / resting HR against a 28-day baseline FROM THE SAME SOURCE.

    A Fitbit Air reports HRV as nightly RMSSD (`hrv_rmssd_ms`), Apple as
    daytime SDNN (`hrv_ms`) — different measures — and the two devices estimate resting HR
    differently. A baseline mixing them would read a change of device as a change in
    recovery until the window had turned over. So each comparison uses one source only, and says
    "baseline building" until it has BASELINE_MIN_DAYS same-source days."""
    rows = _metrics_rows()
    if not rows:
        return {}
    today = now().date().isoformat()
    past = [r for r in rows if r.get("date", "") < today][-28:]
    last = rows[-1]
    out = {}

    def vs(col, cur, same=lambda r: True):
        base_vals = [v for r in past if same(r) and (v := _f(r, col)) is not None]
        if len(base_vals) < BASELINE_MIN_DAYS:
            return None, f"baseline building ({len(base_vals)}/{BASELINE_MIN_DAYS} days)"
        return sum(base_vals) / len(base_vals), None

    rmssd = _f(last, "hrv_rmssd_ms")
    if rmssd is not None:
        base, why = vs("hrv_rmssd_ms", rmssd)
        out["hrv_rmssd_ms"] = rmssd
        out["hrv_measure"] = "RMSSD (Fitbit Air, nightly)"
        out["hrv_vs_baseline_pct"] = round((rmssd - base) / base * 100) if base else None
        if why:
            out["hrv_baseline_note"] = why
    else:
        sdnn = _f(last, "hrv_ms")
        if sdnn is not None:
            base, why = vs("hrv_ms", sdnn)
            out["hrv_ms"] = sdnn
            out["hrv_measure"] = "SDNN (Apple Watch)"
            out["hrv_vs_baseline_pct"] = round((sdnn - base) / base * 100) if base else None
            if why:
                out["hrv_baseline_note"] = why

    rhr = _f(last, "resting_hr")
    if rhr is not None:
        src = last.get("rhr_source") or "apple"
        base, why = vs("resting_hr", rhr, lambda r: (r.get("rhr_source") or "apple") == src)
        out["resting_hr"] = rhr
        out["rhr_source"] = src
        out["rhr_vs_baseline_bpm"] = round(rhr - base) if base else None
        if why:
            out["rhr_baseline_note"] = why
    return out


# ---------------------------------------------------------------- nutrition pace (midday intake check)
def todays_intake() -> dict:
    """How much has been eaten SO FAR today (partial day, for the midday check)."""
    fm = daily_fm(now().date().isoformat())
    return {
        "kcal": _f(fm, "kcal") or 0,
        "protein_g": _f(fm, "protein_g") or 0,
        "meals": sorted(meals_logged(now().date().isoformat())),
    }


def intake_pace(n: datetime.datetime | None = None) -> dict:
    """Expected vs actual intake by this point of the eating day (07:00–23:00 window)."""
    n = n or now()
    intake = todays_intake()
    win_start, win_end = 7.0, 23.0
    h = n.hour + n.minute / 60
    frac = max(0.0, min(1.0, (h - win_start) / (win_end - win_start)))
    exp_kcal = round(TARGETS["kcal"] * frac)
    exp_prot = round(TARGETS["protein_g"] * frac)
    return {
        "time": n.strftime("%H:%M"),
        "kcal_so_far": int(intake["kcal"]), "kcal_expected_by_now": exp_kcal, "kcal_target": TARGETS["kcal"],
        "protein_so_far_g": int(intake["protein_g"]), "protein_expected_by_now_g": exp_prot, "protein_target_g": TARGETS["protein_g"],
        "meals_logged": intake["meals"],
        "behind_kcal": int(intake["kcal"]) < exp_kcal - 300,
        "behind_protein": int(intake["protein_g"]) < exp_prot - 25,
    }


# ---------------------------------------------------------------- full evidence packet (weekly/analysis)
def _workout_dates(dates: list[str]) -> list[str]:
    """Workout files whose date falls in `dates` (this module's clock, not muscle_volume's)."""
    return [d for d in dates if (WORKOUTS / f"{d}.md").exists()]


def build_evidence(days: int = 7, end: datetime.date | None = None) -> dict:
    """`end` (default today) aligns the window, e.g. to a calendar month for the monthly
    check-in. Food / weight / lift counts all use this window."""
    dates = _dates(days, end)
    today = now().date().isoformat()
    kcals, proteins, waters, sleeps, weights = [], [], [], [], []
    low_intake, logged_food_days, no_food_days = 0, 0, 0
    for d in dates:
        fm = daily_fm(d)
        is_today = d == today
        k = _f(fm, "kcal")
        if k is not None and not is_today:
            kcals.append(k); logged_food_days += 1
            if k < LOW_INTAKE_KCAL:
                low_intake += 1
        elif k is None and not is_today:
            no_food_days += 1
        if not is_today:
            p = _f(fm, "protein_g");  proteins.append(p) if p is not None else None
            w = _f(fm, "water_l");    waters.append(w) if w is not None else None
        s = _f(fm, "sleep_hours");    sleeps.append(s) if s is not None else None
        bw = _f(fm, "weight")
        if bw is not None:
            weights.append((d, bw))

    vol, _n_mv, unmapped, window, used_dates = parse_workouts(days)
    # Count sessions on THIS module's clock and window: muscle_volume always ends today, which
    # is wrong for a monthly check-in.
    n_workouts = len(_workout_dates(dates))
    if end is not None and end != now().date():
        vol = {}                                   # per-muscle volume is today-anchored only
    under = [m for m in ORDER if 0 < vol.get(m, 0) < LANDMARKS[m][0]]
    gaps = [m for m in ORDER if vol.get(m, 0) == 0]

    weights.sort()
    wt_trend = round(weights[-1][1] - weights[0][1], 1) if len(weights) >= 2 else None
    # Deliberately not bounded by the evidence window: bounded, it would become None exactly
    # when the gap grew longer than the window, which is when the number matters most.
    days_since_lift = last_lift_days_ago()

    # band window: ends at `end`, or yesterday (the last complete day of steps) by default
    wear = wearable_evidence(days, end=end or (now().date() - datetime.timedelta(days=1)))
    band_sleep = ((wear or {}).get("this_period") or {}).get("sleep_avg_h")
    sleep_avg = band_sleep if band_sleep is not None else _avg(sleeps)

    flags = []
    if low_intake or (kcals and _avg(kcals) and _avg(kcals) < TARGETS["kcal"] - 250):
        flags.append("low_intake")
    # No lift logs at all is its own state. Calling it a consistency problem would turn a
    # logging gap into a claim about training.
    if n_workouts == 0:
        flags.append("lifts_not_logged")
    elif n_workouts < TARGETS["training_days_per_week"] or (days_since_lift or 0) >= 3:
        flags.append("consistency_risk")
    if sleep_avg and sleep_avg < TARGETS["sleep_h"] - 0.5:
        flags.append("sleep_debt")

    if n_workouts:
        training = {
            "sessions_done": n_workouts, "planned_per_week": TARGETS["training_days_per_week"],
            "days_since_last_lift": days_since_lift,
            "sets_by_muscle": {m: round(vol[m], 1) for m in ORDER if vol.get(m, 0) > 0},
            "below_MEV": under, "untrained": gaps,
            "lift_progression": lift_progression(days),
        }
    else:
        # No workout files in the window = NOT LOGGED. "Untrained" lists computed from zero
        # logs would read as facts, so the coach is told it is unknown instead.
        training = {
            "sessions_done": 0, "planned_per_week": TARGETS["training_days_per_week"],
            "days_since_last_logged_lift": days_since_lift,
            "status": "UNKNOWN: no lifts logged in this window; the user may or may not have trained",
        }
    return {
        "window_days": days,
        "targets": TARGETS,
        "training": training,
        "nutrition": {
            "avg_kcal": _avg(kcals), "avg_protein_g": _avg(proteins),
            "avg_water_l": _avg(waters),
            "days_logged": logged_food_days, "days_no_food_logged": no_food_days,
            "low_intake_days": low_intake, "low_intake_threshold_kcal": LOW_INTAKE_KCAL,
        },
        "recovery": {"avg_sleep_h": _avg(sleeps) if band_sleep is None else round(band_sleep, 2),
                     **recovery_baseline()},
        "band": wear,
        "logging": {"food_days": logged_food_days, "weigh_ins": len(weights),
                    "lift_sessions": n_workouts, "window_days": days,
                    "note": "blank = not logged, never zero; coach on the band data when these are 0"},
        "bodyweight": {
            "trend_lb_over_window": wt_trend,
            "latest_lb": weights[-1][1] if weights else None,
            "target_change_per_week_lb": "see Coach Memory",
        },
        "flags": flags,
    }


def session_evidence(date: str) -> dict | None:
    """Per-session readout for the JUST-FINISHED workout on `date`: split, exercises
    (name/sets/top weight), total sets, muscles worked (that day), and per-lift vs-last.
    Returns None if there's no workout file for that date."""
    wf = WORKOUTS / f"{date}.md"
    if not wf.exists():
        return None
    txt = read(wf, 20000)
    fm = txt.split("---")[1] if txt.count("---") >= 2 else txt

    def _g(key: str, default: str = "") -> str:
        m = re.search(rf"^{key}:\s*(.+)$", fm, re.M)
        return m.group(1).strip() if m else default

    exercises, cur, weights = [], None, []
    for ln in fm.split("\n"):
        m = re.match(r"^  - name:\s*(.+)$", ln)
        if m:
            if cur:
                exercises.append({"name": cur, "sets": len(weights), "top_lb": max(weights) if weights else None})
            cur, weights = m.group(1).strip(), []
        else:
            wm = re.search(r"weight_lb:\s*([\d.]+)", ln)
            if cur and wm:
                try:
                    weights.append(float(wm.group(1)))
                except ValueError:
                    pass
    if cur:
        exercises.append({"name": cur, "sets": len(weights), "top_lb": max(weights) if weights else None})

    vol, n, unmapped, window, used = parse_workouts(1)   # today's muscle volume
    muscles = {m: round(vol[m], 1) for m in ORDER if vol.get(m, 0) > 0}
    prog = {p["lift"]: p for p in lift_progression(90)}  # wide window → each lift's previous session
    return {
        "date": date, "split": _g("split", "Workout"), "total_sets": _g("total_sets", "0"),
        "duration_min": _g("duration_min", ""), "exercises": exercises,
        "muscles_worked": muscles, "lift_vs_last": prog, "unmapped": sorted(unmapped),
    }


def wearable_evidence(days: int = 7, end: datetime.date | None = None) -> dict | None:
    """The band's half of the packet (health_cards.wearable_evidence): sleep, rhythm,
    steps, zone minutes, auto-detected sessions, the week's recovery vs the normal range, each
    against the period before. None (never a crash) if the module or data is missing."""
    try:
        import health_cards as HC
        end = end or (now().date() - datetime.timedelta(days=1))   # last complete day
        return HC.wearable_evidence(end=end, days=days)
    except Exception as e:  # noqa: BLE001
        print(f"[coach] wearable evidence unavailable: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def context_docs() -> dict:
    """The whole of each doc, untruncated: the record of past priorities sits near the end of
    Coach Memory, and the coach needs it to avoid repeating itself."""
    return {
        "profile": read(HEALTH / "Profile.md", limit=None),
        "training_plan": read(HEALTH / "Training Plan.md", limit=None),
        "coach_memory": read(HEALTH / "Coach Memory.md", limit=None),
    }


def recent_priorities(n: int = 6) -> list[str]:
    """The last n focus/priority lines the coach wrote to Coach Memory, newest first."""
    txt = read(HEALTH / "Coach Memory.md", limit=None)
    m = re.search(r"^## Coach-logged \(auto\)\s*$(.*?)(?=^## |\Z)", txt, re.M | re.S)
    if not m:
        return []
    return [ln[2:].strip() for ln in m.group(1).splitlines() if ln.startswith("- (")][:n]


# ---------------------------------------------------------------- model calls + validation
def _assistant(name: str):
    """A module from scripts/assistant/, or None when it cannot be imported (a deploy that did
    not copy that folder)."""
    try:
        d = str(Path(__file__).resolve().parent.parent / "assistant")
        if d not in sys.path:
            sys.path.insert(0, d)
        return __import__(name)
    except Exception as e:  # noqa: BLE001
        print(f"[coach] {name} unavailable: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def _extract_json(text: str) -> dict | None:
    """Parse JSON, tolerating a code fence or leading prose.

    The Messages API has no "JSON only" switch, so a reply may arrive in ```json fences or
    after a sentence of prose.
    """
    def _as_dict(value):
        # valid JSON can still be a list or a number, and callers expect .get()
        return value if isinstance(value, dict) else None

    try:
        return _as_dict(json.loads(text))
    except Exception:  # noqa: BLE001
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end != -1:
            try:
                return _as_dict(json.loads(text[start:end + 1]))
            except Exception:  # noqa: BLE001
                return None
    return None


def _replies(system: str, user: str, max_tokens: int):
    """Up to three model replies, through the shared client, so each one counts against the
    daily spending limit. Yields nothing when there is no key or the limit is reached."""
    llm = _assistant("llm")
    for _ in range(3):
        if llm is None or not llm.allow()[0]:
            return
        out = llm.call(system, user, purpose="coach", model=COACH_MODEL, max_tokens=max_tokens, timeout=60)
        if out:
            yield out


def compose_text(system: str, user: str, max_tokens: int = 2000) -> str | None:
    return next(_replies(system, user, max_tokens), None)


def compose_json(system: str, user: str, max_tokens: int = 2000) -> dict | None:
    """A model call expected to return a JSON object, or None. The object is requested in the
    system prompt and parsed with tolerance; every caller handles None."""
    system += "\n\nReturn ONLY a single valid JSON object. No prose, no code fences."
    return next((d for d in map(_extract_json, _replies(system, user, max_tokens)) if d is not None), None)


def _floats(text: str) -> list[float]:
    out = []
    for tok in re.findall(r"\d[\d,]*(?:\.\d+)?", text or ""):
        try:
            out.append(float(tok.replace(",", "")))
        except ValueError:
            pass
    return out


FOOD_RE = re.compile(r"\b(food|nutrition|eat|eating|ate|kcal|calorie|calories|protein|meal|meals|fuel|diet)\b", re.I)
TRAIN_RE = re.compile(r"\b(gym|lift|lifts|lifting|session|sessions|workout|workouts|train|training|upper [ab]|lower [ab]|push|pull|legs?|leg day)\b", re.I)


def validate_checkin(parsed: dict, grounding, ev: dict | None = None) -> tuple[bool, str]:
    """Validator for the win / focus / action check-in (weekly, mid-week, monthly).
    With `ev`, the win and focus must come from an area that HAS data this period: no food
    logged -> no food focus, no lifts logged -> no training focus, however it is worded.

    A claimed number is grounded if some number in `grounding` is within rounding tolerance,
    so invented figures are caught without tripping on formatting. Returns (ok, reason)."""
    if not isinstance(parsed, dict):
        return False, "not a dict"
    win, focus = parsed.get("win") or {}, parsed.get("focus") or {}
    if not isinstance(win, dict) or not isinstance(focus, dict):
        return False, "win/focus not objects"
    if not (win.get("title") and focus.get("title") and parsed.get("action")):
        return False, "missing win/focus/action"
    if isinstance(parsed.get("action"), list):
        return False, "action must be ONE action"
    gtext = grounding if isinstance(grounding, str) else json.dumps(grounding, default=str)
    ev_nums = _floats(gtext)
    claimed = _floats(" ".join(str(x) for x in (parsed.get("headline"), win.get("title"), win.get("evidence"),
                                                focus.get("title"), focus.get("evidence"))))

    def grounded(c: float) -> bool:
        return any(abs(c - e) <= max(1.0, 0.02 * abs(c)) for e in ev_nums)
    ungrounded = [c for c in claimed if c >= 10 and not grounded(c)]
    if ungrounded:
        return False, f"ungrounded numbers: {[round(x, 1) for x in ungrounded[:5]]}"
    banned = [w for w in ("MacroFactor", "Hevy", "MyFitnessPal") if w.lower() in json.dumps(parsed).lower()]
    if banned:
        return False, f"recommends another app: {banned}"
    # The prompt also says this, but a prompt is a request; this is the enforcement.
    for part, d in (("win", win), ("focus", focus)):
        if LOGGING_FOCUS_RE.search(f"{d.get('title', '')}"):
            return False, f"the {part} is about logging; pick it from what the data shows"
    if ev:
        food_days = (ev.get("logging") or {}).get("food_days", (ev.get("nutrition") or {}).get("days_logged"))
        lifts = (ev.get("training") or {}).get("sessions_done")
        for part, d in (("win", win), ("focus", focus)):
            title = d.get("title", "")
            if food_days == 0 and FOOD_RE.search(title):
                return False, (f"the {part} is about food, but no food was logged this period — choose it "
                               "from the band data (sleep, bedtime, steps, zone minutes, recovery)")
            if lifts == 0 and TRAIN_RE.search(title):
                return False, (f"the {part} is about training, but no lifts were logged this period — "
                               "choose it from the band data; ask about training in question_for_user")
    return True, "ok"


LOGGING_FOCUS_RE = re.compile(r"\b(log|logs|logged|logging|tracking|untracked|invisible|black box)\b", re.I)
# ("track" / "dark" are left out on purpose: "sleep on track" is a fine win.)


# ---------------------------------------------------------------- send + budget + memory
def send_message(text: str) -> bool:
    token = env("TELEGRAM_BOT_TOKEN")
    if not token or not CHAT_ID:
        print("TELEGRAM_BOT_TOKEN and TELEGRAM_HOME_CHANNEL must both be set", file=sys.stderr)
        return False
    for pm in ("Markdown", None):
        payload = {"chat_id": CHAT_ID, "text": text}
        if pm:
            payload["parse_mode"] = pm
        try:
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{token}/sendMessage",
                data=urllib.parse.urlencode(payload).encode())
            with urllib.request.urlopen(req, timeout=20) as r:
                if json.loads(r.read()).get("ok"):
                    return True
        except Exception:  # noqa: BLE001
            continue
    return False


# ---- budget + ledger: scripts/assistant/outbox.py ----------------------------------
# The outbox is the one ledger and the one policy for every unprompted message; these are thin
# wrappers around it.
DIGEST_CATEGORIES = {"weekly", "monthly"}            # scheduled summaries the user expects
REACTIVE_CATEGORIES = {"session-review", "preview", "chat"}   # answers to something the user did


def _outbox():
    """None is treated as 'no budget available' = no unprompted sends."""
    return _assistant("outbox")


def _kind(category: str) -> str:
    if category in DIGEST_CATEGORIES:
        return "digest"
    if category in REACTIVE_CATEGORIES:
        return "reactive"
    return "nudge"


def budget_ok(category: str) -> tuple[bool, str]:
    """May this unprompted message go out now? Policy lives in outbox.allow(): quiet hours,
    a daily cap, one topic once a day, backoff when messages go unanswered."""
    ob = _outbox()
    if ob is None:
        return False, "outbox unavailable"
    return ob.allow(_kind(category), category, at=now())


def record_send(category: str, text: str = "") -> None:
    """Record a CONFIRMED send in the ledger."""
    ob = _outbox()
    if ob is not None:
        ob.record_quiet(_kind(category), category, text, at=now())


def memory_append(line: str) -> None:
    """Append a durable coaching fact to Coach Memory under a managed section."""
    path = HEALTH / "Coach Memory.md"
    try:
        txt = path.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        return
    stamp = now().strftime("%Y-%m-%d")
    entry = f"- ({stamp}) {line.strip()}"
    marker = "## Coach-logged (auto)"
    if marker in txt:
        txt = txt.replace(marker, f"{marker}\n{entry}", 1)
    else:
        txt = txt.rstrip() + f"\n\n{marker}\n{entry}\n"
    try:
        path.write_text(txt, encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def memory_refresh(snapshot: str, working: list, leaking: list, window_days: int) -> bool:
    """Rewrite the coach-OWNED '## Adherence snapshot (auto)' section in Coach Memory from
    real logged data and bump `last_updated`. Every human-authored section is left untouched.
    Idempotent: re-running replaces the managed section in place."""
    path = HEALTH / "Coach Memory.md"
    try:
        txt = path.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        return False
    stamp = now().strftime("%Y-%m-%d")
    txt = re.sub(r"^last_updated:.*$", f"last_updated: {stamp}", txt, count=1, flags=re.M)
    sec = ["## Adherence snapshot (auto)",
           f"*Refreshed {stamp} · last {window_days} days. The coach maintains this from logged data — don't hand-edit; it gets overwritten.*",
           "", f"**Now:** {snapshot.strip()}", "", "**Working:**"]
    sec += [f"- {b.strip()}" for b in (working or ["_not enough data yet_"])]
    sec += ["", "**Leaking:**"]
    sec += [f"- {b.strip()}" for b in (leaking or ["_nothing flagged_"])]
    block = "\n".join(sec) + "\n"

    marker = "## Adherence snapshot (auto)"
    if marker in txt:
        txt = re.sub(rf"{re.escape(marker)}.*?(?=\n## )", block.rstrip() + "\n", txt, count=1, flags=re.S)
    elif "## Log" in txt:
        txt = txt.replace("## Log", block + "\n## Log", 1)
    else:
        txt = txt.rstrip() + "\n\n" + block
    try:
        path.write_text(txt, encoding="utf-8")
        return True
    except Exception:  # noqa: BLE001
        return False


WAKE_GATE = '{"wakeAgent": false}'
