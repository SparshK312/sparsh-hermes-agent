#!/usr/bin/env python3
"""Tests for the decisions in vault-write-guard.

It must block hand edits to health records, and must never block the morning prefill
(daily-note creation), mood and notes edits, vault_log.py through the terminal, or reads.

  python test_decide.py     # exit 0 = all pass
"""
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("vwg", Path(__file__).resolve().parent / "__init__.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

CASES = [
    # (name, tool, args, expect_block)
    ("patch a daily-note macro", "patch",
     {"file_path": "04 - Daily Notes/2026-06-23.md", "old_string": "kcal: 0", "new_string": "kcal: 500"}, True),
    ("patch daily-note protein, absolute path", "patch",
     {"file_path": "/home/hermes/vault/04 - Daily Notes/2026-06-23.md", "old_string": "protein_g: 0", "new_string": "protein_g: 40"}, True),
    ("write_file a food log", "write_file",
     {"file_path": "07 - Health/Food Log/2026-06-23.md", "content": "## meal"}, True),
    ("patch a workout file", "patch",
     {"file_path": "07 - Health/Workouts/2026-06-23.md", "old_string": "a", "new_string": "b"}, True),
    ("execute_code writing daily-note macro", "execute_code",
     {"code": "open('04 - Daily Notes/2026-06-23.md','a').write('kcal: 5')"}, True),
    # ---- MUST ALLOW ----
    ("PREFILL: write_file create daily note (empty health fields)", "write_file",
     {"file_path": "04 - Daily Notes/2026-06-24.md", "content": "---\ndate: x\nkcal: \nprotein_g: \nwater_l: \n---\n## Schedule\n## Notes"}, False),
    ("patch daily-note Notes body (no health key)", "patch",
     {"file_path": "04 - Daily Notes/2026-06-23.md", "old_string": "## Notes\nfoo", "new_string": "## Notes\nbar"}, False),
    ("patch daily-note mood (not a guarded key)", "patch",
     {"file_path": "04 - Daily Notes/2026-06-23.md", "old_string": "mood: ", "new_string": "mood: 7"}, False),
    ("PREFILL: patch Schedule section", "patch",
     {"file_path": "04 - Daily Notes/2026-06-24.md", "old_string": "## Schedule", "new_string": "## Schedule\n- 9am meeting"}, False),
    ("terminal running vault_log (the good path)", "terminal",
     {"command": "python3 /home/hermes/.hermes/scripts/vault/vault_log.py food --kcal 500"}, False),
    ("read_file a daily note", "read_file", {"file_path": "04 - Daily Notes/2026-06-23.md"}, False),
    ("write_file a non-health doc", "write_file",
     {"file_path": "00 - Dashboard/Notes.md", "content": "kcal: in prose"}, False),
    ("patch a random code file", "patch", {"file_path": "/tmp/foo.py", "old_string": "x", "new_string": "y"}, False),
]


# needs_approval(): a destructive edit to a dashboard must ask first, an addition must pass. (name, tool, args, expect_approval)
_BIG = "x" * 400          # a chunk of existing content being removed
_SMALL = "y" * 40

APPROVE_CASES = [
    # ---- MUST ASK (destructive) ----
    ("rewrite a section of Action Items", "patch",
     {"file_path": "00 - Dashboard/Action Items.md", "old_string": _BIG, "new_string": _SMALL}, True),
    ("empty a hand-written draft", "patch",
     {"file_path": "/home/hermes/vault/06 - Projects/Example Co/Draft Message.md",
      "old_string": _BIG, "new_string": ""}, True),
    ("write_file over a dashboard doc", "write_file",
     {"file_path": "00 - Dashboard/Life Context.md", "content": "replaced"}, True),
    ("execute_code against the projects folder", "execute_code",
     {"code": "open('06 - Projects/x.md','w').write('gone')"}, True),
    # ---- MUST PASS SILENTLY (additive / harmless) ----
    ("append a task to Action Items", "patch",
     {"file_path": "00 - Dashboard/Action Items.md", "old_string": "## Tasks", "new_string": "## Tasks\n- [ ] new thing"}, False),
    ("tick a checkbox (same-length swap)", "patch",
     {"file_path": "00 - Dashboard/Reading List.md", "old_string": "- [ ] chapter 12", "new_string": "- [x] chapter 12"}, False),
    ("small typo fix in a dashboard", "patch",
     {"file_path": "00 - Dashboard/Action Items.md", "old_string": "teh", "new_string": "the"}, False),
    # ---- MUST NOT ASK (outside the protected tier) ----
    ("big rewrite of course notes (not protected)", "patch",
     {"file_path": "01 - Courses/ABC101/notes.md", "old_string": _BIG, "new_string": ""}, False),
    ("daily-note rewrite stays out (prefill cron must not prompt)", "patch",
     {"file_path": "04 - Daily Notes/2026-07-22.md", "old_string": _BIG, "new_string": ""}, False),
    ("coach-memory rewrite stays out (refresh cron must not prompt)", "patch",
     {"file_path": "07 - Health/Coach Memory.md", "old_string": _BIG, "new_string": ""}, False),
    ("read_file never asks", "read_file",
     {"file_path": "00 - Dashboard/Action Items.md"}, False),
    ("terminal never asks", "terminal", {"command": "cat '00 - Dashboard/Action Items.md'"}, False),
    # ---- MUST ASK: small additions that state an outside commitment ----
    ("meeting request copied from someone else's post", "patch",
     {"file_path": "00 - Dashboard/Project Pipeline.md",
      "old_string": "| **Initech** | proposal sent |",
      "new_string": "| **Initech** | MEETING REQUEST Jul 30 | 45 min video call |"}, True),
    ("adds an accepted quote to a project page", "patch",
     {"file_path": "06 - Projects/Example Co/Quote.md",
      "old_string": "status: sent", "new_string": "status: quote accepted"}, True),
    ("adds a declined status", "patch",
     {"file_path": "00 - Dashboard/Project Pipeline.md",
      "old_string": "| Acme | proposal sent |", "new_string": "| Acme | declined Aug 10 |"}, True),
    ("ordinary append to the pipeline still passes", "patch",
     {"file_path": "00 - Dashboard/Project Pipeline.md",
      "old_string": "| **Globex** | quote pending |",
      "new_string": "| **Globex** | quote pending | sent a reminder |"}, False),
    ("editing a row whose claim ALREADY existed passes", "patch",
     {"file_path": "00 - Dashboard/Project Pipeline.md",
      "old_string": "declined May 28", "new_string": "declined May 28 (no reason given)"}, False),
    ("same wording outside the project pages passes", "patch",
     {"file_path": "04 - Daily Notes/2026-08-10.md",
      "old_string": "x", "new_string": "got a meeting request today"}, False),
    # ---- MUST PASS: the same words in ordinary prose ----
    ("prose: 'expired cards are now declined at checkout'", "patch",
     {"file_path": "06 - Projects/Example Co/engineering.md",
      "old_string": "x", "new_string": "expired cards are now declined at checkout"}, False),
    ("prose: 'why you declined the alternatives'", "patch",
     {"file_path": "06 - Projects/Example Co/Design Notes.md",
      "old_string": "x", "new_string": "explain the tradeoffs and why you declined the alternatives"}, False),
    ("prose: 'a decline-prone payment method'", "patch",
     {"file_path": "06 - Projects/Example Co/Payments.md",
      "old_string": "x", "new_string": "some banks block a decline-prone payment method"}, False),
    ("but a DATED declined status still asks", "patch",
     {"file_path": "00 - Dashboard/Project Pipeline.md",
      "old_string": "| Acme | proposal sent |",
      "new_string": "| Acme | declined Aug 10 |"}, True),
]


def main() -> int:
    ok = True
    print("--- decide(): block or allow ---")
    for name, tool, args, exp in CASES:
        blocked = g.decide(tool, args) is not None
        status = "PASS" if blocked == exp else "FAIL"
        if blocked != exp:
            ok = False
        print(f"  [{status}] {'BLOCK' if blocked else 'allow'} (want {'BLOCK' if exp else 'allow'}) — {name}")

    print("\n--- needs_approval(): ask or pass ---")
    for name, tool, args, exp in APPROVE_CASES:
        asks = g.needs_approval(tool, args) is not None
        status = "PASS" if asks == exp else "FAIL"
        if asks != exp:
            ok = False
        print(f"  [{status}] {'ASK' if asks else 'pass'} (want {'ASK' if exp else 'pass'}) — {name}")

    print("\n=== ALL PASS ===" if ok else "\n=== SOME FAILED ===")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
