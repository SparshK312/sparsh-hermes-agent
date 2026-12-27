#!/usr/bin/env python3
"""
coach.py — the health coach's messages (a multi-mode entry point on coach_engine).

Modes (--mode):
  weekly          check-in (Sunday = weekly, other days = mid-week): one win, one focus, one
                  action, validated, sent to Telegram, and the focus written to Coach Memory.
  monthly         the month's check-in (sent after the calendar card by health_monthly.sh).
  intake-check    midday intake check: speaks only when food is logged and behind pace.
  workout-check   speaks only when no workout has been logged for 2+ days in an open week.
  water-check     mid-afternoon: speaks only when logged water is behind pace.
  dinner-check    evening: speaks only when food is logged, the day is light and dinner is not in.
  logging-gap     says that food logging stopped, at a few widely spaced checkpoints.
  preview         pre-workout preview ("beat last time"), on demand.
  session-review  readout of the workout that was just finalised, on demand.
  chat            answers one message, on demand (printed, not sent).
  refresh-memory  rewrites the auto section of Coach Memory (file write only).

Every number is computed in coach_engine; the model only words it. Messages go out through the
Telegram Bot API, after which the script prints {"wakeAgent": false} so Hermes skips its agent
turn. The checks print only that gate when there is nothing to say.

  coach.py [--mode MODE] [--days N] [--dry-run] [--no-llm]
"""
from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coach_engine as E  # noqa: E402

DRY = "--dry-run" in sys.argv
NO_LLM = "--no-llm" in sys.argv
MODE = "weekly"
if "--mode" in sys.argv:
    try:
        MODE = sys.argv[sys.argv.index("--mode") + 1]
    except IndexError:
        pass
DAYS = 7
if "--days" in sys.argv:
    try:
        DAYS = int(sys.argv[sys.argv.index("--days") + 1])
    except (ValueError, IndexError):
        pass


def _emit(msg: str, category: str, *, gate_when_silent=True) -> int:
    """Deliver a coaching message: dry-run prints; else send + gate, fallback to agent."""
    if DRY:
        print(msg)
        return 0
    if E.send_message(msg):
        E.record_send(category, msg)
        print(E.WAKE_GATE)
        return 0
    print(msg)   # send failed → let Hermes deliver
    return 1


def _silent() -> int:
    print(E.WAKE_GATE if not DRY else "[silent: nothing to say]")
    return 0


# ----------------------------------------------------------------- weekly / mid-week / monthly check-in
# One WIN, one FOCUS and one ACTION, compared with the user's own recent numbers. The wearable
# data comes first because it arrives every day; food, lifts and weight are logged by hand and
# are often blank. A blank is "not logged", never a zero, so it cannot become the headline.
CHECKIN_SYS = (
    "You are the user's health & fitness coach writing their {period} check-in for Telegram. "
    "Their goal and training level are in the Profile and Coach Memory below. Address them as 'you'. "
    "Voice: plain English, blunt but warm, numbers-first, no hype, no lecturing, no therapy voice.\n\n"
    "DATA RULES (hard):\n"
    "- Use ONLY numbers in the evidence packet. `band` is what the Fitbit recorded automatically; "
    "compare `this_period` with `previous_period` and the user's own normal range — never population norms. "
    "The `targets` in the packet are fine to cite.\n"
    "- A comparison is only valid when BOTH periods have at least 4 days of that metric. A null in "
    "`previous_period` (see `not_comparable`) means there is NOTHING to compare against: describe "
    "this period on its own, never as a jump, drop or 'fixed itself'.\n"
    "- Recovery: never react to one night. Only mention HRV / resting HR if `recovery_trend` says the "
    "week's average is outside the normal range; 'baseline building' means say nothing about it.\n"
    "- `band_auto_detected_sessions` are things the Fitbit detected (mostly walks), NOT lifting.\n"
    "- Food, weight and lifts are hand-logged. 0 / blank means NOT LOGGED — never 'you didn't eat' or "
    "'you didn't train'. When they're not logged, coach on what the band shows. You may mention "
    "logging in at most one short clause. Logging is NEVER the win or the focus: the check-in has "
    "to be useful to someone who logs nothing. The win and the focus must each come from an area "
    "with data THIS period: no food logged -> neither is about food or nutrition; no lifts logged -> "
    "neither is about training. Then pick from sleep length, bedtime regularity, nights past 1 AM, "
    "steps, zone minutes or recovery.\n"
    "- If `flags` has lifts_not_logged, you do NOT know whether the user trained. Don't make training the "
    "focus, and never say 'zero sessions', 'untrained', 'haven't lifted' or 'gym at zero'. You may ask "
    "about training in question_for_user.\n"
    "- Logging happens by messaging Hermes on Telegram. Never recommend another tracking app.\n"
    "- RECENT PRIORITIES lists what you said before. Do not repeat a focus with the same wording. "
    "If the same problem is still there, change the approach (a smaller step, a different time or "
    "trigger) and say that it's a new angle.\n\n"
    "Return a JSON object EXACTLY in this shape:\n"
    "{{\n"
    '  "headline": str,            // the {period} in <= 10 words\n'
    '  "risk_level": "green"|"yellow"|"red",\n'
    '  "win":   {{"title": str, "evidence": str}},   // title <= 8 words; evidence <= 25 words: the number vs before\n'
    '  "focus": {{"title": str, "evidence": str}},   // the ONE thing to work on; same limits\n'
    '  "action": str,              // ONE specific action for the next {horizon} (what, when, how much), <= 30 words\n'
    '  "fallback_if_busy": str,    // the minimum version of that action, <= 15 words\n'
    '  "question_for_user": str    // optional, <= 20 words; "" if none. Ask only if the answer changes next {period}\n'
    "}}\n"
    "Gain-framed: say what doing the action gets them. The win must be real; if nothing improved, name "
    "the most stable good thing honestly. Short sentences; it is read on a phone."
)


