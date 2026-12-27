#!/usr/bin/env python3
"""
email_triage.py — the morning inbox read.

Finds the few messages that need the user (someone waiting on a reply, a deadline, a bill,
important admin, a delivery problem) and writes them up for the daily note and the morning
brief.

SHAPE: hybrid, deliberately. The mechanical half is code (fetch since the last run, drop
known noise, remember which message ids were already read) because none of that needs
judgment. The judgment half is ONE model call that gets the candidate mail, the user's own
sent mail and recent vault-log lines, so it can tell an open step from one already done.

  fetch -> prefilter -> [ one model call ] -> email_triage.json + .md -> daily note, brief

SAFETY: read-only. It never sends, replies, archives or labels. A failure is written into
both output files as a failure, so the readers never mistake it for an empty inbox.

  email_triage.py [--days 2] [--query "<gmail query>"] [--max N] [--state FILE [--enrich N]]
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERMES = Path.home() / ".hermes"
STATE = HERMES / "health" / "email_triage_state.json"
OUT_JSON = HERMES / "health" / "email_triage.json"
OUT_MD = HERMES / "health" / "email_triage.md"
GOOGLE_API = HERMES / "skills" / "productivity" / "google-workspace" / "scripts" / "google_api.py"
VENV_PY = HERMES / "hermes-agent" / "venv" / "bin" / "python"

VAULT = Path(os.environ.get("HERMES_VAULT", "/home/hermes/vault"))
PROMPT_VERSION = "triage-v3"
SENT_DAYS = 4            # days of the user's sent mail considered when deciding if a step is done
MAX_SENT = 80            # cap on sent messages read (announced when hit)
DONE_DAYS = 4            # vault-log days given to the model as evidence
DONE_CHARS = 16_000      # size budget for those lines

# Every cap is reported when it is hit, never passed over in silence.
MAX_FETCH = 100          # candidates considered per run
MAX_ENRICH = 25          # full bodies fetched per run (see enrich_bodies)
BODY_CHARS = 1100        # enough for the point of a normal email
SEEN_CAP = 4000          # message ids kept in state


# ── noise prefilter ───────────────────────────────────────────────────────────
# Cheap, mechanical, and conservative. Anything dropped here is never seen by the model, so
# only drop what is unambiguously machine chatter. When in doubt it goes to the model.
# These are examples: edit both lists for your own inbox.
NOISE_SENDERS = re.compile(
    r"(noreply-accounts@google\.com|no-reply@accounts\.google\.com|googleplay-noreply@"
    r"|googledevelopers-noreply@|@substack\.com|@medium\.com|@linkedin\.com|@github\.com"
    r"|calendar-notification@)", re.I)
NOISE_SUBJECTS = re.compile(
    r"^(your receipt|receipt from|new sign-in|verify your email|password reset|welcome to)", re.I)

# Gmail's search snippet is about 200 characters, which often stops before the sentence that
# matters. Mail from a person, or whose subject suggests a step or a date, is read in full.
AUTOMATED_SENDER = re.compile(
    r"(no[-_.]?reply|do[-_.]?not[-_.]?reply|notif|newsletter|digest|news@|marketing|mailer|updates?@|promo|offers@)", re.I)
READ_IN_FULL = re.compile(
    r"(action (needed|required)|deadline|\bdue\b|overdue|expir|renew|appointment|reschedul|confirm|\bsign"
    r"|\bforms?\b|documents?|application|request|decision|next steps|invoice|\bbill\b|payment|statement"
    r"|\btax|deliver|shipment|refund|reminder|^re:)", re.I)


def log(msg: str) -> None:
    print(f"[triage] {msg}", file=sys.stderr)


def _gapi(*args: str, timeout: int = 90) -> str:
    py = str(VENV_PY) if VENV_PY.exists() else sys.executable
    proc = subprocess.run([py, str(GOOGLE_API), *args], capture_output=True,
                          text=True, timeout=timeout, input="")
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        if "has not been used" in err or "SERVICE_DISABLED" in err:
            raise RuntimeError(
                "Gmail API not enabled in the Google Cloud project. Enable it at "
                "console.cloud.google.com, then re-run.")
        raise RuntimeError(f"google_api.py {' '.join(args)} failed: {err[:300]}")
    return proc.stdout


def _load_state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:  # noqa: BLE001
        return {"seen": [], "last_run": None}


def _save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    state["seen"] = state["seen"][-SEEN_CAP:]
    STATE.write_text(json.dumps(state, indent=1))


# ── fetch ─────────────────────────────────────────────────────────────────────
def _parse_search(raw: str) -> list[dict]:
    """google_api.py prints the literal "No messages found." (exit 0) for an empty result.
    That is an answer, not an error."""
    t = (raw or "").strip()
    if not t or t.lower().startswith("no messages found"):
        return []
    try:
        msgs = json.loads(t)
    except json.JSONDecodeError:
        raise RuntimeError(f"gmail search returned non-JSON: {t[:250]}")
    if isinstance(msgs, dict):
        msgs = msgs.get("messages") or msgs.get("results") or []
    return msgs if isinstance(msgs, list) else []


def fetch_candidates(days: int, seen: set[str], query: str | None = None,
                     cap: int | None = None) -> list[dict]:
    """Recent mail, minus obvious machine noise, minus anything already reported."""
    q = query or f"newer_than:{days}d -in:sent -in:draft"
    msgs = _parse_search(_gapi("gmail", "search", q, "--max", str(cap or MAX_FETCH), timeout=180))

    out, skipped = [], 0
    for m in msgs:
        mid = str(m.get("id") or m.get("messageId") or "")
        sender = str(m.get("from") or m.get("sender") or "")
        subject = str(m.get("subject") or "")
        if not mid or mid in seen:
            continue
        if NOISE_SENDERS.search(sender) or NOISE_SUBJECTS.search(subject.strip()):
            skipped += 1
            seen.add(mid)          # noise is decided once, never re-litigated
            continue
        body = str(m.get("snippet") or m.get("body") or m.get("plaintext_body") or "")
        out.append({"id": mid, "from": sender, "subject": subject,
                    "date": str(m.get("date") or ""), "body": body[:BODY_CHARS],
                    "thread": str(m.get("threadId") or m.get("thread_id") or ""),
                    "full": False})
    limit = cap or MAX_FETCH
    if len(msgs) >= limit:
        log(f"⚠️  AT CAP ({limit}) — the window returned at least as many messages as "
            f"we asked for, so older mail in it was NOT seen. Raise --max.")
    log(f"{len(msgs)} fetched, {skipped} filtered as noise, {len(out)} to classify")
    return out


def enrich_bodies(cands: list[dict]) -> None:
    """Replace the snippet with the real body for the mail most likely to matter.

    Targeted rather than blanket: fetching every candidate would spend most of the calls and
    tokens on newsletters."""
    wanted = [c for c in cands
              if READ_IN_FULL.search(c["subject"]) or not AUTOMATED_SENDER.search(c["from"])]
    targets = wanted[:MAX_ENRICH]
    if len(wanted) > len(targets):
        log(f"⚠️  AT CAP ({MAX_ENRICH}) — {len(wanted) - len(targets)} message(s) judged on their snippet only")
    ok = 0
    for c in targets:
        try:
            raw = _gapi("gmail", "get", c["id"], timeout=45)
            msg = json.loads(raw)
            if isinstance(msg, list) and msg:
                msg = msg[0]
            text = (msg.get("plaintext_body") or msg.get("body")
                    or msg.get("text") or msg.get("snippet") or "")
            text = re.sub(r"https?://\S{40,}", "[link]", str(text))   # strip tracking URLs
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            if text:
                c["body"] = text[:BODY_CHARS]
                c["full"] = True
                ok += 1
        except Exception as e:  # noqa: BLE001 - snippet is a fine fallback
            log(f"body fetch failed for {c['id']}: {type(e).__name__}")
    log(f"read {ok}/{len(targets)} selected emails in full")


def fetch_sent(days: int = SENT_DAYS) -> tuple[list[dict], str]:
    """The user's own recent sent mail (metadata only): the cheapest proof of a reply.

    FAIL-SOFT by design: any problem returns ([], "unavailable: …") and the prompt says so,
    because "could not read sent mail" must never be read as "no reply was sent"."""
    try:
        raw = _gapi("gmail", "search", f"newer_than:{days}d in:sent", "--max", str(MAX_SENT), timeout=90)
        msgs = _parse_search(raw)
    except Exception as e:  # noqa: BLE001
        log(f"⚠️  sent mail UNAVAILABLE ({type(e).__name__}: {str(e)[:120]}) — done-checks rely on the log only")
        return [], f"unavailable: {type(e).__name__}"
    if len(msgs) >= MAX_SENT:
        log(f"⚠️  AT CAP ({MAX_SENT}) sent messages — older sent mail in the window was NOT seen")
    out = [{"to": str(m.get("to") or ""), "subject": str(m.get("subject") or ""),
            "date": str(m.get("date") or ""),
            "thread": str(m.get("threadId") or m.get("thread_id") or "")} for m in msgs]
    log(f"sent mail: {len(out)} message(s) in the last {days} days")
    return out, "ok"


def done_evidence() -> tuple[list[str], str, int]:
    """Vault-log lines (scripts/vault/done_facts.py). Fail-soft like fetch_sent."""
    try:
        here = Path(__file__).resolve().parent
        for cand in (here.parent / "vault", HERMES / "scripts" / "vault"):
            if (cand / "done_facts.py").is_file() and str(cand) not in sys.path:
                sys.path.insert(0, str(cand))
        import done_facts  # noqa: PLC0415
        lines, omitted = done_facts.done_lines(VAULT, DONE_DAYS, max_total=DONE_CHARS)
        if omitted:
            log(f"done list: {len(lines)} lines kept, {omitted} lower-priority lines omitted for size")
        return lines, ("ok" if lines else "empty"), omitted
    except Exception as e:  # noqa: BLE001
        log(f"⚠️  vault log UNAVAILABLE for done-checks ({type(e).__name__}: {str(e)[:120]})")
        return [], f"unavailable: {type(e).__name__}", 0


# ── the model call ────────────────────────────────────────────────────────────
SYSTEM = """You triage the user's inbox each morning for their personal assistant.

