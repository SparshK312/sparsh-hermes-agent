"""cost_monitor.py counts the spend of the scripts that call the API directly."""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime
from pathlib import Path

import pytest

M = Path(__file__).resolve().parent.parent / "scripts" / "monitor"


def _load(name, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_ASSISTANT_DIR", str(tmp_path / "assistant"))
    spec = importlib.util.spec_from_file_location(name, M / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cost_monitor_counts_direct_api_spend(tmp_path, monkeypatch):
    C = _load("cost_monitor", tmp_path, monkeypatch)
    now = datetime(2026, 3, 16, 21, 0)
    assert C.direct_spend(now) == (0.0, 0.0)                                     # no file yet
    (tmp_path / "assistant").mkdir()
    rows = [{"day": "2026-03-16", "usd": 0.11}, {"day": "2026-03-16", "usd": 0.05}, {"day": "2026-03-03", "usd": 0.40},
            {"day": "2026-02-28", "usd": 9.0}]
    (tmp_path / "assistant" / "spend.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n{broken\n")
    d, m = C.direct_spend(now)
    assert d == pytest.approx(0.16) and m == pytest.approx(0.56)


def test_compute_adds_direct_spend_to_the_chat_agent_total(tmp_path, monkeypatch):
    import sqlite3
    C = _load("cost_monitor", tmp_path, monkeypatch)
    db = tmp_path / "state.db"
    con = sqlite3.connect(db)
    con.execute("create table sessions (model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, "
                "reasoning_tokens, started_at, estimated_cost_usd, billing_provider)")
    con.execute("insert into sessions values ('claude-sonnet-4-6',0,0,0,0,0,?,1.00,'anthropic')", (datetime.now().timestamp(),))
    con.commit(); con.close()
    monkeypatch.setattr(C, "STATE_DB", str(db))
    (tmp_path / "assistant").mkdir()
    (tmp_path / "assistant" / "spend.jsonl").write_text(json.dumps({"day": datetime.now().strftime("%Y-%m-%d"), "usd": 0.25}) + "\n")
    _now, daily, mtd = C.compute()
    assert daily == pytest.approx(1.25) and mtd == pytest.approx(1.25)


def test_cost_log_breaks_spend_down_by_day_and_is_written_once_a_day(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setenv("HERMES_VAULT", str(tmp_path / "vault"))
    C = _load("cost_monitor", tmp_path, monkeypatch)
    now = datetime(2026, 3, 16, 21, 0)
    db = tmp_path / "state.db"
    con = sqlite3.connect(db)
    con.execute("create table sessions (source, started_at, actual_cost_usd, estimated_cost_usd)")
    t = now.timestamp()
    con.executemany("insert into sessions values (?,?,?,?)", [
        ("telegram", t - 100, None, 1.13), ("telegram", t - 200, None, 0.20), ("cron", t - 300, None, 0.40),
        ("cli", t - 400, None, 0.45), ("telegram", t - 86400, None, 0.30)])
    con.commit(); con.close()
    monkeypatch.setattr(C, "STATE_DB", str(db))
    (tmp_path / "assistant").mkdir()
    (tmp_path / "assistant" / "spend.jsonl").write_text(json.dumps({"day": "2026-03-16", "usd": 0.16}) + "\n")
    today = C.cost_rows(now)[0]
    assert today["day"] == "2026-03-16" and today["chat"] == pytest.approx(1.33) and today["scheduled"] == pytest.approx(0.40)
    assert today["scripts"] == pytest.approx(0.16) and today["other"] == pytest.approx(0.45)
    assert today["total"] == pytest.approx(2.34) and today["chat_sessions"] == 2 and today["max_session"] == pytest.approx(1.13)
    assert C.write_cost_log(now) is False                                   # 9 PM: not the daily run
    assert C.write_cost_log(now.replace(hour=23)) is True
    text = (tmp_path / "vault" / "09 - Systems" / "Hermes" / "Cost Report.md").read_text()
    assert "| 2026-03-16 | **$2.34** | $1.33 | $0.40 | $0.16 | $0.45 | 2 | $1.13 |" in text
    assert "| 2026-03-15 | **$0.30** |" in text and "**Month to date: $2.64**" in text
    assert "2026-03-10" not in text                                          # empty days are not listed


def test_the_cost_log_prints_the_same_ceilings_the_guard_enforces(tmp_path, monkeypatch):
    C = _load("cost_monitor", tmp_path, monkeypatch)
    spec = importlib.util.spec_from_file_location("sg", M.parent.parent / "plugins" / "spend-guard" / "__init__.py")
    G = importlib.util.module_from_spec(spec); spec.loader.exec_module(G)
    assert (C.DAILY_HARD, C.MONTHLY_HARD) == (G.DAILY_HARD_USD, G.MONTHLY_HARD_USD)
