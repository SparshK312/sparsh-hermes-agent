---
name: log-sleep
description: 'Log last night''s sleep hours and an optional quality rating to today''s daily note. Triggers on "/sleep 7.5", "slept 6 hours", "/sleep 7 quality 8", or natural mentions. When the user reports a number, log it directly: their report is authoritative. Do NOT search the wearable cache to confirm it. Wearable sleep reaches the note on its own through the sync job.'
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, sleep, vault-write]
    category: health
---

# log-sleep

## How to log — read first

1. **The date is given** in the turn context (`[Current date …] Today = YYYY-MM-DD`, plus recent days). Use it exactly. Never run `date` or guess.
2. **Write only with `vault_log.py sleep`, run through `terminal`.** A guard blocks direct `patch` / `write_file` / `execute_code` edits to health fields. Log immediately, without a confirmation prompt, then relay the script's own confirmation line.

## When to Use

- `/sleep 7.5` → 7.5 hours
- `/sleep 7 quality 8` → 7 hours, quality 8/10
- "slept 6 hours" → 6 hours
- "got 7.5 last night, felt rough, 5/10" → 7.5 hours, quality 5

## Step-by-step

1. **Parse the input.** Hours: a number from 0 to 14, required; ask if it is outside that range. Quality: a whole number from 1 to 10, optional.

2. **Write it:**

   ```
   /usr/bin/python3 /home/hermes/.hermes/scripts/vault/vault_log.py sleep --hours <float> [--quality <1-10>] [--date YYYY-MM-DD]
   ```

   It replaces `sleep_hours` (it never adds), keeps every other field and the body, and creates the note from the template if it is missing. Pass `--date` only for an earlier night.

3. **Reply** with the line the script prints. It includes a flag against the example target of 7 hours.

## If the user asks what the wearable recorded

Only when they ask that and give no number of their own: read `~/.hermes/health/hae/last.json` once. If that night has no `sleep_analysis` total, say the wearable did not record it and stop. Do not search the raw files.

## Notes

- Sleep belongs to the date it ended, so last night's sleep goes on today's note.
- If the user gives only a quality ("slept badly, 4/10"), ask for the hours.
- A reported number counts as an estimate: a complete band night that syncs later may replace it. A number reported after the band's value is a correction, and it stays.
- Routine logs need no entry in the vault log.
