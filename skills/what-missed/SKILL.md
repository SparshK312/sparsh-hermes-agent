---
name: what-missed
description: List what has not been logged today across weight, sleep, water, food, workout and supplements. Triggers on "/missed", "/gaps", "what didn't I log", "anything pending". Reads today's daily-note frontmatter and reports a gap only once the usual time for that entry has passed (no weight at 8 AM is fine, no weight at noon is a gap). Read-only.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, dashboard]
    category: health
---

# what-missed

## When to Use

`/missed`, `/gaps`, "anything I forgot to log", "what's still pending today". This skill never writes to the vault.

## Step-by-step

1. **Date and time.** Take both from the turn context.

2. **Read** `04 - Daily Notes/<date>.md` and parse its frontmatter.

3. **If sleep or steps are missing,** check whether they are still on the way: look at `hae_synced` in the note, then `07 - Health/Metrics/metrics.csv`, then `~/.hermes/health/hae/sync.log`. If the sync has not run, say "not synced yet" and do not ask for the numbers.

4. **Find the gaps.** A field is a gap only if it is empty and its usual time has passed. The times and amounts are examples:

   | Field | Expected by | Label |
   |---|---|---|
   | `weight` | 11 AM | "morning weigh-in" |
   | `sleep_hours` | 11 AM | "last night's sleep" |
   | `vitamins_taken` | 12 PM | "supplements" |
   | `kcal` (any value) | 2 PM | "no food logged yet" |
   | `water_l` ≥ 0.5 | 2 PM | "water" |
   | `water_l` ≥ 1.5 | 6 PM | "water" |
   | `lifted` | see Pitfalls | "workout" |

5. **Reply:**

   ```
   📋 Not logged as of <H:MM AM/PM>
   • <label 1>
   • <label 2>

   Quick logs: /weight <lb>   /water <ml>   /vitamins   /log-food <meal>
   ```

   Show only the shortcuts for the gaps you listed. If there are none, reply `✓ Nothing missed.`

## Pitfalls

1. **Workouts have no fixed days.** Judge the week, not the day: compare the sessions logged since Monday with `sessions_per_week` in `07 - Health/Training Plan.md`. Mention it only if the days left cannot fit the sessions left.
2. **Not logged does not mean not done.** Say "not logged", never "you didn't".
3. **Do not flag food before the afternoon.** People eat at different times.
