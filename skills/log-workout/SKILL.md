---
name: log-workout
description: 'Log a workout — completed session, mid-workout update, single-set addition, or correction. Triggers on any lift/cardio description in text or voice. Examples: "did pull day, lat pulldown 100 lb 3 sets", "currently working out, started incline bench 50 lb 3x", "finished rear delt, 2nd set was 30 lb" (UPDATE prior set), "25 lb 3 sets" (continuation of prior exercise from context), "/log_workout upper A", "did 30 min cardio". Writes a structured canonical file at 07 - Health/Workouts/<date>.md with a YAML exercises[] array (per-set weight/reps — this is the source of truth for PR + volume tracking) AND updates the daily note''s ''lifted'' field and its ''**Workout:**'' line. Sets sent during a session are merged into the same file.'
version: 2.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, workout, vault-write, structured-data]
    category: health
---

# log-workout

## How to log — read first

1. **The date is GIVEN** in the turn context (`[Current date …] Today = YYYY-MM-DD`, plus recent days for backfill). Use it exactly — **never run `date` or guess.**
2. **Read** the existing `07 - Health/Workouts/<date>.md` first (so you know what is already logged and the exact exercise names), then **write with `vault_log.py workout` via `terminal` — the ONE and ONLY write.** To ADD work, send ONLY the new exercise/sets with `--append`; the writer merges them into the file. The writer REFUSES a write that would drop sets already logged.
3. **Log immediately — NO confirmation menu.** Don't show a "✓ Log · ✎ Edit" gate or wait for approval. Write it, then **show the breakdown** (the exercises + sets you logged). If the user says it is off, fix it then.

**Direct vault writes are blocked by a guard.** `patch` / `write_file` / `execute_code` on `Workouts/` or the daily-note health fields will be rejected — don't attempt them. `vault_log.py workout` (run via `terminal`) is the only way a workout reaches the vault. (Reading the workout file is fine.)

## What it writes

- **The record:** `07 - Health/Workouts/<date>.md`, with a YAML `exercises:` array holding the weight and reps of every set. Progress and volume are computed from this file.
- **The daily note:** the `lifted:` field and a one-line `**Workout:**` summary that links to the file.

## When to Use

Any time the user mentions a workout — completed, in-progress, single-set continuation, or correction.

Examples:
- "did pull day, lat pulldown 100 lb 3 sets" → new session, append exercise
- "currently working out, hitting back and bi. lat pulldown 50/side dual cable, 3 sets" → new session, first exercise
- "done with 3 sets of single-arm rows at 55 lb. Now doing rear delt flys 25 lb, 2 sets" → mid-session, append next exercise
- "finished rear delt, 2nd set was 30 lb" → UPDATE the 2nd set of the latest "rear delt" exercise
- "25 lb 3 sets" → CONTINUATION: from prior message context, the user is continuing the most recently announced exercise
- "did 30 min cardio" → cardio entry
- "/log_workout upper A"

Do **NOT** use for:
- Planning ("going to lift today") — wait until the workout has started
- Food/protein around workouts → log-food
- Sleep/recovery notes → those are manual frontmatter / journal

## How the write works

Read the existing workout file with `read_file`. Write with **`vault_log.py workout`**: it writes the workout file (and regenerates its body), sets the daily-note `lifted:` field and updates the `**Workout:**` line in one call. **Never patch the YAML by hand** (`patch` on frontmatter, `python3 -c`, heredocs, `execute_code`): those trigger a command approval prompt for every set, are blocked in scheduled jobs, and can corrupt repeated `key:` lines.

## Step-by-step

### 0. Photo input — check the FULL image cache before asking (skip if text-only)

When the user sends a Hevy screenshot, **do NOT use `clarify` to ask for weights/reps as a first move.** The user typically sends multiple screenshots in the same session — a summary card (exercise names + set counts + total volume, but NO per-set weights) plus one or more detail screens (per-exercise sets with weight × reps). Check for all of them first:

```
ls -t /home/hermes/.hermes/image_cache/img_*.jpg
```

`vision_analyze` every image not already read in this conversation. The summary card is usually the first image sent; detail screens are subsequent. Only after exhausting the cache with no weight data should you log with `reps: null` / `weight_lb: null` placeholders — and even then, do not use `clarify`; just log the structure and note weights are missing in the reply.

### 1. Determine today's date

As `YYYY-MM-DD`.

### 2. Read the existing workout file (if any)