What matters most: mail from a real person waiting on a reply, real deadlines, bills, and
important admin (banking, tax, school, employers, landlords, government offices). A delivery
matters when something needs doing about it.

Find what the user ACTUALLY needs to know and say it plainly. It will be read in thirty
seconds at the start of the day, inside the user's own daily note, so address them as "you":
"Your lease renewal needs a signature", never "the user's lease" and never their name.

Return ONLY a JSON object, no prose and no code fence:

{"items": [
  {"id": "<message id, verbatim>",
   "category": "needs-reply" | "time-sensitive" | "bill" | "admin" | "delivery" | "worth-knowing",
   "company": "<the company or organisation it is from, or empty>",
   "summary": "<one sentence, plain, factual, no hype>",
   "calendar": {            // OMIT ENTIRELY unless the email fixes a real date/time
     "title": "<short calendar title>",
     "start": "<YYYY-MM-DDTHH:MM local, or YYYY-MM-DD for all-day>",
     "end":   "<same format, or omit for a 1h default>",
     "location": "<if the email states one>",
     "certainty": "stated" | "derived",
     "why": "<the exact phrase in the email that fixes the date>"
   },
   "action": "<what the user should do, or empty if nothing — see DONE CHECK>",
   "done_evidence": "<only when the step is already done: the sent email or log line that shows it, else omit>",
   "urgency": "high" | "normal" | "low"}
]}