def _period_label(n: datetime.date, monthly: bool = False) -> tuple[str, str, str]:
    """(period word, horizon, header) — Sunday is the weekly review, other days mid-week."""
    if monthly:
        return "month", "month", "🗓 *Monthly check-in*"
    if n.weekday() == 6:
        return "week", "7 days", "💪 *Weekly check-in*"
    return "week so far", "few days", "💪 *Mid-week check-in*"


def _render_checkin(p: dict, header: str, rng: str = "") -> str:
    risk = {"red": "🔴", "yellow": "🟡", "green": "🟢"}.get(p.get("risk_level", ""), "")
    win, focus = p.get("win") or {}, p.get("focus") or {}
    L = [f"{header}{' · ' + rng if rng else ''} {risk}".strip()]
    if p.get("headline"):
        L.append(f"_{p['headline']}_")
    L.append("")
    L.append(f"✅ *Going well:* {win.get('title', '')}")
    if win.get("evidence"):
        L.append(f"     {win['evidence']}")
    L.append(f"🎯 *Work on:* {focus.get('title', '')}")
    if focus.get("evidence"):
        L.append(f"     {focus['evidence']}")
    L += ["", f"→ *Next:* {p.get('action', '')}"]
    if p.get("fallback_if_busy"):
        L.append(f"_If it gets busy:_ {p['fallback_if_busy']}")
    q = (p.get("question_for_user") or "").strip()
    if q:
        L += ["", q]
    return "\n".join(L)


def _templated_checkin(ev: dict, header: str) -> str:
    """Deterministic fallback — band first, logging second, never asserts a zero."""
    b = (ev.get("band") or {}).get("this_period") or {}
    t, n = ev["training"], ev["nutrition"]
    L = [header, ""]
    if b.get("sleep_avg_h") is not None:
        L.append(f"{'✅' if b['sleep_avg_h'] >= E.TARGETS['sleep_h'] else '⚠️'} Sleep avg *{b['sleep_avg_h']:.1f}h* "
                 f"({b.get('nights_at_least_7h', 0)}/{b.get('nights_with_sleep_data', 0)} nights at 7h+).")
    if b.get("steps_avg") is not None:
        azm = b.get("active_zone_min_total")
        L.append(f"🚶 *{int(b['steps_avg']):,}* steps/day" + (f" · {int(azm)} zone min." if azm is not None else "."))
    if t["sessions_done"]:
        L.append(f"🏋️ {t['sessions_done']} lift session(s) logged.")
    if n["avg_kcal"] is not None:
        L.append(f"🍽 Avg *{int(n['avg_kcal'])} kcal* / {int(n['avg_protein_g'] or 0)}g protein on logged days.")
    L += ["", "_(plain summary — the coach model was unavailable)_"]
    return "\n".join(L)


