"""scripts/assistant/loops.py + loop_extract.py — the open-threads store and its intake
from the vault log. Every name, thread and date is invented."""
from __future__ import annotations

import datetime
import importlib.util
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

A = Path(__file__).resolve().parent.parent / "scripts" / "assistant"
TZ = ZoneInfo("America/New_York")
TODAY = datetime.date(2026, 3, 16)


def T(h=12, m=0, day=16):
    return datetime.datetime(2026, 3, day, h, m, tzinfo=TZ)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_ASSISTANT_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("HERMES_VAULT", str(tmp_path / "vault"))
    (tmp_path / "vault").mkdir()
    sys.path.insert(0, str(A))
    for name in ("loops", "llm", "loop_extract"):
        sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location("loop_extract", A / "loop_extract.py")
    X = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(X)
    X.loops.now = lambda: T()
    return X, X.loops, tmp_path


def write_log(tmp_path, day, *entries):
    p = tmp_path / "vault" / "Log" / "2026" / "2026-03" / f"2026-03-{day:02d}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    old = p.read_text() if p.exists() else "---\ntype: log\n---\n"
    p.write_text(old + "".join(f"\n## [2026-03-{day:02d}] {a} | {scope} — {summary}\n- body line\n"
                               for a, scope, summary in entries))


def reply(*ops):
    return lambda s, u: json.dumps({"ops": list(ops)})


# ------------------------------------------------------------------ the store
def test_add_update_close_and_the_view(env):
    X, L, tmp = env
    d = L.load()
    lid = L.add(d, title="Acme roof quote", kind="waiting_on", who="Dana", next_step="ask Lee instead",
                due="2026-03-18", source={"date": "2026-03-16", "scope": "Acme"}, at=T())
    assert d["loops"][lid]["next_check_at"].startswith("2026-03-18T10:00")
    assert L.add(d, title="ACME  roof quote!", kind="waiting_on", next_step="try the other number", at=T()) == lid   # same thread
    assert len(d["loops"]) == 1 and d["loops"][lid]["next_step"] == "try the other number"
    L.save(d)
    assert L.write_view(d, at=T()) is True
    view = (tmp / "vault" / "00 - Dashboard" / "Open Loops.md").read_text()
    assert "| Acme roof quote | Waiting on | Dana | try the other number | Wed Mar 18 | Wed Mar 18 |" in view
    assert L.write_view(d, at=T(day=17)) is False                     # same content next day: no rewrite
    with pytest.raises(ValueError):
        L.close(d, lid, "  ")                                         # no evidence, no close
    L.close(d, lid, "quote received", at=T(day=17))
    assert L.open_loops(d) == [] and L.write_view(d, at=T(day=17)) is True
    assert "quote received" in (tmp / "vault" / "00 - Dashboard" / "Open Loops.md").read_text()


def test_corrupt_store_is_refused_never_overwritten(env):
    X, L, tmp = env
    (tmp / "state").mkdir()
    (tmp / "state" / "loops.json").write_text("{broken")
    with pytest.raises(L.LoopsError):
        L.load()
    with pytest.raises(L.LoopsError):
        X.run(tmp / "vault", today=TODAY, call=reply())
    assert (tmp / "state" / "loops.json").read_text() == "{broken"
    assert L.main(["list"]) == 2


def test_every_loop_expires_and_two_unanswered_asks_make_it_dormant(env):
    X, L, tmp = env
    d = L.load()
    a = L.add(d, title="No date thread", kind="waiting_on", at=T())
    b = L.add(d, title="Asked thread", kind="my_move", due="2026-03-18", at=T())
    assert d["loops"][a]["expires_at"].startswith("2026-03-30")       # 14 days, even with no date given
    assert [lid for lid, _ in L.due(d, at=T(day=17))] == []
    assert [lid for lid, _ in L.due(d, at=T(day=18))] == [b, a]        # b: its due date 10:00; a: +2 days (12:00)
    L.note_ask(d, b, at=T(day=18))
    assert d["loops"][b]["status"] == "open" and d["loops"][b]["next_check_at"].startswith("2026-03-20")
    L.note_ask(d, b, at=T(day=20))
    assert d["loops"][b]["status"] == "dormant"
    assert L.sweep(d, at=T(day=29)) == [] and L.sweep(d, at=T(day=30)) == [a]
    assert d["loops"][a]["status"] == "dormant" and L.open_loops(d) == []
    L.update(d, b, check_after="2026-04-05", at=T(day=30))            # new information revives it
    assert d["loops"][b]["status"] == "open" and d["loops"][b]["asks"] == []


