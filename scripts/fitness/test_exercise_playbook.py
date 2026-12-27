#!/usr/bin/env python3
"""
test_exercise_playbook.py — proves the playbook resolves the usual ways of writing an exercise
name, that the MAP exacts still resolve exactly, that cardio/forearm work resolves to
'untracked' (recognised, NOT flagged as a gap), and that a taught name is remembered.

Run:  HERMES_VAULT=/dev/null python3 test_exercise_playbook.py
(no vault needed — learned overlay is absent, so this tests base MAP + fuzzy + keyword.)
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exercise_playbook as XP
from muscle_volume import MAP

P = lambda r: set(r["primary"]) if r else None       # noqa: E731
S = lambda r: set(r["secondary"]) if r else None      # noqa: E731

fails = []


def check(name, want_primary, want_secondary=None, want_match=None, want_tracked=None):
    r = XP.lookup(name)
    if r is None:
        if want_primary is None:
            return  # expected a novel miss
        fails.append(f"{name!r}: got None, wanted primary={want_primary}")
        return
    if want_primary is not None and P(r) != set(want_primary):
        fails.append(f"{name!r}: primary {sorted(P(r))} != {sorted(set(want_primary))} (match={r['match']})")
    if want_secondary is not None and S(r) != set(want_secondary):
        fails.append(f"{name!r}: secondary {sorted(S(r))} != {sorted(set(want_secondary))}")
    if want_match is not None and r["match"] != want_match:
        fails.append(f"{name!r}: match={r['match']} != {want_match}")
    if want_tracked is not None and r["tracked"] != want_tracked:
        fails.append(f"{name!r}: tracked={r['tracked']} != {want_tracked}")


# ── 1. every MAP exact resolves identically, via the 'exact' path ──────────────
for key, (prim, sec) in MAP.items():
    check(key, prim, sec, want_match="exact")

# ── 2. variants that are NOT in MAP resolve correctly ──────────────────────────
check("Triceps Pushdown", ["Triceps"], [])
check("Tricep Pushdown (single-arm)", ["Triceps"], [])
check("Tricep Pushdown (barbell)", ["Triceps"], [])
check("Tricep Extension (underhand)", ["Triceps"], [])
check("Triceps Extension Machine", ["Triceps"])
check("Underhand Triceps Extension", ["Triceps"], [])
check("Single-Arm Triceps Pushdown", ["Triceps"], [])
check("Single-Arm Triceps Extension", ["Triceps"], [])
check("Shoulder Press Machine", ["Front Delts"], ["Side Delts", "Triceps"])
check("Vertical Leg Press", ["Quads"], ["Glutes", "Hamstrings"])
check("Unilateral Leg Extension", ["Quads"], [])
check("Seated Leg Curl", ["Hamstrings"], [])
check("Standing Calf Raise", ["Calves"], [])
check("Seated Row", ["Lats", "Mid-Back"], ["Rear Delts", "Biceps"])
check("Pec Deck Fly", ["Chest"])                          # fuzzy → "pec deck"
check("Low-to-High Cable Fly", ["Chest"])                 # fuzzy → "cable fly"
check("Cable Rear Delt Fly", ["Rear Delts"])
check("Cable Lateral Raise", ["Side Delts"], [])
check("Assisted Pull-Up", ["Lats"], ["Biceps"])
check("Assisted Dips", ["Chest"], ["Triceps", "Front Delts"])

# ── 3. cardio / forearm → recognized, untracked, NOT flagged ────────────
for n in ["Hike", "Team Sports", "Barbell Wrist Curl",
          "Reverse-Grip Barbell Forearm Curl"]:
    check(n, [], [], want_tracked=False)
# core work counts: Abs is a tracked group
check("Ab Machine Crunch", ["Abs"], [])
check("Leg Raise", ["Abs"], [])

# ── 4. conflict-ordering guards (the tricky ones) ──────────────────────────────
check("Leg Curl", ["Hamstrings"], [])                     # "curl" must NOT win → Biceps
check("Forearm Curl", [], [], want_tracked=False)          # forearm before curl
check("Rear Delt Fly", ["Rear Delts"])                     # rear delt before fly (exact here)
check("Hammer Curl", ["Biceps"], [])                       # generic curl reaches biceps
check("Face Pull", ["Rear Delts"])                         # not caught by "pull"→pulldown

# ── 5. genuinely novel → None (so the ⚠️ flag + teach loop still works) ─────────
check("Zercher Drag Curl", ["Biceps"], [], want_match="keyword")   # a known word still places it
assert XP.lookup("Glorptastic Widgetpull 3000") is None, "a truly novel name must return None"

# ── 6. teach() makes a novel name resolvable, and beats the keyword rules ──────
with tempfile.TemporaryDirectory() as tmp:
    XP.PLAYBOOK = Path(tmp) / "learned.json"
    XP.teach("Glorptastic Widgetpull 3000", ["Glutes"], ["Quads"])
    check("glorptastic widgetpull 3000", ["Glutes"], ["Quads"], want_match="exact")
    XP.teach("Zercher Drag Curl", ["Mid-Back"])
    check("Zercher Drag Curl", ["Mid-Back"], [], want_match="exact")

if fails:
    print(f"❌ {len(fails)} FAILURES:")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print(f"✅ all {len(MAP)} MAP exacts + {20 + 4 + 2 + 5 + 4} variant/edge cases resolve correctly")