RULES
- Omit anything that is not genuinely useful. An empty list is a correct and common answer.
- "needs-reply": a real human wrote to the user and is waiting. Never a no-reply address,
  never a newsletter, never an automated confirmation.
- "time-sensitive": a real deadline or expiry in the next few days.
- "bill": money is owed, a payment failed, or an amount looks wrong. A receipt for something
  already paid is not a bill; skip it.
- "admin": paperwork, an account or an official matter that needs the user or changes
  something for them, including a decision on something they applied for.
- "delivery": only when it needs action (a pickup, a customs form, a failed delivery) or
  arrives today. Routine shipping updates are noise.
- "worth-knowing": genuinely notable, rare. Do not pad with newsletters.
- urgency "high" ONLY for something that breaks if ignored today.
- A confirmation that something was received is NOT an update. Skip it.
- Never invent a company, a name, an amount or a date that is not in the email.
- 📅 CALENDAR. Add a `calendar` block ONLY when the email pins down a real date the user
  would want blocked out: an appointment, a booking, a flight, a hard cutoff. Set certainty
  "stated" when the email gives the date outright ("Wednesday, September 9 at 9:00 a.m."),
  and "derived" when you had to compute it ("within 5 days" → count from the email's date,
  and say so in `why`). Nothing is ever added automatically: these are PROPOSALS the user
  confirms. Omit the block for marketing ("sale ends Sunday") and newsletters.
