---
name: today-summary
description: Reply with today's logged health numbers against the user's targets (kcal, protein, water, weight, sleep, workout). Triggers on "/today", "what's my day", "where am I on calories", "/status". Reads today's daily-note frontmatter and compares it with the targets. Read-only; never modifies the vault.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, summary, dashboard]
    category: health
---

# today-summary

## When to Use

The user asks for today's totals or progress: `/today`, `/status`, "where am I on calories". This skill never writes to the vault.

The targets below (2,500 kcal, 150 g protein, 2.5 L water, 7 h sleep) are examples and match the defaults in the scripts. If the user changes theirs in `07 - Health/Profile.md`, use those.

## Step-by-step

1. **Date.** Use today's date from the turn context.

2. **Read** `04 - Daily Notes/<date>.md` and parse its frontmatter. If the file does not exist, say that there is no note for today yet and that the morning prefill job normally creates it.

3. **Take these fields.** Any of them may be empty: `kcal`, `protein_g`, `carbs_g`, `fat_g`, `water_l`, `weight`, `sleep_hours`, `sleep_quality`, `lifted`, `vitamins_taken`.

4. **If the user says sleep or steps look wrong,** check the sync before you answer. Look at `hae_synced` in the note, then `07 - Health/Metrics/metrics.csv`, then `~/.hermes/health/hae/sync.log`. If the data has not arrived, say so. Do not ask for numbers by hand, and change nothing unless the user gives them.

5. **Reply,** compact, with whole-number percentages:

   ```
   📊 Today (<date>)
   🔥 kcal       <X>/2500  (<%>)
   🥩 protein    <X>g/150  (<%>)
   💧 water      <X>L/2.5  (<%>)
   ⚖️ weight     <X> lb  (<change vs 7-day avg>)
   😴 sleep      <X>h  (target 7h)
   🏋️ workout    <session> / —
   💊 vitamins   ✓ / —
   ```

6. **Close with at most one line** if something is well behind:
   - under half the calories after 2 PM → `Calories are behind pace.`
   - under half the water after 4 PM → `Water is behind pace.`

## Pitfalls

1. **Empty is not zero.** Show `—` for a field that is not logged.
2. **Weight change.** Show it only if at least 3 of the last 7 days have a weight.
3. **Time of day.** Before the evening, say "so far".
