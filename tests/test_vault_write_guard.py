"""Run the vault-write-guard decision tables under pytest.

The case tables live in plugins/vault-write-guard/test_decide.py, which also runs on its own.
This file imports the guard and those tables, so every case shows up as its own pytest result.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
GUARD_DIR = REPO_ROOT / "plugins" / "vault-write-guard"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


guard = _load("vault_write_guard", GUARD_DIR / "__init__.py")
cases = _load("vault_write_guard_cases", GUARD_DIR / "test_decide.py")


@pytest.mark.parametrize("name,tool,args,should_block",
                         [pytest.param(*c, id=c[0]) for c in cases.CASES])
def test_health_records_are_blocked(name, tool, args, should_block):
    """Hand edits to health records are blocked; vault_log.py owns them."""
    blocked = guard.decide(tool, args) is not None
    assert blocked is should_block


@pytest.mark.parametrize("name,tool,args,should_ask",
                         [pytest.param(*c, id=c[0]) for c in cases.APPROVE_CASES])
def test_approval_is_asked_only_when_needed(name, tool, args, should_ask):
    """Destructive edits and new outside commitments ask first; other additions pass."""
    asks = guard.needs_approval(tool, args) is not None
    assert asks is should_ask


def test_guard_fails_open_on_bad_input():
    """A guard bug must never block real work — every entry point tolerates junk."""
    for bad in (None, "not-a-dict", 42, [], {"file_path": None}):
        assert guard.decide("patch", bad) is None or isinstance(guard.decide("patch", bad), str)
        assert guard.needs_approval("patch", bad) is None or isinstance(
            guard.needs_approval("patch", bad), str)


def test_a_commitment_from_someone_elses_post_is_quoted_in_the_question():
    """Copying a commitment from a screenshot is a small addition, so only the commitment check
    can catch it. The question quotes the matched text so the user can see what is claimed."""
    msg = guard.needs_approval("patch", {
        "file_path": "00 - Dashboard/Project Pipeline.md",
        "old_string": "| **Initech** | proposal sent |",
        "new_string": "| **Initech** | MEETING REQUEST Jul 30 | 45 min video call |",
    })
    assert msg is not None and "meeting request" in msg.lower()


@pytest.mark.parametrize("text", [
    "meeting invite from Dana", "booking confirmed", "contract signed", "approved our proposal",
    "kickoff scheduled", "declined 2026-08-10", "❌ declined", "proposal was declined",
    "declined our proposal", "status: declined", "turned down our proposal",
])
def test_each_kind_of_commitment_asks_first(text):
    assert guard.needs_approval("patch", {"file_path": "06 - Projects/Example Co/Notes.md",
                                          "old_string": "x", "new_string": text})


def test_open_loops_view_cannot_be_hand_edited():
    """The page is generated from the store on the server; an agent edit would be overwritten and
    would look like it had worked."""
    p = "/home/hermes/vault/00 - Dashboard/Open Loops.md"
    for tool, args in (("patch", {"path": p, "old_string": "a", "new_string": "b"}),
                       ("write_file", {"path": p, "content": "x"}),
                       ("execute_code", {"code": f"open('{p}','w').write('x')"})):
        msg = guard.decide(tool, args)
        assert msg and "loops.py" in msg, tool
    assert guard.decide("patch", {"path": "/home/hermes/vault/00 - Dashboard/Action Items.md",
                                  "old_string": "a", "new_string": "b"}) is None
    assert guard.decide("read_file", {"path": p}) is None


V4A = "*** Begin Patch\n{}\n*** End Patch"


@pytest.mark.parametrize("body,asks", [
    ("*** Delete File: 00 - Dashboard/Action Items.md", True),
    ("*** Update File: 00 - Dashboard/Action Items.md\n@@ tasks @@\n" + "\n".join("-" + "x" * 60 for _ in range(5)), True),
    ("*** Update File: notes/a.md\n+hi\n*** Update File: 06 - Projects/Acme.md\n+Contract signed", True),
    ("*** Update File: 00 - Dashboard/Action Items.md\n+- [ ] call the plumber", False),
    ("*** Delete File: notes/scratch.md", False),
])
def test_multi_file_patches_are_checked_too(body, asks):
    """The patch tool has a second form with the paths inside the text."""
    assert (guard.needs_approval("patch", {"mode": "patch", "patch": V4A.format(body)}) is not None) is asks
