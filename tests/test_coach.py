"""Behaviour tests for the coach's deterministic layer: the midday intake-pace maths, per-lift
progression, the message budget (quiet hours, daily cap, one topic a day) and the command line.
The check-in validator is tested in scripts/fitness/test_health_cards.py. Offline.
"""
from __future__ import annotations

import datetime
import os
import re
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

FIT = Path(__file__).resolve().parent.parent / "scripts" / "fitness"
sys.path.insert(0, str(FIT))

import coach_engine as E  # noqa: E402

TZ = ZoneInfo("America/New_York")


# ---- intake pace (the midday check) ----
def test_intake_pace_flags_behind(monkeypatch):
    monkeypatch.setattr(E, "now", lambda: datetime.datetime(2026, 6, 15, 15, 0, tzinfo=TZ))
    monkeypatch.setattr(E, "todays_intake", lambda: {"kcal": 0, "protein_g": 0, "meals": []})
    p = E.intake_pace()
    assert p["behind_kcal"] and p["behind_protein"]
    assert p["kcal_expected_by_now"] > 0          # 7am-11pm window, 3pm ≈ half the day
    assert p["kcal_so_far"] == 0


def test_intake_pace_on_track_not_flagged(monkeypatch):
    monkeypatch.setattr(E, "now", lambda: datetime.datetime(2026, 6, 15, 15, 0, tzinfo=TZ))
    monkeypatch.setattr(E, "todays_intake", lambda: {"kcal": 1500, "protein_g": 90, "meals": ["breakfast", "lunch"]})
    p = E.intake_pace()
    assert not p["behind_kcal"] and not p["behind_protein"]


# ---- per-lift progression ----
def test_lift_progression_up_flat_down(tmp_path, monkeypatch):
    wdir = tmp_path / "07 - Health" / "Workouts"
    wdir.mkdir(parents=True)

    def w(date, weight):
        (wdir / f"{date}.md").write_text(
            f"---\ntype: workout\ndate: {date}\nexercises:\n  - name: Bench Press\n    sets:\n"
            f"      - {{weight_lb: {weight}, reps: null}}\n---\n")
    w("2026-06-10", 90)
    w("2026-06-13", 100)   # later session, heavier → up
    monkeypatch.setattr(E, "WORKOUTS", wdir)
    monkeypatch.setattr(E, "now", lambda: datetime.datetime(2026, 6, 15, 12, 0, tzinfo=TZ))
    prog = {p["lift"]: p for p in E.lift_progression(14)}
    assert prog["bench press"]["status"] == "up"
    assert prog["bench press"]["last_top_lb"] == 100.0
    assert prog["bench press"]["prev_top_lb"] == 90.0


# ---- message budget (scripts/assistant/outbox.py) ----
def test_budget_quiet_hours(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_ASSISTANT_DIR", str(tmp_path))
    monkeypatch.setattr(E, "now", lambda: datetime.datetime(2026, 6, 15, 23, 30, tzinfo=TZ))
    ok, reason = E.budget_ok("intake-check")
    assert not ok and "quiet" in reason


def test_budget_daily_cap(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_ASSISTANT_DIR", str(tmp_path))
    monkeypatch.setattr(E, "now", lambda: datetime.datetime(2026, 6, 15, 14, 0, tzinfo=TZ))
    assert E.budget_ok("a")[0]
    for _cat in ("a", "b", "c", "d"):
        E.record_send(_cat, "text")
    ok, why = E.budget_ok("e")
    assert not ok and "cap" in why   # 4 nudges already sent today


def test_weekly_checkin_is_recorded_but_not_counted_against_the_cap(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_ASSISTANT_DIR", str(tmp_path))
    monkeypatch.setattr(E, "now", lambda: datetime.datetime(2026, 6, 15, 14, 0, tzinfo=TZ))
    for _cat in ("weekly", "session-review", "a", "b", "c"):
        E.record_send(_cat, "text")
    assert E.budget_ok("d")[0]        # 3 nudges + a digest + a reactive = still under 4
    assert len((tmp_path / "outbox.jsonl").read_text().splitlines()) == 5


def test_no_outbox_module_means_no_unprompted_sends(monkeypatch):
    """A deploy that forgot to copy scripts/assistant/ must silence nudges, not unlimit them."""
    monkeypatch.setattr(E, "_outbox", lambda: None)
    monkeypatch.setattr(E, "now", lambda: datetime.datetime(2026, 6, 15, 14, 0, tzinfo=TZ))
    ok, why = E.budget_ok("intake-check")
    assert not ok and "unavailable" in why
    E.record_send("intake-check", "text")      # and recording must not raise


# ---- command line ----
CRON = FIT.parent / "cron"
CRON_MODES = sorted({(p.name, m) for p in CRON.glob("*.sh")
                     for m in re.findall(r"coach\.py\S*\s+--mode\s+([a-z-]+)", p.read_text())})


def _coach(tmp_path, *args):
    (tmp_path / "vault").mkdir(exist_ok=True)
    return subprocess.run([sys.executable, str(FIT / "coach.py"), *args], capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "HERMES_VAULT": str(tmp_path / "vault"),
                               "HERMES_ASSISTANT_DIR": str(tmp_path / "assistant")})


def test_an_unknown_mode_is_an_error_not_a_check_in(tmp_path):
    r = _coach(tmp_path, "--mode", "no-such-mode", "--dry-run", "--no-llm")
    assert r.returncode == 2 and "unknown --mode" in r.stderr and r.stdout == ""


@pytest.mark.parametrize("wrapper,mode", CRON_MODES)
def test_every_cron_wrapper_asks_for_a_mode_that_exists(tmp_path, wrapper, mode):
    r = _coach(tmp_path, "--mode", mode, "--dry-run", "--no-llm")
    assert r.returncode == 0, f"{wrapper}: --mode {mode}: {r.stderr[-300:]}"
