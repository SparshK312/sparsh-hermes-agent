#!/usr/bin/env python3
"""
log_append.py — the ONE way to write the vault's event log.

The log is one small file per day:

    Log/YYYY/YYYY-MM/YYYY-MM-DD.md      (date = the date in the entry header)

One file per day rather than one growing file, because a sync service that keeps a full copy
of a note per save would re-upload the whole history every time a line is added.

  * O_APPEND + an exclusive flock, so parallel writers (agents, scheduled jobs) can never
    interleave or clobber each other;
  * the header format is enforced: `## [YYYY-MM-DD] <action> | <scope> — <summary>`;
  * the action must be in the vocabulary (ingest update decision archive lint schema).

Pure stdlib, so it runs under any python 3.

USAGE
  log_append.py update "Lease renewal" "one-line summary" --body "markdown body"
  log_append.py update "Lease renewal" "summary" --body-file /tmp/body.md
  echo "body" | log_append.py lint "Vault" "summary" --body -
  log_append.py --path-for 2026-10-05        # print the day file path

A summary ending in   ⏳ who=<name>; by=<YYYY-MM-DD>; then=<next step>
is picked up as an open loop by scripts/assistant/loop_extract.py.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import re
import sys
from datetime import datetime
from pathlib import Path

ACTIONS = ("ingest", "update", "decision", "archive", "lint", "schema")
HEADER_RE = re.compile(r"^## \[(\d{4}-\d{2}-\d{2})[^\]]*\]")


def vault_root() -> Path:
    """HERMES_VAULT, else the vault this copy lives in (a copy in the vault's Scripts/), else
    the server path, else ~/Documents/Vault."""
    env = os.environ.get("HERMES_VAULT")
    if env:
        return Path(env)
    here = Path(sys.argv[0]).absolute().parent.parent
    if (here / "Log").is_dir() and (here / "04 - Daily Notes").is_dir():
        return here
    if Path("/home/hermes/vault").exists():
        return Path("/home/hermes/vault")
    return Path.home() / "Documents" / "Vault"


def today() -> str:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(os.environ.get("HERMES_TIMEZONE") or "America/New_York")).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return datetime.now().strftime("%Y-%m-%d")


def day_file(vault: Path, date: str) -> Path:
    y, m, _ = date.split("-")
    return vault / "Log" / y / f"{y}-{m}" / f"{date}.md"


def _frontmatter(date: str) -> str:
    return f"---\ntype: log\ndate: {date}\n---\n"


def append_entry(vault: Path, date: str, text: str) -> Path:
    """Append one already-formatted entry (header line + body) to its day file."""
    p = day_file(vault, date)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if os.fstat(fd).st_size == 0:
            os.write(fd, _frontmatter(date).encode())
        os.write(fd, ("\n" + text.strip("\n") + "\n").encode())
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    return p


def format_entry(date: str, action: str, scope: str, summary: str, body: str = "") -> str:
    if action not in ACTIONS:
        raise SystemExit(f"log_append: action {action!r} not in {ACTIONS}")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise SystemExit(f"log_append: date {date!r} is not YYYY-MM-DD")
    summary = " ".join(summary.split())
    if not scope.strip() or not summary:
        raise SystemExit("log_append: scope and summary are required")
    head = f"## [{date}] {action} | {scope.strip()} — {summary}"
    return head + ("\n" + body.strip("\n") if body.strip() else "")


def split_entries(text: str) -> tuple[str, list[str]]:
    """(preamble, [entry, ...]) — an entry is a `## [date` header plus everything up to
    the next one. Lines before the first header are the preamble."""
    lines = text.splitlines(keepends=True)
    pre, entries, cur = [], [], None
    for ln in lines:
        if HEADER_RE.match(ln):
            if cur is not None:
                entries.append("".join(cur))
            cur = [ln]
        elif cur is None:
            pre.append(ln)
        else:
            cur.append(ln)
    if cur is not None:
        entries.append("".join(cur))
    return "".join(pre), entries


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("action", nargs="?")
    ap.add_argument("scope", nargs="?")
    ap.add_argument("summary", nargs="?")
    ap.add_argument("--body", default="")
    ap.add_argument("--body-file")
    ap.add_argument("--date", help="entry date (default: today)")
    ap.add_argument("--vault", help="vault root (default: auto)")
    ap.add_argument("--path-for", metavar="DATE")
    a = ap.parse_args(argv)
    vault = Path(a.vault) if a.vault else vault_root()
    if a.path_for:
        print(day_file(vault, a.path_for))
        return 0
    if not (a.action and a.scope and a.summary):
        ap.error("action, scope and summary are required (or --path-for)")
    body = a.body
    if a.body_file:
        body = sys.stdin.read() if a.body_file == "-" else Path(a.body_file).read_text()
    elif body == "-":
        body = sys.stdin.read()
    date = a.date or today()
    p = append_entry(vault, date, format_entry(date, a.action, a.scope, a.summary, body))
    print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
