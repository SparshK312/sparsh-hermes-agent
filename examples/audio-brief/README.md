# Audio brief

Reads your new email and the news, writes a short spoken brief, and sends it to you on Telegram as an audio file in time for the commute. It runs on a small Linux server, so the phone only needs the Telegram app.

```
inbox (read-only) + news feeds  ->  script (Claude)  ->  speech (edge-tts)  ->  Telegram
```

**[Listen to a sample](sample-brief.mp3)** (a minute and a half, made from the invented inbox in `sample.json`).

One Python file, one dependency. It doesn't need Hermes Agent or anything else in this repo.

## Try it with a sample inbox

You need Python 3.10+ and an Anthropic API key. The email and news here are invented, and nothing is sent to you.

```bash
cd examples/audio-brief
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
ANTHROPIC_API_KEY=... .venv/bin/python audio_brief.py --sample --dry-run
```

It prints the script and saves `brief.txt` and `brief.mp3` next to the code. This makes one paid model call.

## Use your own inbox

1. In Telegram, message [@BotFather](https://t.me/BotFather), create a bot, and copy the token. Send your new bot any message, because a bot can't write to you first. Your numeric id comes from a bot like [@userinfobot](https://t.me/userinfobot).
2. For Gmail, turn on 2-step verification and create an [app password](https://support.google.com/accounts/answer/185833). Many work accounts block this, and work email usually shouldn't go to a personal server anyway.
3. Copy `.env.example` to `.env`, fill it in, and run `chmod 600 .env`.
4. For news, put one or more RSS or Atom links in `NEWS_FEEDS`, separated by spaces.
5. Check it with `--dry-run`, then run it for real.

`BRIEF_MINUTES` sets the target length and `BRIEF_VOICE` picks the voice (`.venv/bin/edge-tts --list-voices` lists them).

## Run it every weekday morning

First copy this folder to an Ubuntu or Debian server, with your filled-in `.env`. From your computer, in `examples/`:

```bash
rsync -a --exclude .venv --exclude 'brief.*' audio-brief/ root@your-server:/root/audio-brief/
```

Then on the server, as root:

```bash
cd /root/audio-brief
timedatectl set-timezone America/New_York     # yours, or 7:00 will mean 7:00 UTC

apt-get update && apt-get install -y python3-venv
useradd --system --no-create-home brief
mkdir -p /opt/audio-brief && cp audio_brief.py requirements.txt .env /opt/audio-brief/
python3 -m venv /opt/audio-brief/.venv
/opt/audio-brief/.venv/bin/pip install -r /opt/audio-brief/requirements.txt
chown brief /opt/audio-brief/.env && chmod 600 /opt/audio-brief/.env

cp deploy/audio-brief.service deploy/audio-brief.timer /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now audio-brief.timer

systemctl start audio-brief.service      # run it once now
journalctl -u audio-brief -n 20          # see what happened
rm -r /root/audio-brief                  # the copy still holds your keys
```

It runs Monday to Friday at 7:00. Each brief covers the last 24 hours, and Monday's covers the last 72 so the weekend isn't lost. To run it every day instead, change `OnCalendar` in the timer and add `--hours 24` to `ExecStart` in the service.

The server only makes outgoing connections, so no port has to be opened for this.

## When something breaks

| Fails | What you get |
|---|---|
| Inbox or model | A short Telegram message saying there's no brief and why. It never looks like an empty inbox. |
| One email | The brief carries on, with that email marked as unreadable |
| A news feed | The brief carries on and says which source it couldn't read |
| Speech | Each piece is tried again, then with a second voice. If that fails too, you get the brief as text. |
| Telegram | A failed systemd unit, with the reason in the log |

At most 60 emails are read, newest first. If there are more, the brief says how many were left out. News is capped at 8 headlines per feed.

## Where your email goes

- The text of the emails goes to Anthropic, to write the brief.
- The finished script goes to Microsoft's online voices (through `edge-tts`, an unofficial client) and to Telegram.
- Nothing is marked as read, and nothing is stored on the server after a normal run.

If the script can't leave your server, replace `speak()` with a local voice such as [Piper](https://github.com/OHF-Voice/piper1-gpl).

## Want to talk back to it?

This example is one-way. For a two-way version, [Hermes Agent](https://github.com/NousResearch/hermes-agent) handles Telegram chat, transcribes voice notes and can reply with a voice message. The rest of this repo is built on it.

## Tests

```bash
.venv/bin/pip install pytest && .venv/bin/python -m pytest -q
```
