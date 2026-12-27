"""No network, no keys: every outside call is replaced."""
import datetime as dt
import json
import sys
from email.message import EmailMessage
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_brief as A  # noqa: E402

NOW = dt.datetime(2030, 3, 5, 7, 0).astimezone()
ENV = {"ANTHROPIC_API_KEY": "k", "IMAP_USER": "u", "IMAP_PASSWORD": "p",
       "TELEGRAM_BOT_TOKEN": "TOKEN-IN-URL", "TELEGRAM_CHAT_ID": "1"}


def _raw(subject="Hi", body="Hello", html=None):
    m = EmailMessage()
    m["From"], m["Subject"] = "Ann <ann@example.com>", subject
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    return m.as_bytes()


class FakeBox:
    """An IMAP server holding [(arrived, raw)], oldest first."""
    mail: list = []
    calls: list = []

    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def login(self, *a): return "OK", []

    def select(self, box, readonly=False):
        FakeBox.calls.append(("select", readonly))
        return "OK", []

    def uid(self, cmd, *args):
        FakeBox.calls.append((cmd, args))
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(i).encode() for i in range(len(self.mail)))]
        when, raw = self.mail[int(args[0])]
        if "INTERNALDATE" in args[1]:
            stamp = A.imaplib.Time2Internaldate(when)
            return "OK", [f"1 (UID {int(args[0])} INTERNALDATE {stamp})".encode()]
        return "OK", [(b"1 (BODY[]", raw), b")"]


@pytest.fixture
def box(monkeypatch):
    FakeBox.mail, FakeBox.calls = [], []
    monkeypatch.setattr(A.imaplib, "IMAP4_SSL", FakeBox)
    return FakeBox


@pytest.fixture
def run(monkeypatch):
    """main() with a fake inbox, model, voice and Telegram. Returns what was sent."""
    sent = []
    monkeypatch.setattr(A, "load_env", lambda p: dict(ENV))
    monkeypatch.setattr(A, "read_inbox", lambda *a: ([{"subject": "x"}], 0))
    monkeypatch.setattr(A, "read_news", lambda *a: ([], []))
    monkeypatch.setattr(A, "write_script", lambda *a: "Good morning.")
    monkeypatch.setattr(A, "speak", lambda text, out, voice: out.write_bytes(b"mp3"))
    monkeypatch.setattr(A, "send_audio", lambda env, mp3, title: sent.append(("audio", mp3.read_bytes())))
    monkeypatch.setattr(A, "send_text", lambda env, text: sent.append(("text", text)))
    return sent


def _boom(msg):
    def f(*a, **k):
        raise A.BriefError(msg)
    return f


def test_only_mail_inside_the_window_is_read_newest_first(box):
    box.mail = [(NOW - dt.timedelta(hours=h), _raw(f"{h}h ago")) for h in (30, 20, 2)]
    emails, left_out = A.read_inbox(ENV, NOW, 24)
    assert [e["subject"] for e in emails] == ["2h ago", "20h ago"] and left_out == 0


def test_the_inbox_is_opened_read_only_and_nothing_is_marked_read(box):
    box.mail = [(NOW - dt.timedelta(hours=1), _raw())]
    A.read_inbox(ENV, NOW, 24)
    assert ("select", True) in box.calls
    fetches = [args[1] for cmd, args in box.calls if cmd == "FETCH" and "BODY" in args[1]]
    assert fetches and all("BODY.PEEK" in f for f in fetches)


def test_mail_over_the_cap_is_counted_not_hidden(box, monkeypatch):
    monkeypatch.setattr(A, "MAX_EMAILS", 2)
    box.mail = [(NOW - dt.timedelta(hours=h), _raw(str(h))) for h in (5, 4, 3, 2, 1)]
    emails, left_out = A.read_inbox(ENV, NOW, 24)
    assert [e["subject"] for e in emails] == ["1", "2"] and left_out == 3


def test_bodies_lose_quoted_replies_links_and_styles():
    reply = "Yes, two works.\n\nOn Mon, Mar 4, 2030 at 9:00 AM Ann wrote:\n> old text\n"
    assert A.plain_text(reply, False) == "Yes, two works."
    assert A.plain_text("<head><style>p{}</style></head><p>Hi &amp; bye https://example.com/x</p>", True) == "Hi & bye [link]"


def test_a_model_reply_that_was_cut_off_is_an_error(monkeypatch):
    monkeypatch.setattr(A, "_post", lambda *a, **k: {"stop_reason": "max_tokens", "content": [{"type": "text", "text": "Good mor"}]})
    with pytest.raises(A.BriefError, match="stopped early"):
        A.write_script(ENV, [{}], 0, NOW)


