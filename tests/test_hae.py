"""Tests for the Apple Health pipeline:
  * hae_process: kJ->kcal conversion, sleep-stage extraction, heart-rate min/avg/max,
    daily-grouped point -> per-day row.
  * hae_daily_ingest: the line-targeted frontmatter edit keeps the body, every existing field and
    exactly two frontmatter delimiters, and never overwrites a hand edit.
  * hae_ingest: the listener is local by default and stores nothing without the right token.
"""
from __future__ import annotations

import http.client
import importlib.util
import json
import socket
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
HAE_DIR = REPO_ROOT / "scripts" / "hae"


def _load(mod_name: str):
    spec = importlib.util.spec_from_file_location(mod_name, HAE_DIR / f"{mod_name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_process_payload_parses_daily_metrics(tmp_path):
    proc = _load("hae_process")
    payload = {
        "data": {
            "metrics": [
                {"name": "step_count", "units": "count",
                 "data": [{"date": "2026-04-01 00:00:00 -0400", "qty": 10000.4}]},
                {"name": "active_energy", "units": "kJ",
                 "data": [{"date": "2026-04-01 00:00:00 -0400", "qty": 2092}]},
                {"name": "heart_rate", "units": "count/min",
                 "data": [{"date": "2026-04-01 00:00:00 -0400", "Min": 50, "Avg": 74.6, "Max": 150}]},
                {"name": "sleep_analysis", "units": "hr",
                 "data": [{"date": "2026-04-14 00:00:00 -0400", "totalSleep": 7.0,
                           "core": 4.5, "deep": 1.0, "rem": 1.504, "awake": 0.5,
                           "inBed": 7.5, "sleepStart": "2026-04-13 23:00 -0400",
                           "sleepEnd": "2026-04-14 06:30 -0400"}]},
            ]
        }
    }
    f = tmp_path / "p.json"
    f.write_text(json.dumps(payload))
    days: dict = {}
    proc.process_payload(f, days)

    a = days["2026-04-01"]
    assert a["steps"] == 10000                       # round
    assert a["active_kcal"] == round(2092 / 4.184)  # kJ -> kcal == 500
    assert a["hr_min"] == 50 and a["hr_avg"] == 75 and a["hr_max"] == 150

    s = days["2026-04-14"]
    assert s["sleep_total_h"] == 7.0
    assert s["sleep_deep_h"] == 1.0
    assert s["sleep_rem_h"] == 1.5                    # rounded to two places
    assert s["sleep_start"].startswith("2026-04-13")


def test_cumulative_metrics_take_max_not_last(tmp_path):
    """Steps/active-energy are daily TOTALS — across same-day payloads the archive must
    keep the LARGEST (a late partial must not clobber a fuller value). Snapshots (RHR)
    still take the last value."""
    proc = _load("hae_process")

    def payload(steps, akcal_kj, rhr):
        return {"data": {"metrics": [
            {"name": "step_count", "data": [{"date": "2026-06-15 10:00:00 -0400", "qty": steps}]},
            {"name": "active_energy", "units": "kJ", "data": [{"date": "2026-06-15 10:00:00 -0400", "qty": akcal_kj}]},
            {"name": "resting_heart_rate", "data": [{"date": "2026-06-15 10:00:00 -0400", "qty": rhr}]},
        ]}}

    days = {}
    import json as _j
    for steps, kj, rhr in [(8000, 4000, 52), (14000, 7000, 55), (12000, 6500, 50)]:
        f = tmp_path / f"p_{steps}.json"
        f.write_text(_j.dumps(payload(steps, kj, rhr)))
        proc.process_payload(f, days)

    row = days["2026-06-15"]
    assert row["steps"] == 14000                       # MAX, not the last (12000)
    assert row["active_kcal"] == round(7000 / 4.184)   # MAX active energy
    assert row["resting_hr"] == 50                      # snapshot → last write wins


def test_daily_ingest_frontmatter_is_line_targeted(tmp_path):
    ing = _load("hae_daily_ingest")
    note = tmp_path / "2026-04-01.md"
    note.write_text(
        '---\n'
        'date: "2026-04-01"\n'
        'type: daily\n'
        'sleep_hours: \n'
        'kcal: 1500\n'
        '\n'                       # a blank line mid-frontmatter (real notes have these)
        'water_l: 0.5\n'
        '---\n'
        '\n# Body\n\nsome text with --- a dash inside\n'
    )
    changed, _ = ing.update_frontmatter(
        note, {"sleep_hours": "7.25", "steps": "8000"}, {}, ing.SLEEP_FIELDS)
    assert changed == 2
    out = note.read_text()
    # existing values preserved
    assert 'date: "2026-04-01"' in out
    assert "kcal: 1500" in out
    assert "water_l: 0.5" in out
    # sleep_hours updated in place (not duplicated)
    assert out.count("sleep_hours:") == 1
    assert "sleep_hours: 7.25" in out
    # new field appended
    assert "steps: 8000" in out
    # body preserved
    assert "# Body" in out and "some text" in out
    # exactly two frontmatter delimiters (the body dash is not line-anchored '---')
    assert out.count("\n---\n") == 1 and out.startswith("---\n")

    # idempotent: re-running with the same values changes nothing
    changed2, _ = ing.update_frontmatter(
        note, {"sleep_hours": "7.25", "steps": "8000"}, {}, ing.SLEEP_FIELDS)
    assert changed2 == 0


def test_daily_ingest_never_clobbers_manual_sleep_edit(tmp_path):
    """A hand-corrected sleep value must survive the next sync; accumulating
    activity must still update."""
    ing = _load("hae_daily_ingest")
    note = tmp_path / "2026-04-02.md"
    note.write_text("---\ntype: daily\nsleep_hours: 7.5\nsteps: 5000\n---\n\n# Body\n")

    # HAE last wrote sleep 6.5 but the note now says 7.5 (user corrected it);
    # archive still says 6.5 and steps climbed to 8000.
    prev = {"sleep_hours": "6.5"}
    changed, written = ing.update_frontmatter(
        note, {"sleep_hours": "6.5", "steps": "8000"}, prev, ing.SLEEP_FIELDS)
    out = note.read_text()
    assert "sleep_hours: 7.5" in out          # manual correction protected
    assert "steps: 8000" in out               # activity still accumulates
    assert "sleep_hours" not in written       # HAE no longer owns the edited field

    # HAE refreshes its OWN unchanged sleep value (no manual edit since last write)
    note.write_text("---\ntype: daily\nsleep_hours: 6.5\n---\n\n# Body\n")
    ing.update_frontmatter(note, {"sleep_hours": "6.7"}, {"sleep_hours": "6.5"}, ing.SLEEP_FIELDS)
    assert "sleep_hours: 6.7" in note.read_text()


# ---- hae_ingest: the listener ----
TOKEN = "test-token-not-a-secret"


def _ingest(tmp_path, monkeypatch, **env):
    for k in ("HAE_INGEST_TOKEN", "HAE_INGEST_BIND", "HAE_INGEST_PORT", "HAE_REQUIRE_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HAE_HEALTH_DIR", str(tmp_path / "hae"))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    mod = _load("hae_ingest")
    monkeypatch.setattr(mod, "_log", lambda m: mod.__dict__.setdefault("logs", []).append(m))
    return mod


@pytest.fixture
def post(tmp_path):
    """Start the real handler on a free local port and POST to it."""
    servers = []

    def _post(mod, headers=None, body=b'{"data": {}}'):
        srv = mod.ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
        servers.append(srv)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
        c.request("POST", "/hae", body=body, headers={"Connection": "close", **(headers or {})})
        code = c.getresponse().status
        c.close()
        return code, sorted((tmp_path / "hae").rglob("*.json"))
    yield _post
    for s in servers:
        s.shutdown()
        s.server_close()


def test_listener_accepts_the_right_token_and_stores_the_payload(tmp_path, monkeypatch, post):
    mod = _ingest(tmp_path, monkeypatch, HAE_INGEST_TOKEN=TOKEN)
    code, files = post(mod, {"Authorization": f"Bearer {TOKEN}"})
    assert code == 200 and len(files) == 2                       # raw/<timestamp>.json and last.json
    assert post(mod, {"Authorization": TOKEN})[0] == 200         # the bare token works too


def test_listener_rejects_a_missing_token(tmp_path, monkeypatch, post):
    mod = _ingest(tmp_path, monkeypatch, HAE_INGEST_TOKEN=TOKEN)
    assert post(mod) == (401, [])


@pytest.mark.parametrize("header", ["Bearer wrong", "wrong", "Bearer ", f"Bearer {TOKEN}x", f"Basic {TOKEN}", "Bearer caf\u00e9"])
def test_listener_rejects_a_wrong_token_and_never_logs_it(tmp_path, monkeypatch, post, header):
    mod = _ingest(tmp_path, monkeypatch, HAE_INGEST_TOKEN=TOKEN)
    assert post(mod, {"Authorization": header}) == (401, [])
    assert not any(TOKEN in m or "wrong" in m for m in mod.logs)


def test_turning_the_requirement_off_allows_a_missing_token_but_not_a_wrong_one(tmp_path, monkeypatch, post):
    mod = _ingest(tmp_path, monkeypatch, HAE_INGEST_TOKEN=TOKEN, HAE_REQUIRE_TOKEN="false")
    assert post(mod, {"Authorization": "Bearer wrong"}) == (401, [])
    assert post(mod)[0] == 200


def test_listener_will_not_start_without_a_token(tmp_path, monkeypatch):
    mod = _ingest(tmp_path, monkeypatch)
    monkeypatch.setattr(mod, "ThreadingHTTPServer", lambda *a: pytest.fail("it started listening"))
    assert mod.main() == 1 and "HAE_INGEST_TOKEN" in mod.logs[-1]


def test_listener_binds_to_this_machine_unless_told_otherwise(tmp_path, monkeypatch):
    class Fake:
        def __init__(self, addr, handler):
            seen.append(addr)

        def serve_forever(self):
            pass
    seen = []
    for env in ({}, {"HAE_INGEST_BIND": "192.0.2.5"}, {"HAE_INGEST_BIND": " "}):
        mod = _ingest(tmp_path, monkeypatch, HAE_INGEST_TOKEN=TOKEN, **env)
        monkeypatch.setattr(mod, "ThreadingHTTPServer", Fake)
        assert mod.main() == 0
    assert seen == [("127.0.0.1", 8789), ("192.0.2.5", 8789), ("127.0.0.1", 8789)]


@pytest.mark.parametrize("value,required", [("true", True), ("", True), ("flase", True), ("false", False), ("0", False), ("No", False)])
def test_only_an_explicit_off_drops_the_token_requirement(tmp_path, monkeypatch, value, required):
    assert _ingest(tmp_path, monkeypatch, HAE_REQUIRE_TOKEN=value).REQUIRE_TOKEN is required


def test_a_refused_post_ends_the_connection(tmp_path, monkeypatch):
    """The refused body is never read. On a kept-alive connection it would be parsed as the next
    request, so exactly one answer may come back."""
    mod = _ingest(tmp_path, monkeypatch, HAE_INGEST_TOKEN=TOKEN)
    srv = mod.ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    body = b"GET /health HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
    with socket.create_connection(srv.server_address, timeout=5) as c:
        c.sendall(b"POST /hae HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        got = b""
        while chunk := c.recv(4096):
            got += chunk
    srv.shutdown()
    srv.server_close()
    assert got.count(b"HTTP/1.1 ") == 1 and b" 401 " in got