def test_cli_refuses_an_ambiguous_fragment(env, capsys):
    X, L, tmp = env
    assert L.main(["add", "--title", "Acme roof quote", "--kind", "waiting_on", "--who", "Dana"]) == 0
    assert L.main(["add", "--title", "Acme gutter repair", "--kind", "waiting_on"]) == 0
    with pytest.raises(SystemExit) as e:
        L.main(["close", "acme", "--evidence", "done"])
    assert "2 open loops match" in str(e.value)
    assert L.main(["close", "roof quote", "--evidence", "quote received Mar 17"]) == 0
    assert [lp["title"] for _, lp in L.open_loops(L.load())] == ["Acme gutter repair"]


# ------------------------------------------------------------------ intake from the log
def test_tagged_entry_becomes_a_loop_without_any_model_call(env):
    X, L, tmp = env
    write_log(tmp, 16, ("update", "Acme", "quote requested from Dana ⏳ who=Dana; by=2026-03-18; then=ask Lee instead"),
              ("update", "hermes:prefill", "machine entry ⏳ who=Bot; by=2026-03-18; then=nothing"))

    def boom(s, u):
        raise AssertionError("the model was called for a tagged-only batch")
    out = X.run(tmp / "vault", today=TODAY, call=boom)
    assert out["tagged"] == 1 and out["model"] == "skipped"
    (lid, lp), = L.open_loops(L.load())
    assert (lp["who"], lp["next_step"], lp["due"]) == ("Dana", "ask Lee instead", "2026-03-18")
    assert lp["title"] == "Acme — waiting on Dana" and lp["sources"][0]["date"] == "2026-03-16"


def test_prose_entries_go_through_one_validated_model_call(env):
    X, L, tmp = env
    write_log(tmp, 15, ("decision", "Globex", "chase the parcel with the courier only if it is not here by Tue Mar 17"),
              ("ingest", "Finances", "saved a research report"))
    calls = []

    def call(s, u):
        calls.append(u)
        return json.dumps({"ops": [
            {"op": "add", "entry": "E1", "title": "Globex parcel", "kind": "conditional_plan",
             "who": "", "next_step": "call the courier", "due": "2026-03-17", "check_after": "2026-03-17"},
            {"op": "add", "entry": "E9", "title": "Invented", "kind": "waiting_on"},                 # unknown entry
            {"op": "add", "entry": "E2", "title": "Report", "kind": "nonsense"},                     # bad kind
            {"op": "add", "entry": "E2", "title": "Waiting on Zed", "kind": "waiting_on", "who": "Zed"},  # name not in entry
        ]})
    out = X.run(tmp / "vault", today=TODAY, call=call)
    assert len(calls) == 1 and "E1 | 2026-03-15 | decision | Globex" in calls[0]
    assert (out["added"], len(out["rejected"])) == (1, 3)
    assert [lp["title"] for _, lp in L.open_loops(L.load())] == ["Globex parcel"]
    assert X.run(tmp / "vault", today=TODAY, call=lambda s, u: pytest.fail("nothing new: no call"))["new"] == 0


def test_close_needs_hard_evidence(env):
    X, L, tmp = env
    write_log(tmp, 14, ("update", "Acme", "waiting on Dana for the estimate"))
    X.run(tmp / "vault", today=TODAY, call=reply(
        {"op": "add", "entry": "E1", "title": "Acme estimate", "kind": "waiting_on", "who": "Dana"}))
    (lid, _), = L.open_loops(L.load())
    write_log(tmp, 15, ("decision", "Acme", "plan: email Dana on Wednesday, then it is done"),
              ("update", "Acme", "Dana is still checking with the supplier"),
              ("update", "Acme", "estimate received from Dana and accepted"))
    out = X.run(tmp / "vault", today=TODAY, call=reply(
        {"op": "close", "loop": lid, "entry": "E1", "evidence": "then it is done"},          # a decision never closes
        {"op": "close", "loop": lid, "entry": "E2", "evidence": "still checking"},           # nothing finished
        {"op": "close", "loop": lid, "entry": "E3", "evidence": "the estimate arrived"},    # not a verbatim quote
        {"op": "close", "loop": "nope", "entry": "E3", "evidence": "estimate received"}))   # unknown loop
    assert out["closed"] == 0 and len(out["rejected"]) == 4
    assert L.load()["loops"][lid]["status"] == "open"
    write_log(tmp, 16, ("update", "Acme", "Estimate received from Dana, signed and returned"))
    out = X.run(tmp / "vault", today=TODAY, call=reply(
        {"op": "close", "loop": lid, "entry": "E1", "evidence": "estimate received from dana"}))
    lp = L.load()["loops"][lid]
    assert out["closed"] == 1 and lp["status"] == "closed" and "log 2026-03-16 (Acme)" in lp["closed_evidence"]


