---
name: open-loops
description: 'Track, update and close open loops: things the user is waiting on, steps they owe, and plans with a condition ("if nothing by Friday, call them"). Use when the user answers a follow-up ("yes, they replied", "still nothing", "done"), mentions something to keep an eye on ("remind me to check on X", "I am waiting on Y for Z"), or asks what is open ("what am I waiting on", "open loops").'
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [assistant, follow-up, tracking]
    category: productivity
---

# open-loops

Hermes keeps a list of unfinished threads and checks on them. Change that list ONLY with the `loops.py` command, run through `terminal`. The file `00 - Dashboard/Open Loops.md` in the vault is a generated view of it: reading it is fine, editing it is blocked and would change nothing.

```
L="/usr/bin/python3 /home/hermes/.hermes/scripts/assistant/loops.py"
$L list                      # what is open (ids, who, next step, when it is looked at again)
$L add --title "<short name>" --kind waiting_on|my_move|conditional_plan [--who "<person>"] [--next-step "<what happens next>"] [--due YYYY-MM-DD] [--check-after YYYY-MM-DD]
$L update <id or distinctive fragment> [--next-step "…"] [--due YYYY-MM-DD] [--check-after YYYY-MM-DD] [--note "…"]
$L snooze <id or fragment> --until YYYY-MM-DD
$L close  <id or fragment> --evidence "<what finished it, in the user's words, with the date>"
```

The date is given in the turn context. Use it; never run `date`.

## When the user answers a follow-up

The turn may carry an "Assistant background" block listing follow-ups that have not been answered, each with a `[loop:<id>]` tag. If the message is a reply to one:

- It is settled ("they replied", "got it", "done") → `close <id> --evidence "<the user's words> (<today's date>)"`. Then answer in one line.
- Still waiting ("nothing yet") → `snooze <id> --until <the date the user names, else about 2 days out>`. Answer in one line and do not ask again.
- The plan changed ("I'll call them Friday instead") → `update <id> --next-step "…" --check-after <date>`.
- The user does not want it tracked ("drop it") → `close <id> --evidence "asked to drop it (<date>)"`.

If you cannot tell which loop is meant, run `list` and ask ONE short question. The command refuses an ambiguous fragment and lists the candidates; pick the id from that list.

## When the user mentions something new to track

Add it only when they state a wait, a step they owe, or a condition. Use their words for the title and the next step, and never invent a date.

- `waiting_on`: someone else has to do or send something. Put the person or organisation in `--who` exactly as the user said it.
- `my_move`: the user owes a concrete step by a date.
- `conditional_plan`: "if X has not happened by D, do Y". Put D in `--check-after` and Y in `--next-step`.

Confirm in one line: what you are tracking and when you will look at it again.

## Rules

1. Bookkeeping only. Do not send email, book anything or change the calendar from this skill. If a loop needs an action, say what the next step is and let the user decide.
2. Never close a loop on a guess. Closing needs what the user said or what you saw (for mail: sender, subject, date).
3. Say what you checked and what you could not. "I searched your inbox for mail from them since Monday and found nothing" is fine. "They have not replied" claims more than you know.
4. At most one question per reply.
5. Do not bring up open loops in an unrelated conversation. The background block is context, not a list to recite.
