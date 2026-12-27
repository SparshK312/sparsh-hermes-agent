"""vault-write-guard — three checks on what the agent writes to the vault.

1. BLOCK hand edits to health records. The log-* skills tell the model to use vault_log.py,
   but that is only prose and a model can ignore it. A hand edit can land on the wrong day or
   break the totals. So the Food Log, the Workouts folder and the health fields of a daily note
   can only be written by vault_log.py. Anything else is refused, with a pointer to the script.

2. ASK before a destructive edit to a dashboard. An edit that removes a meaningful amount of
   existing text returns {"action": "approve"}, and Hermes asks the user on Telegram first.

3. ASK before recording an outside commitment (a contract signed, a quote accepted, a proposal
   declined). The agent often sees these second-hand, for example in a screenshot, and cannot
   tell whether they are about the user or about someone else.

Kept narrow on purpose, so that it does not get in the way:
  - Only write tools are checked (patch / write_file / execute_code). Reads, `terminal`
    (how vault_log.py itself runs) and every other tool always pass.
  - Additions pass without a prompt: a new task, a ticked checkbox, a small fix.
  - Daily notes can still be created, because the morning prefill job does that.
  - Any error in the check lets the write through (fail open).
"""
from __future__ import annotations

import json
import re

_BLOCKED_TOOLS = {"patch", "write_file", "execute_code"}
# Folders only vault_log.py writes to. Hand edits are always blocked.
_OWNED_DIRS = ("07 - Health/Food Log/", "07 - Health/Workouts/")
_DAILY_DIR = "04 - Daily Notes/"
# A daily-note edit that touches one of these fields is a hand edit of a health record.
_HEALTH_KEYS = (
    "kcal:", "protein_g:", "carbs_g:", "fat_g:", "water_l:", "weight:",
    "sleep_hours:", "sleep_quality:", "vitamins_taken:", "supplements_today:",
    "lifted:", "total_kcal:", "total_protein_g:", "exercises:", "macros:",
)

# Check 2: folders where a destructive edit needs a yes. Leave out folders that a scheduled job
# rewrites (daily notes, Coach Memory.md): nobody is there to approve, so the job would fail.
_APPROVE_DIRS = ("00 - Dashboard/", "06 - Projects/")
# Net characters removed before an edit counts as destructive. Additions and checkbox ticks are
# far below this, and replacing a whole section is far above it.
_DESTRUCTIVE_NET_CHARS = 200

# Check 3: small additions that check 2 lets through, but that state something about the outside
# world the agent cannot verify. Limited to the pages where such a claim drives real decisions.
_CLAIM_DIRS = ("00 - Dashboard/Project Pipeline", "06 - Projects/")

# Regexes, not plain words. "Declined" also appears in ordinary prose ("expired cards are
# declined"), and asking about those would teach the user to approve without reading. So it
# counts only when it reads like a status: with a date, with an emoji, or about a proposal,
# such as the table cell "| Acme | declined Aug 10 |".
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
_CLAIM_PATTERNS = tuple(re.compile(p, re.I) for p in (
    r"meeting\s+(?:request|invite|invitation)",
    r"(?:booking|meeting)\s+confirmed",
    r"(?:contract\s+signed|signed\s+the\s+contract|quote\s+accepted|accepted\s+(?:the|our|my)\s+quote)",
    r"approved\s+(?:the|our|my)\s+proposal",
    r"(?:kickoff|site\s+visit|demo)\s+scheduled",
    # declined, but only in a status shape
    rf"declined?\b[^|\n]{{0,20}}?(?:{_MONTH}\w*\.?\s*\d{{1,2}}|\d{{4}}-\d{{2}}-\d{{2}})",
    r"[❌🚫]\s*declined?",
    r"proposal\s+(?:was\s+)?declined",
    r"declined\s+(?:our|my)\s+proposal",
    r"status\s*:\s*declined",
    r"turned\s+down\s+(?:our|my)\s+proposal",
))

_MSG = (
    "🚫 vault-write-guard: don't hand-edit health files (it corrupts totals and lands on "
    "the wrong day). Use the deterministic writer via `terminal` instead:\n"
    "  /usr/bin/python3 /home/hermes/.hermes/scripts/vault/vault_log.py "
    "<food|water|weight|sleep|vitamins|workout> [--date YYYY-MM-DD] ...\n"
    "Corrections: run `vault_log.py undo-last-meal` then re-log the corrected version. "
    "vault_log owns all writes to Food Log, Workouts, and the Daily-Note health fields."
)


def _extract_path(args: dict) -> str:
    for k in ("file_path", "path", "file", "filename", "target_file", "target"):
        v = args.get(k)
        if isinstance(v, str) and v:
            return v
    return ""


_LOOPS_VIEW = "00 - dashboard/open loops.md"
_LOOPS_MSG = ("BLOCKED: '00 - Dashboard/Open Loops.md' is a machine-written view; an edit here is "
              "overwritten and changes nothing. Change a thread with the loops command instead, via "
              "terminal: /usr/bin/python3 /home/hermes/.hermes/scripts/assistant/loops.py "
              "add|update|close|snooze … (see the open-loops skill).")


