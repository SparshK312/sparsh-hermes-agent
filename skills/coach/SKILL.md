---
name: coach
description: Answer coaching questions about training, eating, sleep and progress, grounded in the user's logged data. Triggers on "/coach", "coach me", "how am I doing", "how's my progress", "what should I focus on", "review my week", "am I on track", and on replies to a coach check-in. Passes the message to the coach engine (which loads the Profile, Training Plan, Coach Memory and a computed evidence packet) and relays its answer. Do NOT analyse the data yourself.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, fitness, coaching]
    category: health
---

# coach

## When to Use

When the user asks for judgment about their training, eating, sleep, bodyweight or progress, or
replies to a message the coach sent. Examples:

- "/coach" · "coach me" · "how am I doing this week?"
- "what should I focus on?" · "am I on track?"
- "review this session" · "how should I run this lift?"
- a reply to a check-in, such as "no time this week" or "what should dinner be?"

Do NOT use it for logging (use the log-* skills) or for a plain read-out of today's numbers
(use `today-summary`). If the user asks for advice on a workout, use this skill even if they also
mention sets and weights.

## How it works

`coach.py --mode chat` loads the Profile, Training Plan, Coach Memory and an evidence packet
computed in code (training volume, progress per lift, nutrition, sleep and recovery, bodyweight
trend). It then writes the reply from those numbers.

## Step-by-step

1. **Pass the user's message to the coach through a temp file.** Use the `write_file` tool. Do not
   use a heredoc or `python3 -c`: those trigger a command approval prompt.

   ```
   # 1) write_file  →  /tmp/coach_msg.txt   (the user's exact message)
   # 2) then:
   /usr/bin/python3 /home/hermes/.hermes/scripts/fitness/coach.py --mode chat --message-file /tmp/coach_msg.txt
   ```

2. **Relay the output as it is.** Do not summarise, rewrite or add to it.

3. If the command fails or prints nothing, read `07 - Health/Coach Memory.md` and the day's note,
   answer briefly from those, and say that the coach engine did not run.

## Notes

- The engine never writes to the food or workout records, and it checks its numbers against the
  evidence packet. Prefer its output to your own analysis.
