---
name: log-food
description: 'Log ANY meal, snack or shake: a text description ("had eggs and toast", "lunch was a chicken sandwich"), a photo of a meal with or without a caption, a keyboard tap ("🍽️ Log meal"), or a command ("/log_food <desc>"). For a photo, call vision_analyze first to identify the items, then follow the same flow. Writes the meal to 07 - Health/Food Log/<date>.md AND adds it to the daily-note totals (kcal, protein_g, carbs_g, fat_g) with one command, then shows the breakdown without a confirmation step. NEVER save a meal only in the daily note''s ## Notes section. The vault is the only record: do NOT use the food tracker''s log_food / get_daily_log / get_summary / set_goals / delete_entry tools.'
version: 1.5.1
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, food, nutrition, vault-write, mcp, vision]
    category: health
    requires_toolsets: [food-tracker]
---

# log-food

Log what the user ate into the vault, quickly and the same way every time. `vault_log.py food`, run through `terminal`, writes the Food Log file and the daily-note totals in one go.

## The flow, in order

1. **Date.** The turn context gives it: `[Current date] Today = YYYY-MM-DD …` plus recent days. Use that string. Never run `date`, never guess.
2. **Items.** Split the message into meals, and each meal into items named `<amount> <food>` and nothing else: `"2 eggs"`, `"0.5 chicken bowl"`, `"1 protein shake"`. No notes in the name (no `(half)`, `x3`, `~250g`); where it came from goes in `--source`. The meal type is `breakfast`, `lunch`, `dinner`, `snack` or `shake`: use the user's word, else the time of day (5–10 AM breakfast, 11 AM–2 PM lunch, 5–9 PM dinner, otherwise snack). If the user taps "🍽️ Log meal" with nothing else, ask what they ate.
3. **Saved foods first, ONE call for every item in the message:**
   ```
   /usr/bin/python3 /home/hermes/.hermes/scripts/vault/food_pantry.py resolve --item "2 eggs" --item "1 protein shake" --item "..."
   ```
   `hits` are numbers from earlier logs, already scaled: reuse them. Keep the unit the user said (`200 g rice` and `1 cup rice` are stored separately). A `"match":"fuzzy"` hit is still used, but name it in the reply so a wrong match gets caught; a fuzzy hit for a different place, brand or size is a miss. `misses` go to step 4. On `{"error": "pantry-unreadable"}`, treat everything as a miss, log normally, and say so in one line. Never read `pantry.json` by hand.
4. **Look up ONLY the misses, at most one lookup per miss.** Anything step 3 resolved is settled.
   - A readable nutrition label in a photo beats any lookup: use its numbers.
   - A named restaurant, chain or branded product: ONE `web_search` for its published numbers (`"<place> <dish> nutrition calories protein"`), and say that you used them. If the search gives only part of the numbers, fit your estimate to that part. Do not rebuild the dish from generic ingredients.
   - Anything else: the `mcp_food_tracker.search_food` tool with `query=<item>`. It is a tool, not a Python module: never import it or call it from `terminal`. For a dish with no clean match, look up its main parts (at most three).
   - If the lookup gives no numbers, estimate that item, mark it `estimated`, and say which part was estimated. Do not keep searching for the same item.
5. **Write. One `terminal` call for the whole message.** One command per meal, chained with `&&` when the message holds several meals, with any supplement and water commands in the same chain:
   ```
   /usr/bin/python3 /home/hermes/.hermes/scripts/vault/vault_log.py food \
     --meal-type <breakfast|lunch|dinner|snack|shake> \
     --kcal <total> --protein <g> --carbs <g> --fat <g> \
     --item "<amount food>|<kcal>|<protein>|<carbs>|<fat>" \
     --item "<amount food>|<kcal>|<protein>|<carbs>|<fat>" \
     --source "<pantry | template:name | mcp:food-tracker | web:<place> | vision | estimated>" \
     --coach [--time "1:30 PM"] [--date YYYY-MM-DD]
   ```
   - Pass every item with its macros, because that is what fills the saved foods for next time. The totals you pass win over the items.
   - **Times.** One meal eaten just now: leave `--time` off. **When one message holds several meals, give each its own `--time`**: the time the user said, else a typical time for that meal, and say in one line that the times are your guess. Without this they would all be stamped the same minute, and two identical ones (two coffees) would be treated as one.
   - `--date` defaults to today; pass it for any other day. Pass `--coach` for today's meals: it adds a line on how the day is tracking.
   - Supplements and water have their own commands:
     ```
     /usr/bin/python3 /home/hermes/.hermes/scripts/vault/vault_log.py vitamins --supplements "supplement-a, supplement-b" [--date YYYY-MM-DD]
     /usr/bin/python3 /home/hermes/.hermes/scripts/vault/vault_log.py water --ml 500 [--date YYYY-MM-DD]
     ```
     (`water` takes `--ml` or `--liters`. A glass with no amount given = 500 ml.)
   - **If the chain stops partway** (an error, not a `↩︎` line), the commands before it are already written. Fix and re-run only the ones that did not print their `✓` / `💧` / `💊` line. Water is not checked for duplicates, so never re-run a water command that already printed.