def test_model_failure_changes_nothing_and_the_entries_are_retried(env):
    X, L, tmp = env
    write_log(tmp, 16, ("update", "Acme", "waiting on Dana for the estimate"))
    for bad in (None, "sorry, no JSON here", '{"ops": "x"}'):
        out = X.run(tmp / "vault", today=TODAY, call=lambda s, u, bad=bad: bad)
        assert out["added"] == 0 and L.open_loops(L.load()) == []
    assert L.load()["seen"] == []                                    # a failed call marks nothing seen
    out = X.run(tmp / "vault", today=TODAY, call=reply(
        {"op": "add", "entry": "E1", "title": "Acme estimate", "kind": "waiting_on", "who": "Dana"}))
    assert out["added"] == 1


def test_a_late_arriving_entry_is_processed_exactly_once(env):
    """Entries can reach the server late through the vault's sync: a day file gains an entry
    AFTER that day was already processed. A timestamp cursor would skip it."""
    X, L, tmp = env
    write_log(tmp, 16, ("update", "Acme", "waiting on Dana"))
    seen_users = []

    def call(s, u):
        seen_users.append(u)
        return '{"ops": []}'
    X.run(tmp / "vault", today=TODAY, call=call)
    write_log(tmp, 13, ("update", "Globex", "waiting on Sam for the parcel"))    # older day, arrives now
    X.run(tmp / "vault", today=TODAY, call=call)
    X.run(tmp / "vault", today=TODAY, call=call)
    assert len(seen_users) == 2
    assert "Globex" in seen_users[1] and "Acme" not in seen_users[1].split("NEW LOG ENTRIES:")[1]


def test_the_per_run_cap_is_announced_and_nothing_is_dropped(env, capsys):
    X, L, tmp = env
    X.MAX_ENTRIES_PER_RUN = 3
    write_log(tmp, 16, *[("update", f"Scope{i}", f"note number {i}") for i in range(7)])
    batches = []

    def call(s, u):
        batches.append(u.split("NEW LOG ENTRIES:")[1].count("\nE"))
        return '{"ops": []}'
    assert X.run(tmp / "vault", today=TODAY, call=call)["left_for_next_run"] == 4
    assert "CAP: 7 new entries, processing 3 now, 4 left" in capsys.readouterr().err
    X.run(tmp / "vault", today=TODAY, call=call); X.run(tmp / "vault", today=TODAY, call=call)
    assert batches == [3, 3, 1] and X.run(tmp / "vault", today=TODAY, call=call)["new"] == 0


def test_seen_trim_drops_the_oldest_not_a_random_slice(env):
    """Hashes are random, so trimming a sorted seen-set would throw away an arbitrary slice.
    The trim must drop the oldest-processed entries."""
    X, L, tmp = env
    X.SEEN_KEEP = 3
    order = []
    for day in range(12, 17):                                   # one entry a day; a 1-day window
        write_log(tmp, day, ("update", f"Scope{day}", f"note {day}"))
        X.run(tmp / "vault", days=1, today=datetime.date(2026, 3, day), call=reply())
        e, = X.done_facts.recent_entries(tmp / "vault", days=1, today=datetime.date(2026, 3, day))
        order.append(X.entry_hash(e))
    assert L.load()["seen"] == order[-3:]


def test_dry_run_writes_nothing(env):
    X, L, tmp = env
    write_log(tmp, 16, ("update", "Acme", "x ⏳ who=Dana; by=2026-03-18; then=ask Lee"))
    out = X.run(tmp / "vault", today=TODAY, dry_run=True, call=reply())
    assert out["tagged"] == 1 and not (tmp / "state" / "loops.json").exists()
    assert not (tmp / "vault" / "00 - Dashboard").exists()


