---
name: trends
description: Render health cards and send them to Telegram on demand. The morning card covers last night's sleep, recovery and yesterday's activity; the weekly review compares this week with the one before; the monthly calendar shows sleep, steps, training and food heatmaps. Triggers on "/trends", "show my trends", "show my charts", "how was my week", "show my month", "sleep trend", "steps trend", "recovery trend", "resend the morning card". The script renders and sends the photos. Do NOT compute the data yourself. Read-only on the vault.
version: 2.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, fitness, visual, trends]
    category: health
---

# trends

## When to Use

The user wants to see their health data as a chart. For today's numbers as text, use `today-summary`. For advice, use `coach`.

## What to do

The script renders the images and sends them. You do not read metrics.csv or compute averages.

1. Pick the card:
   - **morning**: "morning card", "last night", "how did I sleep"
   - **week** (the default): "trends", "charts", "this week", "sleep / steps / recovery trend", "HRV"
   - **month**: "this month", "calendar", "last month" (add `YYYY-MM` for a specific month)

2. Run one of:

   ```
   bash /home/hermes/.hermes/scripts/health_cards.sh morning
   bash /home/hermes/.hermes/scripts/health_cards.sh week
   bash /home/hermes/.hermes/scripts/health_cards.sh month
   bash /home/hermes/.hermes/scripts/health_cards.sh month 2026-01
   ```

3. `{"wakeAgent": false}` means the cards were sent. Reply with one short line, such as "Sent your week." Do not restate the numbers.

4. If it prints "health card failed", say so and point to `~/.hermes/health/fitness.log`.

## Notes
- Data comes from `07 - Health/Metrics/metrics.csv` and from the food, weight and workout logs. A day with no data shows as a gap, not a zero.
- Two wearables can measure HRV differently (RMSSD and SDNN). The cards never mix the two.
- For muscle coverage use `muscle-map`. For today's food use `nutrition-card`.
