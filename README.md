# Hermes: a personal assistant on a small server

I text it on Telegram like I'd text a person. It keeps my notes, reads my inbox in the morning, tells me what the day looks like, and remembers what I'm waiting on. It runs around the clock on a small cloud server, so it works from any phone and doesn't care whether my laptop is open.

It's built on [Hermes Agent](https://github.com/NousResearch/hermes-agent), an open-source project that handles the Telegram chat, the scheduling and the tool calls. This repo is what I built on top: the morning brief, the inbox read, the follow-ups, the logging, and the parts that keep it running when nobody is watching.

This is the public version of a private repo I've been building and using every day since June 2026 (261 commits so far). The history stays private because it's full of my own notes and health data.

```mermaid
flowchart LR
  P[Phone<br/>Telegram] <--> G
  subgraph S[Small Linux server]
    G[Hermes Agent<br/>chat, tools, scheduler] --> R[This repo<br/>brief, inbox, follow-ups, logging]
    R <--> V[(Markdown notes)]
    W[Watchdog] -. checks and restarts .-> G
  end
  G --> M[Claude API]
  R --> M
```

## Where to start

| If you want | Go to |
|---|---|
| **A spoken brief of your email and the news** | [`examples/audio-brief`](examples/audio-brief): one file, no Hermes Agent needed, with a [sample to listen to](examples/audio-brief/sample-brief.mp3) |
| **To host your own assistant** | [`docs/HOSTING.md`](docs/HOSTING.md): server, Telegram, scheduling, costs, security |
| **To see how the morning brief works** | [`scripts/hae/health_morning_brief_gate.py`](scripts/hae/health_morning_brief_gate.py) |
| **To see how it stays up** | [`scripts/monitor/hermes_watchdog.sh`](scripts/monitor/hermes_watchdog.sh) |

## What it does

- **Morning brief.** Sleep, calendar, tasks and inbox in one message. It waits for last night's sleep data to arrive, up to a cutoff.
- **Inbox read.** Goes through new mail (the script only searches and reads), drops the noise, and picks out what needs a reply or has a deadline.
- **Follow-ups.** It pulls unfinished things out of my notes ("waiting on Sam for the quote, check Friday") and keeps a list. An hourly check looks for an answer before it asks me anything. This part still runs in test mode, where it records what it would have sent.
- **Logging by text, voice or photo.** A sentence or a picture of a meal becomes structured data in the notes. Hermes Agent transcribes the voice notes, and replies are text.
- **Wearable data.** Sleep, steps and heart rate from a Fitbit and an iPhone, merged into one daily record.

An example of the morning message, with invented data:

> **Morning. 7h 10m of sleep, right around your average.**
>
> The design review moved to 2:30 PM, which leaves the morning clear. Priya needs the latency numbers before noon, so do that first.
>
> Marcus will take your Thursday shift if you cover Sunday. He needs an answer today.
>
> The library book is due tomorrow.

## The hard part: trusting it

Getting a model to write a nice message is easy. The work was in making it safe to rely on.

**It shouldn't make things up.** The brief starts from facts collected by code. After the model writes it, a second model pass lists the sentences those facts don't support, and code removes them. If the draft can't be checked, or too much of it fails, a plain template goes out instead. Follow-up messages are also checked in code: a number, a date or a name that isn't in the facts gets the wording rejected. Neither check is perfect. The second pass is still a model, and the name check can't tell a name from any other word at the start of a sentence.

**It shouldn't go quiet.** A service can look healthy to systemd while it no longer receives any messages. The watchdog reads the connection state the bot records, restarts it if it has been disconnected too long, limits how often it may do that, and treats "I can't tell" as something to report. It relies on the bot noticing that it was cut off.

**It shouldn't run up a bill.** The chat pauses at a daily and a monthly dollar limit, and says so without a model call. Every script that uses the model goes through one client with its own daily limit. These are a second line: the hard limit belongs in the provider's console.

**It shouldn't nag.** Coaching and follow-up messages share a daily cap, quiet hours, and a limit on how often the same thing can come up. The fixed lunch and evening reminders sit outside the cap, and stay silent when there is nothing to say.

**It shouldn't damage the notes.** Logged data goes through one script that validates it. A plugin blocks the model's file-editing tools on the food and workout logs and asks me before a large deletion on the main pages. It doesn't cover shell commands, so it stops mistakes, not a determined agent. A log file that looks corrupt is refused, never treated as empty.

## Layout

```
examples/audio-brief/   self-contained inbox-to-audio example
docs/HOSTING.md         setting up a server, step by step
scripts/
  hae/                  wearable sync (Health Auto Export app, Fitbit) and the morning brief
  email/                read-only inbox read
  assistant/            follow-ups, message limits, wording checks, model client
  vault/                the script that writes to the notes, daily note setup
  fitness/              coaching messages, charts, weekly cards
  monitor/              watchdog, cost monitor, sync check, database snapshots
  dashboard/            a small private status page
  cron/                 thin wrappers the scheduler runs
  patch/  setup/        small fixes to the runtime, one-time setup
plugins/                write guard, spending limit, context added to each message
skills/                 instructions the assistant follows for each kind of request
config/                 example schedules, services and persona
tests/                  unit tests, see tests/README.md
```

## Tests

```bash
python3 -m venv .venv-tests && .venv-tests/bin/pip install pytest pyyaml
.venv-tests/bin/python -m pytest tests -q
```

About 370 tests, with no network, keys or server needed. [tests/README.md](tests/README.md) covers the other suites and what isn't tested. The audio example has its own.

## Good to know

- This is a working personal setup, cleaned up for sharing. Paths such as `/home/hermes` and the note headings match my server, so expect to change them.
- All names, messages and numbers in the examples and tests are invented.
- It sends notes, email text and health summaries to a model provider, and messages through Telegram. [PRIVACY.md](PRIVACY.md) says what goes where.
- The code is under the [MIT license](LICENSE). Credit for the muscle chart artwork is in [NOTICE.md](NOTICE.md).
