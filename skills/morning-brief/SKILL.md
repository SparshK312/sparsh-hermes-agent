---
name: morning-brief
description: Refresh the wearable data and send the morning brief (sleep and recovery, schedule, tasks, this week) to Telegram, on demand. Triggers on "brief", "my brief", "morning brief", "send my brief", "refresh my brief", "sync my sleep", "did my sleep sync". Runs the brief script with --force, which pulls the latest data and sends the brief itself. Do NOT compose the brief yourself.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, brief, sleep]
    category: health
---

# morning-brief

## When to Use

The user wants the morning brief now, for example after last night's sleep has finally synced:
- "brief", "send my brief", "refresh my brief"
- "sync my sleep", "did my sleep sync"

## What to do

The script pulls the data and sends the brief. You do not read files or write the brief.

1. Run exactly:

   ```
   /usr/bin/python3 /home/hermes/.hermes/scripts/health_morning_brief_gate.py --force
   ```

2. `{"wakeAgent": false}` means the brief was sent. Reply with one short line, such as "Sent your
   brief." Do not repeat its contents.

3. Any other output is an error or the unsent brief text. Say that it did not send cleanly and point
   to `~/.hermes/health/hae/sync.log`.

## Notes
- `--force` ignores the once-a-day limit, so it always sends again with the newest data.
- If sleep still shows as "not synced", the data has not reached the server yet. That depends on when
  the phone or band uploads, not on this skill.
