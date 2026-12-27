---
name: week-summary
description: Reply with a 7-day health summary in text, with averages for calories, protein, water and sleep, the weight change, and the number of workouts. Triggers on "/week_summary", "/week", "weekly summary", "/rollup", "📅 Week". Reads the past 7 daily notes and compares them with the targets. The vault is the only source; do NOT call the food-tracker MCP tools. Read-only.
version: 1.1.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, summary, weekly, dashboard]
    category: health
---

# week-summary

## When to Use

`/week`, `/week_summary`, "weekly summary", "show me the past 7 days", or the "📅 Week" button. This skill never writes to the vault. For charts, use `trends`.

All numbers come from the frontmatter of `04 - Daily Notes/<date>.md`. Never call `mcp_food_tracker` tools for this: they keep a separate database that does not match the vault.

## Step-by-step

1. **Dates.** Take today from the turn context. The window is today plus the 6 days before it.

2. **Read** each daily note that exists, and count how many you read.

3. **Work out,** using only days that have a value:
   - averages of `kcal`, `protein_g`, `water_l`, `sleep_hours`
   - first and last `weight` in the window, and the difference
   - number of days with a `lifted` value, and with `vitamins_taken: true`
   - number of days with at least one health field

4. **Reply.** The targets shown are examples; use the ones in `07 - Health/Profile.md`, and `sessions_per_week` from `07 - Health/Training Plan.md`.

   ```
   📅 Past 7 days (<start> → <end>)
   days logged   <n>/7
   🔥 kcal avg   <X>/2500  (<%>)
   🥩 protein    <X>g/150  (<%>)
   💧 water      <X>L/2.5  (<%>)
   😴 sleep      <X>h avg  (target 7h)
   ⚖️ weight     <first> → <last> lb  (<±X.X>)
   🏋️ workouts   <n>/<sessions_per_week>
   💊 vitamins   <n>/7 days
   ```

5. **Add one or two lines of reading, at most:**
   - fewer than 5 days logged → say the averages rest on <n> days
   - weight → compare the change with the goal rate in `07 - Health/Coach Memory.md`, if there is one
   - workouts below plan → say how many sessions are left

## Pitfalls

1. **Nothing logged.** Say so, and suggest describing a meal to start.
2. **One weight value.** Show it without a change.
3. **Averages hide single days.** If one day is far from the rest, name it.
4. **Rolling window.** This is the last 7 days, not Monday to Sunday.
