---
name: log-weight
description: Log the user's bodyweight to today's daily note. Triggers on "/weight 180.5", "I weighed 181 today", "weight check 179.8", or any number given as a bodyweight. The unit is pounds (lb); kilograms are converted. Updates the `weight` field, which the trend cards and the health dashboard read.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, weight, vault-write]
    category: health
---

# log-weight

## How to log — read first

1. **The date is given** in the turn context (`[Current date …] Today = YYYY-MM-DD`, plus recent days). Use it exactly. Never run `date` or guess.
2. **Write only with `vault_log.py weight`, run through `terminal`.** A guard blocks direct `patch` / `write_file` / `execute_code` edits to health fields. Log immediately, without a confirmation prompt.

## When to Use

- `/weight 180.5` → 180.5 lb
- "weighed 181 this morning" → 181 lb
- "I'm 82 kg today" → 180.8 lb
- "Weight 180", when the context is bodyweight → 180 lb

Do **not** use it for the weight of food or equipment.

## Step-by-step

1. **Parse the value.** No unit means lb. Convert kg with `lb = kg × 2.2046`, to one decimal. If the number could be either unit, ask.

2. **Check for an earlier entry.** If today's `weight:` already has a value, ask before replacing it.

3. **Write it:**

   ```
   /usr/bin/python3 /home/hermes/.hermes/scripts/vault/vault_log.py weight --lb <value>
   ```

   It replaces the value (it never adds), keeps every other field and the body, and creates today's note from the template if it is missing. It rejects values outside 50–500 lb. Pass `--date YYYY-MM-DD` only for an earlier day.

4. **Compare with the last week.** Read `weight:` from the previous 7 daily notes and average the days that have one.

5. **Reply** in one line:
   - `⚖️ <weight> lb logged. 7-day avg: <avg> lb (<±X.X>).`
   - With no earlier data: `⚖️ <weight> lb logged. First entry.`

## Notes

- Show one decimal.
- A morning reading, before food, compares best from day to day.
- Routine logs need no entry in the vault log.
