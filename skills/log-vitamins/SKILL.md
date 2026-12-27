---
name: log-vitamins
description: 'Log that the user took their daily supplements. Triggers on "/vitamins", "took my vitamins", "did my supplements", "took my morning stack". Reads the list in 07 - Health/Supplements.md, records in the daily note that the stack (or named items) was taken, and replies with a confirmation. Not for prescription medication.'
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, supplements, vault-write]
    category: health
---

# log-vitamins

## How to log — read first

1. **The date is given** in the turn context (`[Current date …] Today = YYYY-MM-DD`, plus recent days). Use it exactly. Never run `date` or guess.
2. **Write only with `vault_log.py vitamins`, run through `terminal`.** A guard blocks direct `patch` / `write_file` / `execute_code` edits to health fields. Log immediately, without a confirmation prompt, then relay the script's own confirmation line.

## When to Use

- `/vitamins` or "took my vitamins" → the full daily stack
- "took supplement A and supplement B" → those items only

Do **not** use it for prescription medication. This project has no flow for that.

## Step-by-step

1. **Read the list** in `07 - Health/Supplements.md`. Expected shape:
   ```
   ## Daily Stack
   - Supplement A — <dose>, morning
   - Supplement B — <dose>, any time
   ```
   If the file does not exist, reply: "No supplements list found at `07 - Health/Supplements.md`. Add your daily stack there first." Do not create it or guess what belongs in it.

2. **Decide what to log.**
   - A general message ("took my vitamins") → every item in the daily stack.
   - Named items, or a photo of a bottle → match them to the list and log only those. For a bottle, use the product name, not each ingredient on the label.
   - An item that is not on the list → log it, and say that it is not on the list.

3. **Write it:**

   ```
   /usr/bin/python3 /home/hermes/.hermes/scripts/vault/vault_log.py vitamins [--supplements "supplement-a, supplement-b"] [--date YYYY-MM-DD]
   ```

   It sets `vitamins_taken: true`, adds the names to `supplements_today`, and keeps everything else in the note. Leave `--supplements` out to mark the whole stack as taken. Pass `--date` only for an earlier day.

4. **Reply** with the line the script prints. For a partial log, add what is left from the daily stack.

## Notes

- A second log on the same day adds to the list. It does not duplicate items.
- If a short name could match two items, ask.
- Only yes or no is tracked, not the time of day.
- Routine logs need no entry in the vault log.