- Write like a person, not a press release. No emoji, no exclamation marks.
- If two emails contradict each other, say so rather than reporting both flatly.
- ✅ DONE CHECK — do this before giving any item an `action`. You also get the USER'S SENT
  MAIL from the last few days and VAULT LOG lines (the user's own record of what happened).
  Log lines are tagged: [DONE?] = a record that something happened (look for ✅ / SENT /
  SUBMITTED / PAID / BOOKED / CONFIRMED); [PLAN] = a plan or decision — NEVER evidence that a
  step was done, even if it lists that step; [NOTE] = context only.
  * A SENT email counts only if it is in the SAME thread (match the Thread id) or to the
    same person, AND it is dated AFTER the email you are triaging — an older message in a
    long thread is not a reply to a new question.
  * Set `action` to "" and fill `done_evidence` ONLY when a sent email or a [DONE?] line
    shows THE SAME STEP for THE SAME company/thread already happened (e.g. "submit the
    claim form" + a log line "claim form SUBMITTED"). A different step with the same company
    does NOT count: "appointment BOOKED" does not complete "bring the signed form".
  * When `done_evidence` is set, write the summary as information ("you already
    submitted…"), never as an instruction.
  * A [PLAN] line never proves a step was DONE. But a recorded decision NOT to do it
    ("skip", "not doing", "declined") does remove the action — then say in
    `done_evidence` that the user decided to skip it, quoting the line. A plan TO do
    something leaves the action in place.
  * Never drop an item or change its category because it is done — the user still needs to
    know the email arrived.
  * If sent mail or the log is marked UNAVAILABLE, do not infer anything from its absence."""


def _llm():
    """The shared, spend-guarded model client (scripts/assistant/llm.py)."""
    here = Path(__file__).resolve().parent
    for cand in (here.parent / "assistant", HERMES / "scripts" / "assistant"):
        if (cand / "llm.py").is_file():
            if str(cand) not in sys.path:
                sys.path.insert(0, str(cand))
            break
    import llm  # noqa: PLC0415
    return llm


def classify(cands: list[dict], sent: list[dict] | None = None, sent_status: str = "not fetched",
             done: list[str] | None = None, done_status: str = "not fetched",
             done_omitted: int = 0, call=None) -> dict:
    """The one model call. `call(system, user)` is injectable for tests. Raises when there is
    no usable reply; the reason is in the log."""
    mail = "\n\n".join(
        f"[id: {c['id']}]\nFrom: {c['from']}\nDate: {c['date']}\nThread: {c.get('thread') or '?'}\n"
        f"Subject: {c['subject']}\n{c['body']}"
        for c in cands)
    sent_lines = "\n".join(f"- {m['date']} | to {m['to']} | {m['subject']} | thread {m['thread']}"
                           for m in (sent or [])) or f"(none — status: {sent_status})"
    if sent_status != "ok":
        sent_lines = f"UNAVAILABLE ({sent_status}) — do not infer anything from its absence"
    log_lines = "\n".join(done or []) or f"(none — status: {done_status})"
    if done_status.startswith("unavailable"):
        log_lines = f"UNAVAILABLE ({done_status}) — do not infer anything from its absence"
    user = (f"=== THE USER'S SENT MAIL, last {SENT_DAYS} days ===\n{sent_lines}\n\n"
            f"=== VAULT LOG, last {DONE_DAYS} days (newest first; [DONE?] / [PLAN] / [NOTE]) ===\n{log_lines}\n"
            + (f"({done_omitted} lower-priority lines omitted for size — absence from this list proves nothing)\n"
               if done_omitted else "") + "\n"
            f"=== {len(cands)} new emails ===\n\n{mail}")
    if call is None:
        llm = _llm()
        call = lambda s, u: llm.call(s, u, purpose="email-triage", model=llm.SONNET,  # noqa: E731
                                     max_tokens=4000, timeout=180, temperature=0)
    text = call(SYSTEM, user)
    if not text:
        raise RuntimeError("no usable model reply (refused by the spend guard, cut off, or failed; see the log)")

    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise RuntimeError("model returned non-JSON")
        return json.loads(m.group(0))


# ── deterministic done-checks (hard facts only) ──────────────────────────────────
def _when(raw: str):
    try:
        from email.utils import parsedate_to_datetime
        d = parsedate_to_datetime(raw)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


# A later reply in the thread proves a reply-shaped action, not "complete the form".
REPLY_ACTION = re.compile(r"^\s*(reply|respond|answer|write back|get back|follow up|email (him|her|them) back)", re.I)


def reconcile(items: list[dict], cands: list[dict], sent: list[dict]) -> int:
    """Clear `action` only where a HARD fact proves the step is done: the user sent a message
    in the SAME Gmail thread after the mail arrived. Everything else is left to the model.
    Items are never removed or re-categorised. Returns how many actions were cleared."""
    by_id = {c["id"]: c for c in cands}
    replies: dict[str, list] = {}
    for m in sent or []:
        if m.get("thread"):
            replies.setdefault(m["thread"], []).append(_when(m.get("date", "")))
    n = 0
    for it in items:
        c = by_id.get(it.get("id"), {})
        got = _when(c.get("date", ""))
        if not it.get("action") or it.get("category") != "needs-reply" or not c.get("thread") or not got:
            continue
        later = [w for w in replies.get(c["thread"], []) if w and w > got]
        if not later:
            continue
        said = f"you replied in this thread on {max(later):%a %b %-d}"
        if REPLY_ACTION.match(it["action"]):
            it["action"] = ""
            it["done_evidence"] = said
            n += 1
        else:                       # a reply does not prove a non-reply step: keep it, add the fact
            it["note"] = f"{said}; this step may still be open"
    if n:
        log(f"done-check: cleared {n} action(s) on hard evidence")
    return n


# ── rendering ─────────────────────────────────────────────────────────────────
ORDER = {"high": 0, "normal": 1, "low": 2}
LABEL = {"needs-reply": "Needs a reply", "time-sensitive": "Time-sensitive", "bill": "Bill",
         "admin": "Admin", "delivery": "Delivery", "worth-knowing": "Worth knowing"}


def render(items: list[dict]) -> str:
    if not items:
        return "## 📬 Inbox\n\nNothing needing attention.\n"
    items = sorted(items, key=lambda i: (ORDER.get(i.get("urgency", "normal"), 1),
                                         i.get("category", "")))
    out = ["## 📬 Inbox", ""]
    for it in items:
        tag = LABEL.get(it.get("category", ""), "Note")
        co = it.get("company") or ""
        head = f"**{tag}{' — ' + co if co else ''}**"
        if it.get("urgency") == "high":
            head = "🔴 " + head
        out.append(f"- {head} {it.get('summary','').strip()}")
        if it.get("action"):
            out.append(f"    - ▶️ {it['action'].strip()}")
            if it.get("note"):
                out.append(f"    - ℹ️ {it['note']}")
        elif it.get("done_evidence"):
            out.append(f"    - ✅ already handled: {str(it['done_evidence']).strip()}")
        cal = it.get("calendar") or {}
        if cal.get("title") and cal.get("start"):
            mark = "" if cal.get("certainty") == "stated" else " *(date derived — check it)*"
            out.append(f"    - 📅 calendar? **{cal['title']}** — {cal['start']}"
                       f"{' @ ' + cal['location'] if cal.get('location') else ''}{mark}")
    out.append("")
    return "\n".join(out)


def _arg(name: str, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main() -> int:
    global STATE, OUT_JSON, OUT_MD, MAX_ENRICH
    days = int(_arg("--days", 2))
    query = _arg("--query")            # backfill: an explicit Gmail query
    cap = int(_arg("--max", MAX_FETCH))
    # A backfill must not poison the daily dedup state, or the next morning would go
    # blind on everything the sweep happened to touch.
    if _arg("--state"):
        STATE = Path(_arg("--state"))
        OUT_JSON = STATE.with_suffix(".out.json")
        OUT_MD = STATE.with_suffix(".out.md")
        MAX_ENRICH = int(_arg("--enrich", 40))
    state = _load_state()
    seen_before = list(state.get("seen", []))
    seen = set(seen_before)
    try:
        cands = fetch_candidates(days, seen, query, cap)
        items = []
        sent_status = done_status = "not fetched"
        if cands:
            enrich_bodies(cands)
            sent, sent_status = fetch_sent()
            done, done_status, done_omitted = done_evidence()
            items = (classify(cands, sent, sent_status, done, done_status, done_omitted)
                     or {}).get("items", []) or []
            valid = {c["id"] for c in cands}
            items = [i for i in items if i.get("id") in valid]   # no invented ids
            reconcile(items, cands, sent)
            for c in cands:
                seen.add(c["id"])
        md = render(items)
        OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
        OUT_JSON.write_text(json.dumps(
            {"generated_at": datetime.now(timezone.utc).isoformat(),
             "prompt_version": PROMPT_VERSION, "considered": len(cands),
             "sent_mail": sent_status, "vault_log": done_status,
             "items": items}, indent=1))
        OUT_MD.write_text(md)
        # Oldest first, this run's ids last: _save_state keeps the END of the list, so the trim
        # drops the oldest ids. (Sorting the whole list would drop an arbitrary slice.)
        state["seen"] = seen_before + sorted(seen - set(seen_before))
        state["last_run"] = datetime.now(timezone.utc).isoformat()
        _save_state(state)
        log(f"{len(items)} item(s) surfaced -> {OUT_MD}")
        print(md)
        return 0
    except Exception as e:  # noqa: BLE001
        # A bad morning must cost an empty section, never a crashed cron.
        log(f"FAILED: {type(e).__name__}: {e}")
        try:
            hint = ""
            if "not enabled" in str(e) or "SERVICE_DISABLED" in str(e):
                hint = ("\n\nThe Gmail API is off in your Google Cloud project. Enable it at\n"
                        "https://console.cloud.google.com/apis/library/gmail.googleapis.com")
            OUT_MD.write_text(f"## 📬 Inbox\n\n⚠️ Inbox scan failed: {type(e).__name__}. "
                              f"The inbox was not read this morning.{hint}\n")
            # Rewrite the JSON too, so readers never serve an older run's items as today's.
            OUT_JSON.write_text(json.dumps(
                {"generated_at": datetime.now(timezone.utc).isoformat(),
                 "prompt_version": PROMPT_VERSION, "failed": f"{type(e).__name__}: {str(e)[:200]}",
                 "items": []}, indent=1))
        except Exception:  # noqa: BLE001
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