def _checkin_user(ev: dict, docs: dict, days: int, extra: str = "") -> str:
    pri = E.recent_priorities(6)
    return (
        f"## Profile\n{docs['profile']}\n\n## Training Plan\n{docs['training_plan']}\n\n"
        f"## Coach Memory\n{docs['coach_memory']}\n\n"
        "## RECENT PRIORITIES (newest first — do not repeat these)\n"
        + ("\n".join(f"- {x}" for x in pri) if pri else "- none yet") + "\n\n"
        f"## Evidence packet (last {days} days)\n{json.dumps(ev, indent=2, default=str)}\n\n"
        f"{extra}Write the check-in JSON."
    )


def compose_checkin(ev: dict, days: int, monthly: bool = False, rng: str = "",
                    extra: str = "") -> tuple[str, dict | None]:
    """(message, parsed-or-None). Validated, with the templated fallback.
    Numbers are grounded against the evidence + targets + recent priorities only. The context
    docs are left out: they are long enough to contain most small integers, so grounding
    against them would let almost any invented number pass."""
    period, horizon, header = _period_label(E.now().date(), monthly)
    if not NO_LLM:
        user = _checkin_user(ev, E.context_docs(), days, extra)
        grounding = (json.dumps(ev, default=str) + json.dumps(E.TARGETS)
                     + "\n".join(E.recent_priorities(6)))
        reason = ""
        for _attempt in range(2):   # one retry, told why the first answer was rejected
            ask = user if not reason else (user + f"\n\nYour previous answer was REJECTED: {reason}. "
                                                   "Write it again and fix that.")
            parsed = E.compose_json(CHECKIN_SYS.format(period=period, horizon=horizon), ask)
            ok, reason = E.validate_checkin(parsed, grounding, ev) if parsed else (False, "no response")
            if ok:
                return _render_checkin(parsed, header, rng), parsed
            print(f"check-in: structured compose rejected ({reason})", file=sys.stderr)
        print("check-in: falling back to the template", file=sys.stderr)
    return _templated_checkin(ev, header), None


def _range_label(days: int) -> str:
    end = E.now().date() - datetime.timedelta(days=1)
    start = end - datetime.timedelta(days=days - 1)
    return f"{start:%b %-d}–{end:%-d}" if start.month == end.month else f"{start:%b %-d}–{end:%b %-d}"


def run_weekly() -> int:
    ev = E.build_evidence(DAYS)
    msg, parsed = compose_checkin(ev, DAYS, rng=_range_label(DAYS))
    rc = _emit(msg, "weekly")
    if rc == 0 and not DRY and parsed:
        E.memory_append(f"Weekly focus: {parsed['focus']['title']} → {parsed['action']}")
    return rc


def run_monthly() -> int:
    """The month's check-in, sent right after the calendar card (health_monthly.sh).
    --month YYYY-MM (default: last month)."""
    ym = None
    if "--month" in sys.argv:
        try:
            ym = sys.argv[sys.argv.index("--month") + 1]
        except IndexError:
            ym = None
    today = E.now().date()
    if ym:
        y, m = (int(x) for x in ym.split("-"))
    else:
        last = today.replace(day=1) - datetime.timedelta(days=1)
        y, m = last.year, last.month
    import calendar as _cal
    end = min(datetime.date(y, m, _cal.monthrange(y, m)[1]), today)
    days = (end - datetime.date(y, m, 1)).days + 1
    ev = E.build_evidence(days, end=end)      # food / lifts / weight AND band, month-aligned
    msg, parsed = compose_checkin(ev, days, monthly=True, rng=datetime.date(y, m, 1).strftime("%B"))
    rc = _emit(msg, "monthly")
    if rc == 0 and parsed and not DRY:
        E.memory_append(f"Monthly focus ({y}-{m:02d}): {parsed['focus']['title']} → {parsed['action']}")
    return rc


# ----------------------------------------------------------------- midday intake check
INTAKE_SYS = (
    "You are the user's coach sending a MIDDAY INTAKE CHECK. Logged intake is behind the usual pace "
    "for this time of day. Send ONE short, plain message (<60 words, plain markdown): state where "
    "intake is vs the pace for now (use the exact numbers), suggest ONE easy option for the next "
    "hour (a specific protein-dense one: a shake, a sandwich, eggs, a proper lunch), and end with a "
    "quick either/or question. Neutral and friendly, no lecture, no hype. Use ONLY the numbers given."
)