def test_an_op_may_name_a_loop_added_in_the_same_batch_by_its_title(env):
    """An op in the same batch cannot know the new loop's id, so it names it by title."""
    X, L, tmp = env
    write_log(tmp, 15, ("update", "Acme", "measurements email to Dana drafted, not sent yet"),
              ("update", "Acme", "Measurements email sent to Dana (Mar 15)"))
    out = X.run(tmp / "vault", today=TODAY, call=reply(
        {"op": "add", "entry": "E1", "title": "Acme measurements email to Dana", "kind": "my_move", "who": "Dana"},
        {"op": "close", "loop": "Acme measurements email to Dana", "entry": "E2", "evidence": "Measurements email sent to Dana"}))
    assert (out["added"], out["closed"], out["rejected"]) == (1, 1, [])
    assert L.open_loops(L.load()) == []


def test_open_rows_of_the_action_items_table_are_read_too(env):
    """Threads that live only in the THIS WEEK table must reach the list too."""
    X, L, tmp = env
    ai = tmp / "vault" / "00 - Dashboard"
    ai.mkdir(parents=True)
    (ai / "Action Items.md").write_text(
        "## 🔥 THIS WEEK — Mon Mar 16 → Sun Mar 22\n\n| When | What | Note |\n|---|---|---|\n"
        "| **Tue Mar 17** | 📦 **Globex:** ask the courier for a new delivery slot | Mornings only |\n"
        "| **By Wed Mar 18** | 🧾 **Acme quote:** Dana checking with the supplier | Ask Lee instead if there is no answer by Wed |\n"
        "| ✅ **Done Mon Mar 16** | research done | |\n"
        "| ⏳ **Waiting, nothing owed** | Initech · Hooli | |\n"
        "\n## 🗄️ LAST WEEK\n\n| When | What | Note |\n|---|---|---|\n| **Mon Mar 9** | old row | |\n")
    seen_user = []

    def call(s, u):
        seen_user.append(u)
        return json.dumps({"ops": [
            {"op": "add", "entry": "E2", "title": "Acme quote with Dana", "kind": "waiting_on", "who": "Dana",
             "next_step": "Ask Lee instead if there is no answer by Wed", "due": "2026-03-18", "check_after": "2026-03-18"},
            {"op": "add", "entry": "E3", "title": "Initech reply", "kind": "waiting_on", "who": "Initech",
             "next_step": "Nothing owed; await a reply"}]})
    out = X.run(tmp / "vault", today=TODAY, call=call)
    body = seen_user[0].split("NEW LOG ENTRIES:")[1]
    assert body.count("Action Items / THIS WEEK") == 3                     # 3 open rows; ✅ row and last week skipped
    assert "note: Ask Lee instead if there is no answer by Wed" in body and "old row" not in body
    assert out["added"] == 2
    titles = {lp["title"]: lp for _, lp in L.open_loops(L.load())}
    assert titles["Acme quote with Dana"]["due"] == "2026-03-18"
    # unchanged table next day: nothing new, no model call
    assert X.run(tmp / "vault", today=TODAY + datetime.timedelta(days=1),
                 call=lambda s, u: pytest.fail("unchanged rows were re-read"))["new"] == 0
    # a missing file is announced, not fatal
    (ai / "Action Items.md").unlink()
    assert X.action_item_entries(tmp / "vault", set(), TODAY) == []


# ------------------------------------------------------------------ one loop per thread
def test_a_tagged_entry_folds_into_the_open_thread_and_merges_its_twins(env):
    """A later tagged entry moves the thread it is about; it never starts a second loop."""
    X, L, tmp = env
    d = L.load()
    a = L.add(d, title="Globex parcel — email to courier", kind="my_move", next_step="send the email",
              due="2026-03-18", at=T(day=14))
    b = L.add(d, title="Globex parcel status: waiting on courier response", kind="waiting_on", who="Globex",
              next_step="chase on Friday", at=T(day=13))
    other = L.add(d, title="Globex — refund claim", kind="waiting_on", who="Sam", at=T(day=14))
    # the store's own add() folds a same-key title too, so `b` already landed in `a`
    assert b == a and len(d["loops"]) == 2
    d["loops"]["twin"] = dict(d["loops"][a], title="Globex parcel — waiting on courier response", who="Globex",
                              sources=[{"date": "2026-03-13", "scope": "x"}], notes=[], asks=[],
                              updated_at="2026-03-12T12:00-04:00")       # older: the newer loop is the keeper
    d["loops"][a]["asks"] = ["2026-03-15T10:00-04:00"]
    L.save(d)
    write_log(tmp, 16, ("update", "Globex parcel", "delivery pushed a day; nothing in the inbox "
                        "⏳ who=Sam; by=2026-03-19; then=ask for a new delivery slot"))
    out = X.run(tmp / "vault", today=TODAY, call=lambda s, u: pytest.fail("tagged only: no model call"))
    assert out["tagged"] == 1
    d = L.load()
    open_ = dict(L.open_loops(d))
    assert set(open_) == {a, other}                                    # one Globex parcel loop, the other thread untouched
    lp = open_[a]
    assert (lp["kind"], lp["who"], lp["next_step"], lp["due"]) == ("waiting_on", "Sam", "ask for a new delivery slot", "2026-03-19")
    assert lp["title"] == "Globex parcel — email to courier" and lp["asks"] == []
    assert {"date": "2026-03-13", "scope": "x"} in lp["sources"]       # the twin's history moved over
    assert d["loops"]["twin"]["status"] == "closed" and "folded into it" in d["loops"]["twin"]["closed_evidence"]