6. **Reply** with the breakdown per item, then the running total and any coach line as the script printed them (for several meals, only the last one):
   ```
   🍽️ Logged <meal_type> · <H:MM AM/PM>
     • <item> — <kcal> kcal / <P>g P / <C>g C / <F>g F
   Total: <kcal> kcal · <P>g protein · <C>g carbs · <F>g fat  (<source>)
   ```
   For several meals, send one combined reply. Do the arithmetic yourself; never use `execute_code` or `python3 -c` to add up macros.

## Rules

- **No confirmation step.** Log, then show the breakdown; the user corrects it if it is off. Ask ONE short question only when you cannot tell what the item is or roughly how much. If the user says a photo or more detail is coming, wait for it and log once.
- **Only log food that has been eaten.** A plan, a question, or a photo of a menu is not a meal. A photo of a plate or packaged food with no caption counts as eaten: log it with the meal type from the time of day and say so. "I ate half, I'll have the rest later" means log half now (`0.5 <dish>`) and say that the rest is not logged yet. When the user says they finished it, log the same dish at the remaining fraction, with the same numbers.
- **Food reaches the vault only through `vault_log.py`.** Do not `patch`, `write_file`, `execute_code` or `python3 -c` the daily note, the Food Log or the saved foods; a guard rejects it. To see a day, use `vault_log.py meals --date <date>` (index, time, type, kcal, protein).
- **One MCP tool only: `search_food`.** The others write to a separate database that does not match the vault.
- **Corrections.** Last meal of that day: `vault_log.py undo-last-meal [--date <date>]`, then log it again with its original `--time`. Any other meal: `vault_log.py meals --date <date>`, then `vault_log.py remove-meal --index N --date <date>`, then log that meal again with its original `--time`. A partial change ("only 2") keeps the other items. A time-only change logs the same macros with the new `--time`. Wrong day: remove it there and log it again with `--date`. If the meal's items and macros are not in this conversation, read that day's Food Log file once before removing it.
- **Duplicates.** The script refuses an identical meal within 20 minutes and prints `↩︎ Already logged…`: relay that, and do not retry or change values. Use `--force`, or separate `--time` values, only when the user reported a real repeat (two coffees). If they send a meal from earlier today again, ask whether it is a correction or an addition.
- **Past days.** "Yesterday", "last night", a recap of a whole day: split it into meals and log each on its date with its own `--time`. After midnight, "today" is the new date.
- **Estimating.**
  - "Had eggs" = 2.
  - A restaurant dish that comes with sauce or sides: estimate the full dish as served, and mark it `estimated`.
  - "Full plate", "loaded", "heaping": about 30–50% above a standard serving. Do not ask first.
  - Shared food in a photo does not count unless the user says they ate it.
  - If the user says an estimate feels large, move to the smaller plausible amount and keep the same foods.
  - If the lookup tool is down, estimate, mark it `estimated (MCP down)`, and log anyway.
- **Numbers.** kcal, protein, carbs and fat are whole numbers; water is litres to one decimal.
- **Log entries.** None for a normal meal. For a correction to a past day: `/usr/bin/python3 /home/hermes/.hermes/scripts/vault/log_append.py update "log-food" "<what was corrected, which date>"`.

## Named meals

When the user names a saved meal and not its items ("the usual breakfast") and step 3 misses it, look for a file with that name in `07 - Health/Meal Templates/` and use its items and macros, with `--source "template:<name>"`.

Do **not** use this skill for plain water (`log-water`), supplements with no food (`log-vitamins`), listing templates (`meal-templates`), or notes about food that has not been eaten.