# Days without a food log at which the logging-gap message may speak. Sparse on purpose: a daily
# reminder gets ignored, and then the reminders that matter are ignored with it.
DARK_CHECKPOINTS = (2, 5, 10, 20)
DARK_TAIL_EVERY = 14   # past the last checkpoint, speak at most fortnightly


def _dark_speaks(dark: int) -> bool:
    """A checkpoint, or every DARK_TAIL_EVERY days after the last one, so a long gap is never
    dropped entirely."""
    return dark in DARK_CHECKPOINTS or (
        dark > max(DARK_CHECKPOINTS) and dark % DARK_TAIL_EVERY == 0)


def run_logging_gap() -> int:
    """Food logging has stopped. One message per checkpoint; the intake checks stay silent in
    that state because they have no numbers to work from."""
    dark = E.logging_dark_days()
    if not _dark_speaks(dark):
        return _silent()
    ok, _why = E.budget_ok("logging-gap")
    if not ok and not DRY:
        return _silent()
    # logging_dark_days returns the offset of the last day that HAS a log, so the gap starts
    # the day after it.
    since = (E.now().date() - datetime.timedelta(days=dark - 1)).strftime("%b %-d")
    if dark <= 5:
        msg = (f"📉 *No food logged since {since}* ({dark} days). I've paused the intake checks: "
               f"without a log I'd be guessing. Log one meal and they come back.")
    else:
        msg = (f"📉 *{dark} days without a food log* (since {since}). The food cards and intake "
               f"checks are paused until there is one. Log a single meal to restart them; saved "
               f"foods make it quick.")
    return _emit(msg, "logging-gap")


def run_intake_check() -> int:
    # Nothing logged today means intake is UNKNOWN, not zero, so there is no shortfall to state.
    if not E.intake_is_tracked():
        return _silent()
    pace = E.intake_pace()
    if not (pace["behind_kcal"] or pace["behind_protein"]):
        return _silent()
    ok, why = E.budget_ok("intake-check")
    if not ok and not DRY:
        return _silent()
    msg = None
    if not NO_LLM:
        msg = E.compose_text(INTAKE_SYS, f"Intake pace right now:\n{json.dumps(pace, indent=2)}", max_tokens=400)
    if not msg:
        gap = pace["kcal_expected_by_now"] - pace["kcal_so_far"]
        msg = (f"🍽️ *Midday intake check:* {pace['kcal_so_far']} kcal / {pace['protein_so_far_g']}g protein by "
               f"{pace['time']}, about {gap} kcal behind the usual pace. An easy option for the next hour: "
               f"a shake and a sandwich. Eating in or out?")
    return _emit(msg, "intake-check")


# ----------------------------------------------------------------- workout check
WORKOUT_SYS = (
    "You are the user's coach sending a WORKOUT CHECK. "
    "No workout has been LOGGED for a couple of days and the week is behind plan. That is a gap in "
    "the log, not proof that no training happened (workouts are often logged a day late), so say "
    "'no workout logged since …' and ask, never 'you haven't lifted'. "
    "Do NOT guilt-trip. Offer the 25-minute fallback session (one compound push, one compound pull, "
    "one leg movement — keep it minimal-viable) as an easy way to keep the week going, and ask for a "
    "reply of 'done' when finished. <50 words, direct and supportive, plain markdown. Use ONLY the numbers given."
)


def run_workout_check() -> int:
    ev = E.build_evidence(DAYS)
    t = ev["training"]
    today = E.now().date().isoformat()
    # A workout file dated today means today is covered.
    trained_today = (E.WORKOUTS / f"{today}.md").exists()
    # None means "never logged a workout"; it must not collapse to 0, which reads as "trained today".
    raw_idle = t.get("days_since_last_lift", t.get("days_since_last_logged_lift"))
    idle = DAYS if raw_idle is None else raw_idle
    warranted = (not trained_today) and idle >= 2 and t["sessions_done"] < t["planned_per_week"]
    if not warranted:
        return _silent()
    ok, why = E.budget_ok("workout-check")
    if not ok and not DRY:
        return _silent()
    facts = {"days_since_last_lift": idle, "sessions_this_week": t["sessions_done"],
             "planned_per_week": t["planned_per_week"], "untrained": t.get("untrained", [])}
    msg = None
    if not NO_LLM:
        msg = E.compose_text(WORKOUT_SYS, f"Training state:\n{json.dumps(facts, indent=2)}", max_tokens=300)
    if not msg:
        msg = (f"🏋️ *No workout logged in {idle} days* — {t['sessions_done']}/{t['planned_per_week']} logged this week. "
               f"If you trained and didn't log it, reply with what you did. Otherwise, "
               f"a 25-minute session keeps the week going: a squat variant, a press and a row. "
               f"Reply *done* when finished.")
    return _emit(msg, "workout-check")