def test_a_one_word_key_is_not_a_thread_unless_the_person_matches(env):
    X, L, tmp = env
    d = L.load()
    quote = L.add(d, title="Acme — roof quote", kind="waiting_on", who="Dana", next_step="ask Lee instead", at=T(day=14))
    keys = L.add(d, title="Acme — key pickup", kind="my_move", who="Lee", next_step="collect it", at=T(day=14))
    assert quote != keys                                              # same company, different matters
    assert L.find_thread(d, "Acme") == [] and L.find_thread(d, "Acme", "Priya", by_who=True) == []
    assert L.find_thread(d, "Acme", "Dana", by_who=True) == [quote]
    assert L.find_thread(d, "Acme / roof quote") == [quote]
    L.save(d)
    write_log(tmp, 16, ("update", "Acme", "Dana is checking with the supplier ⏳ who=Dana; by=2026-03-20; then=short follow-up"),
              ("update", "Initech / dentist", "asked for an earlier slot in writing ⏳ who=Jo; by=2026-03-21; then=call the front desk"))
    X.run(tmp / "vault", today=TODAY, call=lambda s, u: pytest.fail("no model"))
    d = L.load()
    assert d["loops"][quote]["next_step"] == "short follow-up" and d["loops"][keys]["next_step"] == "collect it"
    new = [lp for lid, lp in L.open_loops(d) if lid not in (quote, keys)]
    assert [lp["title"] for lp in new] == ["Initech / dentist — waiting on Jo"]      # short title, never the whole summary


def test_a_passive_wait_never_overwrites_a_concrete_step_of_the_same_thread(env):
    X, L, tmp = env
    write_log(tmp, 15, ("update", "Action Items / THIS WEEK", "Wed Mar 18 — Globex parcel: send the new address to Sam"),
              ("update", "Action Items / THIS WEEK", "Waiting, nothing owed — Globex parcel, Initech"))
    X.run(tmp / "vault", today=TODAY, call=reply(
        {"op": "add", "entry": "E1", "title": "Globex parcel — new address", "kind": "my_move", "who": "Sam",
         "next_step": "send the new address to Sam", "due": "2026-03-18"},
        {"op": "add", "entry": "E2", "title": "Globex parcel — waiting on a reply", "kind": "waiting_on", "who": "Globex",
         "next_step": "Nothing owed; await a reply"},
        {"op": "add", "entry": "E2", "title": "Initech — refund status", "kind": "waiting_on", "who": "Initech",
         "next_step": "Nothing owed; await a reply"}))
    rows = sorted((lp["title"], lp["next_step"], lp["kind"]) for _, lp in L.open_loops(L.load()))
    assert rows == [("Globex parcel — new address", "send the new address to Sam", "my_move"),
                    ("Initech — refund status", "Nothing owed; await a reply", "waiting_on")]


def test_a_close_must_cite_an_entry_about_that_loop(env):
    """Evidence can be verbatim, finished and recent, and still be about something else."""
    X, L, tmp = env
    d = L.load()
    book = L.add(d, title="Initech — library book", kind="my_move", next_step="return the book", at=T(day=12))
    quote = L.add(d, title="Acme — written quote", kind="waiting_on", who="Dana", at=T(day=12))
    L.save(d)
    write_log(tmp, 15, ("update", "Acme", "written quote received from Dana and signed"))
    out = X.run(tmp / "vault", today=TODAY, call=reply(
        {"op": "close", "loop": book, "entry": "E1", "evidence": "written quote received"},
        {"op": "close", "loop": quote, "entry": "E1", "evidence": "written quote received"}))
    d = L.load()
    assert out["closed"] == 1 and d["loops"][book]["status"] == "open" and d["loops"][quote]["status"] == "closed"
    assert any("does not mention this loop" in r for r in out["rejected"])
