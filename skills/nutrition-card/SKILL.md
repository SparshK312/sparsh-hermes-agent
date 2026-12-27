---
name: nutrition-card
description: Render a nutrition card and send it to Telegram, on demand. The DAILY fuel card (calories, macros, meal timeline, water) triggers on "/fuel", "fuel card", "calories today", "how am I eating", "what have I eaten", "show my macros", "food card". The WEEKLY report (7 days of calories and protein, average macro split) triggers on "week in food", "weekly nutrition", "weekly calories", "weekly macros". The script renders and sends the photo. Do NOT compute the numbers yourself. Read-only on the vault.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, nutrition, visual]
    category: health
---

# nutrition-card

Two cards, both rendered and sent by a script. You never read the Food Log or add up totals.

## When to Use

- **Daily fuel card:** `/fuel`, "calories today", "what have I eaten", "show my macros"
- **Weekly report:** "week in food", "weekly nutrition", "weekly macros"

If it is unclear which one the user wants, send the daily card.

## What to do

1. Run the matching command:

   ```
   bash /home/hermes/.hermes/scripts/fuel_card.sh     # daily
   bash /home/hermes/.hermes/scripts/week_food.sh     # weekly
   ```

2. No output means the card was sent, or that nothing was logged for that period. If you know the log
   is empty, say there is nothing to show yet. Otherwise reply with one short line, such as "Sent your
   fuel card." Do not repeat the numbers.

3. If it prints a `⚠️ … failed` line, say that it failed and point to `~/.hermes/health/fitness.log`.

## Notes
- The daily card covers today. The weekly report covers the last 7 days.
- Bars are drawn against the targets set in `nutrition_card.py`. The shipped values are examples
  (2,500 kcal, 150 g protein, 2.5 L water).
