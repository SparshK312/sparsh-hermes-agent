---
name: log-water
description: Log water for daily hydration tracking. Triggers on messages like "drank a bottle", "had water", "/water 500", or any natural mention of drinking water. Adds to the water_l (litres) field in today's daily note. The default is 500 ml, one typical bottle, when no amount is given.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, hydration, vault-write]
    category: health
---

# log-water

## How to log — read first

1. **The date is given** in the turn context (`[Current date …] Today = YYYY-MM-DD`, plus recent days). Use it exactly. Never run `date` or guess.
2. **Write only with `vault_log.py water`, run through `terminal`.** A guard blocks direct `patch` / `write_file` / `execute_code` edits to health fields. Log immediately, without a confirmation prompt.

## When to Use

- `/water` or "drank a bottle" → 500 ml
- `/water 750` → 750 ml
- `/water 1L` → 1000 ml
- "had 2 cups of water" → 500 ml (about 250 ml each)

Do **not** use it for coffee, juice, milk or shakes. Those go to `log-food`.

## Step-by-step

1. **Parse the amount.** `<n>` and `<n>ml` are millilitres. `<n>L` is litres. A bare small number such as `2` is unclear: ask whether it means litres or cups.

2. **Write it:**

   ```
   /usr/bin/python3 /home/hermes/.hermes/scripts/vault/vault_log.py water --ml <amount>   # or --liters <n>
   ```

   It adds to `water_l`, keeps every other field and the body, and creates today's note from the template if it is missing. Pass `--date YYYY-MM-DD` only for an earlier day.

3. **Reply** with the line the script prints: `💧 +<amount>L. Today: <total>L / 2.5L target.` The 2.5 L target is an example set in `vault_log.py`.

## Notes

- Several logs in one day add up. The script has no "set to" command, so if the user says they miscounted, tell them the current total and ask them to correct `water_l` in the note.
- Water is not checked for duplicates. Do not run the command again if it already printed its line.
- Just after midnight, "today" may mean the day that just ended. Ask if it is unclear.
- Routine logs need no entry in the vault log.