Path: `07 - Health/Workouts/<date>.md`. If the file exists, parse the YAML frontmatter's `exercises:` array into a structured form. If it doesn't exist, this is the first log of the day — start with `exercises: []`.

### 3. Classify the user's message into ONE action

- **`APPEND_NEW_EXERCISE`** — user mentions an exercise name not yet in `exercises[]`, OR this is the first log of a fresh session. Add a new entry to `exercises[]`.
- **`APPEND_SET_TO_LATEST`** — user mentions sets/weight without naming an exercise (e.g., "25 lb 3 sets" after "now doing hammer curls"). Append the new sets to `exercises[-1].sets`.
- **`UPDATE_SET`** — user corrects a specific prior set (e.g., "rear delt 2nd set was actually 30 lb"). Find the matching exercise (by name, fuzzy-matched), then mutate `exercises[i].sets[j]`.
- **`FINALIZE`** — user signals end-of-session ("done", "that's it", empty message, photo with no caption mid-conversation). Compute totals; no exercise change. **→ Then auto-send the post-workout review (step 10): coaching readout + the muscle diagram.** If it is not clear that the workout is over, ask one short question first.

If the action is genuinely ambiguous (e.g., "did 20 lb" with no prior context), ask one clarifying question instead of guessing.

### 4. Build / mutate the structured exercises array

YAML schema for each exercise entry:

```yaml
- name: <Exercise Name>          # canonical-case, e.g. "Lat Pulldown"
  unilateral: true|false         # default false; true for single-arm / single-leg
  machine: <optional>            # e.g. "dual-cable", "smith", "hammer-strength"
  notes: <optional free-text>    # e.g. "50 lb/side dual cable, total load 100 lb"
  sets:
    - {weight_lb: 100, reps: 12}
    - {weight_lb: 100, reps: 10}
    - {weight_lb: 100, reps: 8}
```

**Unilateral handling**: chest-supported single-arm row at 55 lb done for 3 sets per arm = 6 entries in `sets`, each with a `side: left|right` field. The body display pairs them. If the user just says "55 lb each arm, 3 sets" without specifying side order, log them as 3 left + 3 right (or just 3 sets with `unilateral: true` and `each_arm: true`, no per-side breakdown).

**Dropsets / supersets**: add a `note` field on the set: `{weight_lb: 100, reps: 8, note: "dropset"}`. Don't over-engineer the schema for rare cases.

**Reps unknown** (user said "lat pulldown 100 lb 3 sets" with no rep count): write `reps: null` and add the count later if mentioned. Don't fabricate.

### 5. Build the category label

The `lifted` field in the daily note. About 30 characters at most.