def test_thinking_blocks_are_never_spoken(monkeypatch):
    monkeypatch.setattr(A, "_post", lambda *a, **k: {"stop_reason": "end_turn", "content": [
        {"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "Good morning."}]})
    assert A.write_script(ENV, [{}], 0, NOW) == "Good morning."


def test_a_good_run_sends_audio_once(run):
    assert A.main([]) == 0 and run == [("audio", b"mp3")]


def test_no_voice_means_the_brief_goes_out_as_text(run, monkeypatch):
    monkeypatch.setattr(A, "speak", _boom("speech: down"))
    assert A.main([]) == 0 and run == [("text", "Good morning.")]


@pytest.mark.parametrize("step", ["read_inbox", "write_script"])
def test_a_failed_step_is_reported_and_never_looks_like_an_empty_inbox(run, monkeypatch, step):
    monkeypatch.setattr(A, step, _boom("it broke"))
    assert A.main([]) == 1 and run == [("text", "No brief this morning. it broke")]


def test_an_empty_inbox_makes_no_model_call(run, monkeypatch):
    monkeypatch.setattr(A, "read_inbox", lambda *a: ([], 0))
    monkeypatch.setattr(A, "write_script", _boom("should not be called"))
    assert A.main([]) == 0 and run[0][0] == "audio"


def test_dry_run_sends_nothing(run, monkeypatch, tmp_path):
    monkeypatch.setattr(A, "HERE", tmp_path)
    assert A.main(["--dry-run"]) == 0
    assert run == [] and (tmp_path / "brief.txt").read_text() == "Good morning.\n"


def test_a_stopped_recording_keeps_the_text(run, monkeypatch, tmp_path):
    def stopped(*a):
        raise KeyboardInterrupt
    monkeypatch.setattr(A, "HERE", tmp_path)
    monkeypatch.setattr(A, "speak", stopped)
    with pytest.raises(KeyboardInterrupt):
        A.main(["--dry-run"])
    assert (tmp_path / "brief.txt").read_text() == "Good morning.\n"


def test_the_bot_token_never_reaches_an_error_message(monkeypatch):
    def refuse(url, *a, **k):
        raise A.urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
    monkeypatch.setattr(A, "_post", refuse)
    with pytest.raises(A.BriefError) as e:
        A.send_text(ENV, "hi")
    assert "TOKEN-IN-URL" not in str(e.value) and e.value.__suppress_context__


def test_long_text_is_split_not_cut(monkeypatch):
    got = []
    monkeypatch.setattr(A, "_telegram", lambda env, m, data, ct: got.append(json.loads(data)["text"]))
    A.send_text(ENV, "a" * 9000)
    assert "".join(got) == "a" * 9000 and all(len(t) <= 4096 for t in got)


# ---- things that used to be able to stop the whole brief

def test_one_malformed_email_does_not_stop_the_rest(box):
    box.mail = [(NOW - dt.timedelta(hours=2), b'From: "\r\nSubject: x\r\n\r\nhi'),
                (NOW - dt.timedelta(hours=1), _raw("fine"))]
    emails, _ = A.read_inbox(ENV, NOW, 24)
    assert [e["subject"] for e in emails] == ["fine", "[an email that could not be read]"]


def test_an_unexpected_error_still_reaches_the_owner(run, monkeypatch):
    def bug(*a):
        raise KeyError("secret detail")
    monkeypatch.setattr(A, "read_inbox", bug)
    assert A.main([]) == 1 and run == [("text", "No brief this morning. unexpected KeyError")]


@pytest.mark.parametrize("error", [A.http.client.IncompleteRead(b""), json.JSONDecodeError("x", "", 0), TimeoutError()])
def test_a_cut_off_model_reply_is_a_brief_error(monkeypatch, error):
    def broken(*a, **k):
        raise error
    monkeypatch.setattr(A, "_post", broken)
    with pytest.raises(A.BriefError, match="model"):
        A.write_script(ENV, [{}], 0, NOW)


def test_settings_left_blank_mean_the_default(monkeypatch):
    seen = {}
    def post(url, data, headers, timeout):
        seen.update(json.loads(data))
        return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]}
    monkeypatch.setattr(A, "_post", post)
    A.write_script({**ENV, "BRIEF_MINUTES": "", "BRIEF_MODEL": ""}, [{}], 0, NOW)
    assert seen["model"] == "claude-sonnet-5-6" and "about 1000 words" in seen["system"]


def test_html_without_a_closing_head_tag_keeps_its_body():
    assert A.plain_text("<html><head><title>T</title><body><p>Hello</p></body></html>", True) == "Hello"


def test_mondays_brief_covers_the_weekend(run, monkeypatch):
    monday = dt.datetime(2030, 3, 4, 7, 0).astimezone()
    assert monday.weekday() == 0 and A.default_hours(monday) == 72
    assert A.default_hours(monday + dt.timedelta(days=1)) == 24


def test_all_missing_settings_are_listed_at_once(monkeypatch):
    monkeypatch.setattr(A, "load_env", lambda p: {})
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY, IMAP_USER, IMAP_PASSWORD, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID"):
        A.main([])


# ---- speech

LONG = "One sentence that is about sixty characters long, give or take. " * 40


@pytest.fixture
def voice(monkeypatch):
    """A fake voice service. `fail(piece, voice, attempt)` decides which requests break."""
    calls = []
    monkeypatch.setattr(A, "RETRY_PAUSE", 0)

    def use(fail):
        async def say(text, v):
            n = sum(c == (text, v) for c in calls) + 1
            calls.append((text, v))
            if fail(text, v, n):
                raise ConnectionError("dropped")
            return f"[{v}:{text}]".encode()
        monkeypatch.setattr(A, "_say", say)
        return calls
    return use


def test_the_script_is_cut_at_sentences_and_nothing_is_lost():
    pieces = A._pieces(LONG)
    assert " ".join(pieces) == LONG.strip()
    assert len(pieces) > 3 and all(len(p) <= 601 and p.endswith(".") for p in pieces)


def test_a_dropped_piece_is_tried_again_and_the_order_is_kept(voice, tmp_path):
    text = "First. " + LONG + "Last."
    voice(lambda t, v, n: n < 3 and t.startswith("First"))
    A.speak(text, tmp_path / "a.mp3", "main")
    assert (tmp_path / "a.mp3").read_text() == "".join(f"[main:{p}]" for p in A._pieces(text))


def test_a_voice_that_keeps_failing_is_replaced_for_the_whole_brief(voice, tmp_path):
    voice(lambda t, v, n: v == "main" and t.endswith("Last."))
    A.speak(LONG + "Last.", tmp_path / "a.mp3", "main")
    assert "main:" not in (tmp_path / "a.mp3").read_text()


def test_when_every_voice_fails_it_gives_up_without_leaving_a_file(voice, tmp_path):
    calls = voice(lambda *a: True)
    with pytest.raises(A.BriefError, match="speech"):
        A.speak("Hello.", tmp_path / "a.mp3", "main")
    assert len(calls) == 2 * A.SPEECH_TRIES and not (tmp_path / "a.mp3").exists()


# ---- news

RSS = b"""<rss><channel><title>City News</title>
<item><title>New &amp;amp; fresh</title><description>&lt;p&gt;Body&lt;/p&gt;</description><pubDate>Tue, 05 Mar 2030 06:00:00 GMT</pubDate></item>
<item><title>Last month</title><pubDate>Tue, 05 Feb 2030 06:00:00 GMT</pubDate></item>
<item><title>No date</title></item></channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Tech</title>
<entry><title>Release</title><summary>Out now</summary><updated>2030-03-05T06:00:00Z</updated></entry></feed>"""
SINCE = dt.datetime(2030, 3, 4, 12, 0, tzinfo=dt.timezone.utc)


def test_rss_and_atom_keep_only_recent_dated_items():
    assert A.parse_feed(RSS, SINCE) == ("City News", [{"title": "New & fresh", "summary": "Body"}])
    assert A.parse_feed(ATOM, SINCE) == ("Tech", [{"title": "Release", "summary": "Out now"}])


def test_a_page_that_is_not_a_feed_is_an_error_not_an_empty_feed():
    with pytest.raises(ValueError):
        A.parse_feed(b"<html><body>hi</body></html>", SINCE)


def test_a_broken_feed_is_named_and_the_others_still_work(monkeypatch):
    def fetch(req, timeout):
        if "bad" in req.full_url:
            raise A.urllib.error.URLError("down")
        return _Page(ATOM)
    monkeypatch.setattr(A.urllib.request, "urlopen", fetch)
    news, failed = A.read_news({"NEWS_FEEDS": "https://bad.example.com/rss https://ok.example.com/atom"}, SINCE, 1)
    assert [n["source"] for n in news] == ["Tech"] and failed == ["bad.example.com"]


class _Page:
    def __init__(self, body): self.body = body
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n): return self.body[:n]


def test_news_alone_is_enough_for_a_brief(run, monkeypatch):
    monkeypatch.setattr(A, "read_inbox", lambda *a: ([], 0))
    monkeypatch.setattr(A, "read_news", lambda *a: ([{"source": "s", "items": [{}]}], []))
    assert A.main([]) == 0 and run == [("audio", b"mp3")]


def test_the_sample_has_everything_the_real_thing_passes_on():
    emails, news = A.load_sample(NOW)
    assert all(set(e) == {"from", "subject", "received", "body"} for e in emails)
    assert all(NOW - dt.timedelta(hours=24) <= dt.datetime.fromisoformat(e["received"]) <= NOW for e in emails)
    assert set(news[0]) == {"source", "items"} and set(news[0]["items"][0]) == {"title", "summary"}