# ----------------------------------------------------------------- pre-workout preview
def run_preview() -> int:
    ev = E.build_evidence(DAYS)
    prog = ev["training"].get("lift_progression") or []
    if not prog:
        return _silent()
    lines = []
    for p in prog[:6]:
        if p["status"] == "up":
            lines.append(f"• {p['lift']}: last {p['last_top_lb']:g} lb (↑ from {p['prev_top_lb']:g}) — push for more.")
        elif p["status"] in ("flat", "down"):
            lines.append(f"• {p['lift']}: last {p['last_top_lb']:g} lb ({p['status']}) — beat it today.")
        else:
            lines.append(f"• {p['lift']}: last {p['last_top_lb']:g} lb — add reps or +2.5-5 lb if warm-ups feel good.")
    msg = "🏋️ *Today — beat last time:*\n" + "\n".join(lines)
    return _emit(msg, "preview")


# ----------------------------------------------------------------- two-way chat (on demand)
CHAT_SYS = (
    "You are the user's strength & nutrition coach answering their message DIRECTLY and "
    "conversationally over Telegram. Their goal is in the Profile and Coach Memory below. "
    "COACH ADHERENCE, not the program. "
    "Direct, numbers-first, plain English, no lecturing, no therapy voice. Answer the actual "
    "question using the evidence packet + context below; quote the real numbers. If something is "
    "slipping, say so plainly and give the next concrete action. If the data needed isn't present, "
    "say so — never invent numbers. Keep it tight for chat (a few lines)."
)


def run_chat() -> int:
    # --message-file first (the skill writes the user's text to a temp file, so there is no
    # shell quoting to get wrong), then --message, then stdin.
    msg = ""
    if "--message-file" in sys.argv:
        try:
            msg = Path(sys.argv[sys.argv.index("--message-file") + 1]).read_text(encoding="utf-8").strip()
        except Exception:  # noqa: BLE001
            msg = ""
    if not msg and "--message" in sys.argv:
        try:
            msg = sys.argv[sys.argv.index("--message") + 1]
        except IndexError:
            msg = ""
    if not msg:
        try:
            msg = sys.stdin.read().strip()
        except Exception:  # noqa: BLE001
            msg = ""
    if not msg:
        print("Ask me something about your training, food, sleep, or weight.")
        return 0
    ev = E.build_evidence(DAYS)
    docs = E.context_docs()
    user = (
        f"## Profile\n{docs['profile']}\n\n## Training Plan\n{docs['training_plan']}\n\n"
        f"## Coach Memory\n{docs['coach_memory']}\n\n"
        f"## Evidence packet (last {DAYS} days)\n{json.dumps(ev, indent=2, default=str)}\n\n"
        f"## The user's message\n{msg}\n\nRespond as the coach."
    )
    out = None if NO_LLM else E.compose_text(CHAT_SYS, user, max_tokens=1200)
    if not out:
        t, n = ev["training"], ev["nutrition"]
        out = (f"Quick read: {t['sessions_done']}/{t['planned_per_week']} sessions, "
               f"avg {int(n['avg_kcal'] or 0)} kcal / {int(n['avg_protein_g'] or 0)}g protein"
               f"{', '+str(n['low_intake_days'])+' low-intake days' if n['low_intake_days'] else ''}. "
               f"(Coach model unavailable right now — ask again in a bit.)")
    print(out)   # the /coach skill relays this verbatim to the user
    return 0