- `Push (chest/shoulders/triceps)` / `Pull (back/biceps)` / `Legs` (this example assumes a Push/Pull/Legs plan in `07 - Health/Training Plan.md`; use the names from the user's plan)
- `Cardio (<duration>)` — pure cardio
- `Mixed (<brief>)` — anything else

Match the user's actual training, not the plan label (if the plan said Pull but the user did Push, log Push).

### 6. Write the structured workout file

`07 - Health/Workouts/<date>.md`:

```yaml
---
type: workout
date: YYYY-MM-DD
split: <category label from step 5>
duration_min: <optional, only if user mentioned>
total_sets: <auto-computed: sum of len(ex.sets) across exercises>
exercises:
  - name: Lat Pulldown
    machine: dual-cable
    notes: "50 lb/side dual cable, total load 100 lb"
    sets:
      - {weight_lb: 100, reps: 12}
      - {weight_lb: 100, reps: 10}
      - {weight_lb: 100, reps: 8}
  - name: Chest-Supported Row
    unilateral: true
    notes: "55 lb each arm"
    sets:
      - {weight_lb: 55, reps: 10}
      - {weight_lb: 55, reps: 10}
      - {weight_lb: 55, reps: 10}
last_updated: <ISO 8601 timestamp>
---

# Workout — <Day Mon D, YYYY> · <split>

> Source: log-workout. Daily-note `**Workout:**` line links back here.

## Lat Pulldown (3 sets)
*50 lb/side dual cable, total load 100 lb*

- Set 1: 100 lb × 12
- Set 2: 100 lb × 10
- Set 3: 100 lb × 8

## Chest-Supported Row (3 sets, unilateral)
*55 lb each arm*

- Set 1: 55 lb × 10
- Set 2: 55 lb × 10
- Set 3: 55 lb × 10
```

The schema above is exactly the shape the script writes. **You build a JSON array of exercise objects; the script does the write**, regenerates the body, recomputes `total_sets`, creates the `07 - Health/Workouts/` dir, AND updates the daily note. Never hand-edit the body or the frontmatter.

**Adding to the session (`APPEND_NEW_EXERCISE`, `APPEND_SET_TO_LATEST`, `FINALIZE`) — the normal case.** Send ONLY what is new, with `--append`. A same-named exercise gets the new sets appended; a new name is added at the end. Use the exercise name exactly as it already appears in the file.

```
/usr/bin/python3 /home/hermes/.hermes/scripts/vault/vault_log.py workout \
  --date <YYYY-MM-DD> \
  --split "<category label from step 5>" \
  [--duration-min <N>] \
  --append \
  --exercises '<ONLY the new exercise(s)/set(s) as compact JSON>'
```

**Correcting or removing a set (`UPDATE_SET`).** Send the FULL corrected array (everything from step 2 with the fix applied) and add `--allow-shrink` instead of `--append`. Without `--allow-shrink` the writer refuses any write that loses logged sets and tells you what would be lost; that refusal means "you forgot `--append`" far more often than "the user wants sets deleted", so check again before using it.

**Apostrophes.** An exercise name or note containing `'` (e.g. Farmer's walk) breaks the single-quoted shell argument. For those, write the JSON array to `/tmp/hermes_workout.json` with `write_file` and pass `--exercises-file /tmp/hermes_workout.json` in place of `--exercises '…'`.

Example `--exercises` payload: `'[{"name":"Lat Pulldown","machine":"dual-cable","notes":"50/side","sets":[{"weight_lb":100,"reps":12},{"weight_lb":100,"reps":10}]}]'`. Use `reps: null` (JSON `null`) when reps are unknown — don't fabricate.

### 7. Daily note — handled by the writer

The `vault_log.py workout` call in step 6 already sets the daily-note `lifted:` field (appending with `+` if a label is already present, e.g. `Push + Cardio`) and rewrites the `## Health` → `**Workout:**` line linking to `[[Workouts/<date>]]`. **Nothing to do manually here.**

### 8. PR detection (best-effort)

For each set added or updated in step 4, check if its `weight_lb` exceeds all prior `weight_lb` values for that exercise name across `07 - Health/Workouts/*.md` (excluding today's file). If a new max, flag in the reply: `🎯 PR — Lat Pulldown: 100 lb (prev max 95 lb)`.

If reading historical workout files fails (file not parseable, etc.) → skip PR detection silently. Don't block the log.

### 9. Reply to the user

Format:
```
🏋️ Logged: <category label>.
<N exercises, M total sets so far>.
[Optional PR alert]
[Optional milestone: "Session 1/3 for the week" or "Week target hit 🎯"; the weekly target is `sessions_per_week` in the Training Plan frontmatter]
```

Examples:
- `🏋️ Logged: Pull. 5 exercises, 14 sets. Session 1/3 for the week.`
- `🏋️ Logged: Push. 4 exercises, 12 sets. 🎯 PR — Incline DB Press: 45 lb (prev max 40 lb).`
- `🏋️ Logged: Cardio (30 min).`

### 10. On FINALIZE (workout DONE) — auto-send the post-workout review

When the action is **`FINALIZE`** — the workout is clearly finished (the user says "done" / "that's it" / "finished my workout", or has moved on) — then **after the final `vault_log.py workout` write, automatically run the post-workout review** (the user should not have to ask):

**First, teach any genuinely-new movement to the exercise playbook** (so the muscle diagram is complete). The playbook resolves almost everything automatically — exact match, fuzzy match against earlier workouts, and anatomical keywords (`pushdown`→Triceps, `leg press`→Quads, etc.). Only a *truly novel* name it can't place needs you. Run:

```
/home/hermes/.hermes/venvs/fitness/bin/python3 /home/hermes/.hermes/scripts/fitness/exercise_playbook.py resolve --name "<exercise 1>" --name "<exercise 2>" ...
```

For each name in the `misses` list (rare), assign its muscles from anatomy and teach it ONCE — it's an exact hit forever after:

```
/home/hermes/.hermes/venvs/fitness/bin/python3 /home/hermes/.hermes/scripts/fitness/exercise_playbook.py teach --name "<exact logged name>" --primary "Triceps" --secondary "Front Delts, Side Delts"
```

Muscle-group names must be from this exact set: `Chest, Front Delts, Side Delts, Triceps, Lats, Mid-Back, Rear Delts, Biceps, Quads, Hamstrings, Glutes, Calves`. Cardio / core / forearm work resolves to "untracked" on its own — **do NOT teach it muscles** (it correctly trains nothing scored). If `misses` is empty (the usual case), skip straight to the review.

Then run the post-workout review:

```
HERMES_VAULT=/home/hermes/vault /home/hermes/.hermes/venvs/fitness/bin/python3 /home/hermes/.hermes/scripts/fitness/coach.py --mode session-review
```

Run it via `terminal` (note the **fitness venv** — the muscle card needs `cairosvg`). It **self-sends two Telegram messages**: a coaching readout of how the session went (lifts vs last time, what to push next) AND the muscle diagram of the muscles trained today. It prints `[SILENT]`/the wake-gate — **relay nothing extra after it**; the script delivers both. Your own step-9 "🏋️ Logged" line still goes out as the immediate confirmation; the review follows from the script.

**Run it only when the workout is clearly over.** If the user just logged a set and might keep going, keep logging, or ask one short question ("Done for today, or more to go?"). One review per finished session.

## Vault-write conventions

- Date format `YYYY-MM-DD`, Eastern local time.
- Use `read_file` to READ the existing workout file; use `vault_log.py workout` to WRITE (it handles quoting, body regen, and the daily-note backref).
- `lifted` is a free-form string — the writer quotes it if needed. Read first (step 2), then send only the additions with `--append`; send the full corrected array with `--allow-shrink` only for a correction.
- `grep -c '^---$'` on both the daily note AND the workout file should return exactly 2 after a write.
- Preserve all other daily-note frontmatter + body content exactly. Only touch `lifted:` and `**Workout:**`.

## Log the change

Skip the log for routine workout logs — the workout file IS the canonical record. The log only gets an entry for first-of-day workout creation:

```
## [YYYY-MM-DD] ingest | 07 - Health/Workouts/<date>.md — <split> session started (N exercises so far)
```

Subsequent updates within the same session: no log entry needed.

## Pitfalls

1. **Workout-app screenshots.** A summary card (for example from Hevy) shows exercise names, set counts and total volume, but no weights or reps. The detail screens usually follow in the same session, so check the image cache (step 0) before you ask. If there is still no weight data, log the structure with `null` values and say what is missing. Never make up set data.

2. **Voice transcription.** Clean up fillers and misheard words. If a number looks wrong (200 lb for an exercise that is usually 40 lb), ask instead of logging it.

3. **Continuation messages.** "25 lb 3 sets" after "now doing X" adds sets to X. Use the exercise mentioned last in the conversation.

4. **Unclear exercise names.** If the user describes a movement without naming it, pick the closest common name, keep their wording in `notes`, and carry on.

5. **Update or addition.** "2nd set was 30 lb" changes set 2 of the latest matching exercise. "Did another set at 30 lb" adds one.

6. **Units.** The default is lb. Convert kg (kg × 2.20462) and note it: "user said 20 kg → ~44 lb".

7. **Cardio and lifting on the same day.** Set `lifted: Push + Cardio (20 min)`. Both go in the same `exercises:` array; a cardio entry looks like `name: Treadmill`, `sets: [{duration_min: 20, distance_km: 3.2}]`.

8. **No workout.** "Didn't lift today" → do not create a file and do not set `lifted`. Writing "rest" there would count as a workout.

9. **Second session on the same day.** Add to the same file and extend `lifted` with `+`.

10. **Placeholder first, detail later.** If the first message only says that a workout happened, a placeholder entry is fine. Replace it when the details arrive.

11. **Dual-cable and per-side weights.** For "50 lb dual cable", log the total load (`weight_lb: 100`) with `notes: "50 lb/side dual cable"` if the machine adds the two sides, or `weight_lb: 50` if each side works alone. Ask once if it is unclear, and use the same choice next time.

12. **Supersets.** Keep the paired exercises as separate entries, in the order performed, and link them in `notes`.

13. **Mixed messages.** If a message also mentions food, send that part to `log-food`.

14. **Stay factual.** The reply reports what was logged. Advice comes from the `coach` skill.

15. **False PRs.** Flag a PR only if the exercise has at least 2 earlier sessions.
