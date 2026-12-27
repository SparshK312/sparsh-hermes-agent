# Hosting

How to run an assistant like this on a small server and reach it from your phone. Steps 1 to 4 set up [Hermes Agent](https://github.com/NousResearch/hermes-agent), the open-source project that does the chat, the scheduling and the tool calls. Step 5 adds this repo on top.

If you only want a spoken brief of your email and the news, skip all this and use [`examples/audio-brief`](../examples/audio-brief).

## What runs where

```mermaid
flowchart LR
  P[Phone<br/>Telegram app] <--> T[Telegram servers]
  T <--> G
  subgraph S[Small Linux server]
    G[Hermes Agent<br/>chat, tools, scheduler] --> R[Scripts in this repo<br/>brief, inbox, reminders]
    R <--> V[(Markdown notes)]
    W[Watchdog<br/>systemd timer] -. restarts .-> G
  end
  G --> M[Claude API]
  R --> M
  V <--> O[Obsidian Sync<br/>laptop and phone]
```

The model runs at the provider, not on the server or the phone. The server only needs to stay on and make web requests, so a cheap one is enough.

By default Hermes Agent uses long polling: the server asks Telegram for new messages. That means no domain, no certificate and no open port for the chat.

## What it costs

| | |
|---|---|
| Server | 2 vCPU, 4 GB RAM and 40 GB disk is plenty. Hetzner lists that size at about €6 a month (December 2026). |
| Model | Pay per use. It depends on how much you chat, so set limits first (see [Spending limits](#spending-limits)). |
| Telegram | Free |
| Obsidian Sync | Optional. Git or no sync at all also works. |

## 1. Server

Create an Ubuntu 24.04 server with your SSH key on it. As root:

```bash
apt-get update && apt-get upgrade -y
apt-get install -y git curl ufw python3-venv ffmpeg
ufw allow OpenSSH && ufw --force enable
adduser --disabled-password --gecos "" hermes        # no sudo: the agent stays confined
install -d -m 700 -o hermes -g hermes /home/hermes/.ssh
install -m 600 -o hermes -g hermes /root/.ssh/authorized_keys /home/hermes/.ssh/
timedatectl set-timezone America/New_York            # yours
```

## 2. Hermes Agent

Log in as `hermes`. The installer is the project's own, so read it first if you prefer:

```bash
curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh | bash
source ~/.bashrc
hermes doctor
```

Put your model key in `~/.hermes/.env` as `ANTHROPIC_API_KEY=...`, then run `chmod 600 ~/.hermes/.env`.

## 3. Telegram

1. Message [@BotFather](https://t.me/BotFather), send `/newbot`, and copy the token.
2. Get your numeric id from a bot like [@userinfobot](https://t.me/userinfobot).
3. Run `hermes gateway setup`, pick Telegram, and enter both. Or add them to `~/.hermes/.env` yourself:

```
TELEGRAM_BOT_TOKEN=...
TELEGRAM_ALLOWED_USERS=123456789     # only this person can use the bot
TELEGRAM_HOME_CHANNEL=123456789      # where scheduled messages go
```

Set `TELEGRAM_ALLOWED_USERS` before you start. The bot can run commands on your server, so nobody else should be able to talk to it.

**Voice.** Hermes Agent transcribes voice notes you send. It can also answer out loud; see its [voice docs](https://hermes-agent.nousresearch.com/docs/user-guide/features/tts).

## 4. Keep it running

As root, install the gateway as a system service so it starts at boot:

```bash
H=/home/hermes/.local/bin/hermes
$H gateway install --system --run-as-user hermes
$H gateway start --system
$H gateway status --system
```

Message your bot. If it answers, the base is done.

## 5. Add this repo

You can copy single files, or deploy the whole thing. These are the parts, and they don't depend on each other much:

| Part | Files | Needs |
|---|---|---|
| Morning brief | `scripts/hae/health_morning_brief_gate.py` | A notes folder with a daily note. Sleep data and inbox are optional. |
| Inbox read | `scripts/email/email_triage.py` | Gmail access through Hermes Agent's `google-workspace` skill (see below) |
| Watchdog | `scripts/monitor/hermes_watchdog.sh`, `install_watchdog.sh` | systemd |
| Spending limit | `plugins/spend-guard` | Switching it on (see below) |
| Food, workout and sleep logging | `skills/`, `scripts/vault/` | A notes folder |

By hand, scripts go in `~/.hermes/scripts/` and plugins in `~/.hermes/plugins/`. The settings each script reads are listed in [`.env.example`](../.env.example); they go in `~/.hermes/.env` on the server. Set `HERMES_TIMEZONE` there first, for example `HERMES_TIMEZONE=Europe/London`, or dates and schedules will follow New York.

### Deploying the whole thing

`scripts/deploy.sh` runs on your laptop. It runs the tests, pushes, pulls on the server, copies the files into place and restarts the bot.

1. Fork this repo. Clone your fork on your laptop, and again on the server at `/home/hermes/sparsh-hermes-agent`.
2. On your laptop, set up the tests and your settings:

```bash
python3 -m venv .venv-tests && .venv-tests/bin/pip install pytest pyyaml
cp .env.example .env && chmod 600 .env      # fill in the Deploy section at the bottom
./scripts/deploy.sh --help
./scripts/deploy.sh
```

The restart step logs in as root over SSH. If you'd rather restart by hand, use `--no-restart`.

A normal deploy also installs an example system prompt and an example instructions file for the notes folder. Change `config/SOUL.public.md` (save it as `config/SOUL.md`) and `vault-context/.hermes.md` to fit you.

### Switch on the plugins and skills

Hermes Agent ignores plugins and outside skill folders until its config names them. **Copying the files is not enough: until you do this, the spending limit and the write guard do nothing.** As `hermes` on the server:

```bash
hermes plugins enable spend-guard          # also: vault-write-guard, turn-context, assistant-context
hermes plugins list                        # check that they show as enabled
```

For the skills, add the repo's folder to `~/.hermes/config.yaml`:

```yaml
skills:
  external_dirs:
    - /home/hermes/sparsh-hermes-agent/skills
```

Then restart the gateway. The deploy script warns you about anything that is still switched off.

### Gmail and Calendar

The inbox read and the brief use Hermes Agent's own `google-workspace` skill to sign in. Ask your bot to set it up, or follow the skill's instructions. By default it asks Google for permission to send and change mail as well as read it. The scripts here only read, but the agent could use the rest, so remove the Gmail `send` and `modify` scopes from the skill's `setup.py` before you sign in if you don't want that.

### Schedules

Hermes Agent has its own scheduler. A script job runs without the model, sends whatever the script prints, and stays quiet if it prints nothing. To see it work, as `hermes`:

```bash
printf '#!/bin/sh\ndf -h / | tail -1\n' > ~/.hermes/scripts/disk.sh && chmod +x ~/.hermes/scripts/disk.sh
hermes cron create "0 9 * * *" --no-agent --script disk.sh --deliver telegram --name disk-space
hermes cron list
```

[`config/cron_additions.json`](../config/cron_additions.json) lists the jobs used here. Most of them send their own message or only write to the notes, so they print nothing. To use them, stop the gateway, add the entries you want to the `jobs` list in `~/.hermes/cron/jobs.json`, and start it again.

### Optional services

Each of these has its settings and warnings at the top of the file.

| What | File | Install |
|---|---|---|
| Watchdog | `scripts/monitor/install_watchdog.sh` | Run it on your laptop from the repo folder. It uses the Deploy settings in `.env` and root SSH. |
| Dashboard | `config/hermes-dashboard.service` | As root, copy it to `/etc/systemd/system/`, then `systemctl enable --now hermes-dashboard` |
| Apple Health receiver | `config/hae-ingest.service` | Put `HAE_INGEST_TOKEN` in `~/.hermes/hae-ingest.env` first, then the same steps |
| Food lookup | `config/mcp_servers.yaml` | Merge it into `~/.hermes/config.yaml` with a free USDA key |

## Spending limits

Set a hard monthly limit in your model provider's console first. That one works even if everything here is broken. On top of it, `plugins/spend-guard` pauses the chat at a daily and a monthly dollar amount once you switch it on, and `scripts/assistant/llm.py` has a separate daily limit for the scripts. If the spend can't be read, the chat guard lets messages through and logs it, which is one more reason for the limit at the provider.

## Security notes

- The two small web servers in this repo (wearable data and the dashboard) listen on `127.0.0.1` only. To reach them from another device, use a private network such as [Tailscale](https://tailscale.com) rather than opening a port.
- Keep keys in `~/.hermes/.env`, never in the repo.
- Email and web pages are untrusted text. Give the agent read-only access where you can, and keep command approvals on.
- Turn on your provider's backups. The notes and the agent's memory live on this one server.

## If the bot goes quiet

```bash
systemctl status hermes-gateway
journalctl -u hermes-gateway -n 50
```

A service can show as running while it no longer receives messages. That is the case [`hermes_watchdog.sh`](../scripts/monitor/hermes_watchdog.sh) is for: it reads the connection state the gateway records, restarts it a limited number of times, and tells you when it gives up. If the gateway never notices that it was cut off, the watchdog can't either.