# ----------------------------------------------------------------- water check-in
def run_water_check() -> int:
    """Mid-afternoon hydration check: speaks only when logged water is behind the paced target."""
    fm = E.daily_fm(E.now().date().isoformat())
    # Blank water_l means unlogged, not zero litres.
    if not E.has_value(fm, "water_l"):
        return _silent()
    water = E._f(fm, "water_l") or 0.0
    n = E.now()
    h = n.hour + n.minute / 60
    frac = max(0.0, min(1.0, (h - 7.0) / (23.0 - 7.0)))   # eating/waking window
    expected = E.TARGETS["water_l"] * frac
    if water >= expected - 0.6:                            # on/near pace → silent
        return _silent()
    ok, _why = E.budget_ok("water-check")
    if not ok and not DRY:
        return _silent()
    short = max(0.0, round(expected - water, 1))
    msg = (f"💧 *Water check:* {water:.1f}L by {n.strftime('%-I:%M %p')} — about {short:.1f}L behind "
           f"pace (target {E.TARGETS['water_l']:g}L/day). Fill a bottle now and sip through the afternoon.")
    return _emit(msg, "water-check")


# ----------------------------------------------------------------- dinner check-in
def run_dinner_check() -> int:
    """Evening check: speaks only when food is logged, dinner is not, and the day is light."""
    today = E.now().date().isoformat()
    # Same rule as the midday check: an empty log is unknown intake, not a light day.
    if not E.intake_is_tracked(today):
        return _silent()
    meals = E.meals_logged(today)
    kcal = int(E._f(E.daily_fm(today), "kcal") or 0)
    if "dinner" in meals or kcal >= 1800:                  # dinner is in, or enough already → silent
        return _silent()
    ok, _why = E.budget_ok("dinner-check")
    if not ok and not DRY:
        return _silent()
    gap = E.TARGETS["kcal"] - kcal
    msg = (f"🍽️ *Dinner check:* {kcal} kcal logged today and no dinner yet, about {gap} kcal "
           f"to target. Something protein-forward would cover most of it. "
           f"What are you having?")
    return _emit(msg, "dinner-check")


# ----------------------------------------------------------------- post-workout session review
SESSION_SYS = (
    "You are the user's strength coach giving a SHORT post-workout readout of the session they "
    "JUST finished. COACH ADHERENCE + progressive overload. "
    "Direct, numbers-first, plain English, no fluff, no fake hype. Using ONLY the session JSON: "
    "(1) one line naming what was done (split · N exercises · M sets); (2) call out lifts that beat "
    "/ matched / dropped vs last time from `lift_vs_last` (cite the lb numbers; status 'new' = "
    "first time logged); (3) ONE concrete push for next time (add reps, or +2.5–5 lb on a flat "
    "lift). If a major muscle group is missing, note it for next session. ≤5 short lines. Honest "
    "but end on a real positive. NEVER invent numbers — use only what's in the JSON."
)


def run_session_review() -> int:
    """Post-workout: a coaching readout of TODAY's session + the per-session muscle card.
    Invoked by log-workout on FINALIZE (workout clearly done). Run under the FITNESS venv —
    the muscle card render needs cairosvg."""
    today = E.now().date().isoformat()
    ev = E.session_evidence(today)
    if not ev:
        return _silent()   # no workout logged today — nothing to review
    msg = None
    if not NO_LLM:
        msg = E.compose_text(SESSION_SYS, json.dumps(ev, indent=2, default=str), max_tokens=1200)
    if not msg:
        lines = [f"🏋️ *{ev['split']}* — {len(ev['exercises'])} exercises, {ev['total_sets']} sets."]
        for ex in ev["exercises"][:8]:
            w = ex.get("top_lb")
            lines.append(f"• {ex['name']}: {ex['sets']} sets" + (f" @ {w:g} lb" if w else ""))
        if ev["muscles_worked"]:
            lines.append("Hit: " + ", ".join(ev["muscles_worked"].keys()) + ".")
        msg = "\n".join(lines)
    rc = _emit(msg, "session-review")
    # send the per-session muscle card (heat mode) — needs cairosvg (fitness venv)
    if not DRY:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import fitness_report as FR  # noqa: E402
            FR.send_session_card(today)
        except Exception as e:  # noqa: BLE001
            print(f"session card send failed: {e}", file=sys.stderr)
    return rc


