---
name: muscle-map
description: Render the muscle-coverage card (front and back heat map plus a short read) and send it to Telegram, on demand. Triggers on "/muscle_map", "muscle map", "muscle coverage", "coverage card", "what have I trained", "what muscles did I hit", "show my heatmap", "what should I hit next". The script renders and sends the photo. Do NOT compute or describe the data yourself. Read-only on the vault.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, fitness, visual]
    category: health
---

# muscle-map

## When to Use

The user wants to see which muscles this week's training covered. Examples:
- `/muscle_map`, "muscle map", "coverage card"
- "what have I trained this week", "what should I hit next"

## What to do

The script renders an image and sends it. You do not read the workout files or compute volume.

1. Run exactly:

   ```
   bash /home/hermes/.hermes/scripts/fitness_report.sh
   ```

2. Exit 0 with `{"wakeAgent": false}` means the photo was sent. Reply with one short line, such as
   "Sent your muscle map." Do not restate the analysis.

3. A non-zero exit means it failed. Say so and point to `~/.hermes/health/fitness.log`.

## Notes
- The default window is the last 7 days of logged workouts.
- The weekly report job can send the same card on a schedule.