def decide(tool_name, args) -> str | None:
    """Return a block message if this tool call is a health-file hand-write, else None.
    Pure + side-effect-free so it can be unit-tested."""
    if tool_name not in _BLOCKED_TOOLS:
        return None
    args = args if isinstance(args, dict) else {}
    path = _extract_path(args)
    # All the arguments as text: execute_code has no path, and for a daily note we need to see
    # which fields the edit touches.
    blob = json.dumps(args, default=str).lower()

    # Food Log and Workouts belong to vault_log.py, so every hand edit there is blocked.
    in_owned = any(d.lower() in path.lower() for d in _OWNED_DIRS) or \
        any(d.lower() in blob for d in _OWNED_DIRS)
    if in_owned:
        return _MSG

    # The open-loops page is generated from the store on the server. A hand edit would be
    # overwritten on the next run, and until then it would look as if it had worked.
    if _LOOPS_VIEW in path.lower() or _LOOPS_VIEW in blob:
        return _LOOPS_MSG

    # Daily notes: block edits to a health field, but allow write_file. A new daily note has
    # empty health fields, and blocking its creation would break the morning prefill.
    in_daily = _DAILY_DIR.lower() in path.lower() or _DAILY_DIR.lower() in blob
    if in_daily and tool_name in ("patch", "execute_code") and any(key in blob for key in _HEALTH_KEYS):
        return _MSG

    return None


def _new_outside_claim(path: str, old: str, new: str) -> str | None:
    """The first outside-world claim marker that `new` introduces and `old` lacks,
    for a path in _CLAIM_DIRS. None otherwise. Pure + testable."""
    if not any(d.lower() in (path or "").lower() for d in _CLAIM_DIRS):
        return None
    old_s, new_s = old or "", new or ""
    for pat in _CLAIM_PATTERNS:
        m = pat.search(new_s)
        if m and not pat.search(old_s):
            return m.group(0).strip()
    return None


def _patch_edits(args: dict) -> list[tuple[str, str, str, bool]]:
    """Every (path, removed text, added text, deletes the file) in a patch call. The tool has two
    forms: old_string/new_string on one file, or a `patch` text that can cover several files."""
    if not args.get("patch"):
        return [(_extract_path(args), args.get("old_string") or "", args.get("new_string") or "", False)]
    edits = []
    for part in re.split(r"(?m)^\*\*\* (?=(?:Update|Add|Delete) File: )", str(args["patch"]))[1:]:
        head, _, body = part.partition("\n")
        kind, _, path = head.partition(" File: ")
        lines = body.splitlines()
        edits.append((path.strip(), "\n".join(x[1:] for x in lines if x.startswith("-")),
                      "\n".join(x[1:] for x in lines if x.startswith("+")), kind == "Delete"))
    return edits


def needs_approval(tool_name, args) -> str | None:
    """Return an approval-request message if this is a DESTRUCTIVE edit to a high-value
    doc (dashboards / projects), or an addition that records an outside commitment, else None.
    Other additive edits return None (pass silently).
    Pure + side-effect-free so it can be unit-tested."""
    if tool_name not in _BLOCKED_TOOLS:
        return None
    args = args if isinstance(args, dict) else {}
    if tool_name == "patch":
        for path, old, new, deletes in _patch_edits(args):
            if not any(d.lower() in path.lower() for d in _APPROVE_DIRS):
                continue
            removed = len(old) - len(new)
            if deletes or removed >= _DESTRUCTIVE_NET_CHARS:
                what = "deletes the file" if deletes else (
                    f"removes ~{removed} characters of existing content (a rewrite, not an append)")
                return (
                    f"✋ Destructive edit to {path}: this patch {what}. Approve only if you "
                    "actually want that content gone. Otherwise deny it and add the new text instead."
                )
            claim = _new_outside_claim(path, old, new)      # an addition: check 3 still applies
            if claim:
                return (
                    f"✋ This adds an outside-world claim to {path}: \"{claim}\". "
                    "Confirm that it is about you and comes from a document addressed to you, "
                    "not from a screenshot of someone else's news, a forward or a newsletter."
                )
        return None

    # Match on the real path when we have one; fall back to the arg blob only for
    # execute_code (which carries no path) so we don't over-trigger on mere mentions.
    path = _extract_path(args)
    haystack = path.lower() if path else json.dumps(args, default=str).lower()
    if not any(d.lower() in haystack for d in _APPROVE_DIRS):
        return None
    target = path or "a protected vault doc"

    # write_file replaces the whole file; execute_code is opaque. Both need a yes.
    verb = "overwrite the entire file" if tool_name == "write_file" else "run opaque code against"
    return (
        f"✋ This will {verb} {target}. That destroys whatever is currently there. "
        "Approve only if you intend a full replacement."
    )


def _guard(tool_name=None, args=None, **kwargs):
    """pre_tool_call hook. Any error lets the write through."""
    try:
        msg = decide(tool_name, args)
        if msg:
            return {"action": "block", "message": msg}
        ask = needs_approval(tool_name, args)
        if ask:
            # No rule_key on purpose: every destructive edit asks, so a single "yes"
            # never becomes a standing permission to overwrite this dir.
            return {"action": "approve", "message": ask}
    except Exception:  # noqa: BLE001 — never let a guard bug block real work
        return None
    return None


def register(ctx) -> None:
    ctx.register_hook("pre_tool_call", _guard)
