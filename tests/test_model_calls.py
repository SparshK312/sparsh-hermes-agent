"""Every model call goes through scripts/assistant/llm.py, so the daily limit sees all of them."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "scripts"


@pytest.fixture
def llm(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("HERMES_ASSISTANT_DIR", str(tmp_path / "assistant"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    for d in ("assistant", "fitness", "hae"):
        monkeypatch.syspath_prepend(str(S / d))
    for n in ("llm", "coach_engine", "fitness_report", "health_morning_brief_gate"):
        sys.modules.pop(n, None)
    import llm as mod
    mod.replies = ["ok"]
    real = mod.call

    def post(body, key, timeout):
        text = mod.replies.pop(0) if len(mod.replies) > 1 else mod.replies[0]
        return {"stop_reason": "end_turn", "usage": {"input_tokens": 1000, "output_tokens": 100},
                "content": [{"type": "text", "text": text}]}
    mod.call = lambda *a, **k: real(*a, **{**k, "post": post})
    yield mod
    for n in ("llm", "coach_engine", "fitness_report", "health_morning_brief_gate"):
        sys.modules.pop(n, None)


def purposes(llm):
    return [r["purpose"] for r in llm.today_rows()]


def test_no_other_script_talks_to_the_model_directly():
    direct = [p.name for p in S.rglob("*.py") if "api.anthropic.com" in p.read_text()]
    assert direct == ["llm.py"]


def test_coach_calls_are_counted_and_stop_at_the_limit(llm, monkeypatch):
    import coach_engine as E
    llm.replies = ["not json", 'Sure: {"a": 1}']
    assert E.compose_json("s", "u") == {"a": 1}
    assert purposes(llm) == ["coach", "coach"]
    monkeypatch.setattr(llm, "DAILY_USD_CEILING", 0.0)
    assert E.compose_text("s", "u") is None
    assert purposes(llm) == ["coach", "coach"]


def test_the_brief_is_counted_checked_and_falls_back_at_the_limit(llm, monkeypatch):
    import health_morning_brief_gate as g
    monkeypatch.setattr(g, "_log", lambda m: None)
    monkeypatch.setattr(g, "health_block", lambda facts: [])
    llm.replies = ["Morning. All quiet today.", '{"unsupported": []}']
    assert g.compose_rich({"x": 1}) == "Morning. All quiet today."
    assert purposes(llm) == ["morning-brief", "brief-verify"]
    monkeypatch.setattr(llm, "DAILY_USD_CEILING", 0.0)
    assert g.compose_rich({"x": 1}) is None and len(purposes(llm)) == 2


def test_numbers_and_times_must_match_whole(llm):
    import ground
    facts = "The visit is at 2:30 PM. 4 items, total $1,200.50."
    assert ground.validate("It is at 2:30 PM and costs $1200.50.", facts)[0]
    assert not ground.validate("It is at 4:30 PM.", facts)[0]
    assert not ground.validate("It costs $200.", facts)[0]