# ----------------------------------------------------------------- coach-memory refresh
REFRESH_SYS = (
    "You maintain the 'Adherence snapshot' in the user's Coach Memory from REAL logged data. "
    "Given the evidence packet, output JSON: {\"snapshot\": \"<=20-word current-state line\", "
    "\"working\": [2-4 short bullets — patterns/behaviors that ARE driving adherence], "
    "\"leaking\": [2-4 short bullets — where adherence breaks]}. Ground EVERY bullet in the "
    "data and cite real numbers (sessions/week, avg kcal & protein, days logged, weight "
    "trend, and the band's sleep / steps / zone minutes). Weigh what Coach Memory says "
    "matters most. Be specific and plain — no hype, no generic "
    "advice, NEVER invent numbers. A blank or 0 for food / lifts / weight means NOT LOGGED: "
    "say 'not logged', never 'didn't eat', 'didn't train', 'abandoned' or 'almost certainly "
    "under target'. If a field has no data, say so plainly rather than fabricating."
)


def run_refresh_memory() -> int:
    """Refresh the coach-owned 'Adherence snapshot (auto)' section of Coach Memory from the
    last 4 weeks of data + bump last_updated. Silent (file write only, no Telegram); meant to
    run weekly so the coaching memory never goes stale. Reuses the weekly evidence.
    There is one write point, behind the --dry-run guard."""
    ev = E.build_evidence(28)
    n, t, bw = ev["nutrition"], ev["training"], ev["bodyweight"]
    snap, working, leaking, how = None, [], [], "templated"
    if not NO_LLM:
        docs = E.context_docs()
        user = (f"## Profile\n{docs['profile']}\n\n## Coach Memory\n{docs['coach_memory']}\n\n"
                f"## Evidence packet (last {ev['window_days']} days)\n"
                f"{json.dumps(ev, indent=2, default=str)}\n\nOutput the adherence-snapshot JSON.")
        parsed = E.compose_json(REFRESH_SYS, user)
        if parsed and parsed.get("snapshot"):
            snap, working, leaking, how = (parsed.get("snapshot", ""), parsed.get("working", []),
                                           parsed.get("leaking", []), "model")
        else:
            print("refresh: structured compose failed; templated", file=sys.stderr)
    if snap is None:
        # deterministic fallback straight from the evidence numbers (blank = not logged)
        b = (ev.get("band") or {}).get("this_period") or {}
        snap = (f"{t['sessions_done']} lifts logged in {ev['window_days']}d · food logged "
                f"{n['days_logged']}/{ev['window_days']} days"
                + (f" · band sleep avg {b['sleep_avg_h']}h, {int(b['steps_avg']):,} steps/day"
                   if b.get("sleep_avg_h") and b.get("steps_avg") else ""))
        if b.get("nights_with_sleep_data"):
            working.append(f"Sleep {b.get('nights_at_least_7h', 0)}/{b['nights_with_sleep_data']} nights at 7h+ (band)")
        if t["sessions_done"]:
            working.append(f"{t['sessions_done']} sessions logged in the window")
        if n["avg_protein_g"] is not None and n["avg_protein_g"] < E.TARGETS["protein_g"]:
            leaking.append(f"Protein under target on logged days — averaging {n['avg_protein_g']}g vs {E.TARGETS['protein_g']}g")
        if n["low_intake_days"]:
            leaking.append(f"{n['low_intake_days']} low-intake day(s), below {n['low_intake_threshold_kcal']} kcal")
        if t.get("untrained"):
            leaking.append("Untrained muscle groups this window: " + ", ".join(t["untrained"]))
        if not t["sessions_done"] and not n["days_logged"]:
            leaking.append("Lifts and food not logged this window — unknown, not zero")
    if DRY:
        print(json.dumps({"snapshot": snap, "working": working, "leaking": leaking, "via": how}, indent=2))
        return 0
    ok = E.memory_refresh(snap, working, leaking, ev["window_days"])
    print(f"refreshed coach memory ({how})" if ok else "refresh write failed")
    return 0 if ok else 1


def main() -> int:
    run = {
        "weekly": run_weekly,
        "monthly": run_monthly,
        "session-review": run_session_review,
        "refresh-memory": run_refresh_memory,
        "intake-check": run_intake_check,
        "logging-gap": run_logging_gap,
        "workout-check": run_workout_check,
        "preview": run_preview,
        "chat": run_chat,
        "water-check": run_water_check,
        "dinner-check": run_dinner_check,
    }.get(MODE)
    if run is None:                       # never fall through to a real message on a typo
        print(f"coach.py: unknown --mode {MODE!r}", file=sys.stderr)
        return 2
    return run()


if __name__ == "__main__":
    sys.exit(main())
