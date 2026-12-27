# Tests

The tests run offline, in under a minute. They need Python 3.11 or newer, `pytest` and `pyyaml`.
They do not need Hermes, a Telegram bot, a model key or a real vault. Every name, message, date and
health number in them is invented.

## Run them

From the root of the repository:

```bash
python3 -m venv .venv-tests
.venv-tests/bin/pip install pytest pyyaml
.venv-tests/bin/python -m pytest tests -q
```

Five suites are plain scripts that sit next to the code they check. Exit code 0 means every check
passed:

```bash
python3 scripts/fitness/test_exercise_playbook.py
python3 scripts/fitness/test_health_cards.py
python3 scripts/hae/test_wearable_invariants.py
python3 scripts/vault/test_log_append.py
python3 plugins/vault-write-guard/test_decide.py
```

## What pytest covers

Pytest reports more tests than there are functions, because some run once
per script, per skill or per example case.

**Behaviour**

| File | What it checks |
|---|---|
| `test_assistant_checkin.py` | The check-in loop: what it may send, that model wording is used only when the facts support it, and that a failed inbox search is never reported as "nothing found" |
| `test_assistant_outbox.py` | The send ledger, the daily message limit, quiet hours, and the spend limit on model calls |
| `test_brief_gate.py` | The morning brief: sent once a day, marked as sent only after a confirmed send, unsupported sentences removed, plain fallback |
| `test_assistant_loops.py` | The list of open threads: one entry per thread, a thread closes only on quoted evidence, a corrupt file is never overwritten |
| `test_vault_log.py` | The writer for food, water, weight, sleep and workouts: totals, corrections, valid YAML |
| `test_food_pantry.py` | Remembered foods: matching, units, quantities |
| `test_hae.py` | Apple Health data: unit conversion, daily rows, hand edits kept, and the listener's token check (missing token, wrong token, no token configured) |
| `test_daily_prefill.py` | The daily note: a note already in use is not touched, and an unreadable source becomes a visible task |
| `test_coach.py` | The midday intake check, lift progression, message limits, and that every scheduled coach job asks for a mode that exists |
| `test_monitors.py` | Cost, backup and server checks |
| `test_assistant_context.py` | The plugin that tells the chat agent which follow-ups are unanswered, and the switch between old and new nudges |
| `test_spend_guard.py` | The plugin that stops model calls over a spending limit |
| `test_vault_write_guard.py` | The plugin that blocks hand edits to health records and asks before a destructive edit |
| `test_model_calls.py` | Every script reaches the model through one client, so the daily limit counts all of them |
| `test_deploy_copy.py` | The server half of `deploy.sh`, run against a throwaway home folder: a failed deploy never costs the backup |
| `test_fitness.py` | Training volume: set counting, secondary muscles, weekly targets |
| `test_wrapper_exit_codes.py` | A cron wrapper exits with an error when its job fails (three wrappers) |

**Structure**

| File | What it checks |
|---|---|
| `test_config.py` | The config files parse and have the fields they need, the system prompt routes only to skills that exist, no real key in the MCP example |
| `test_scripts.py` | Every shell and Python script parses, `deploy.sh` ships what it should, the image-routing patch applies and reverts |
| `test_skills.py` | Every `SKILL.md` has valid metadata |

The structure tests only show that files are well formed. They say nothing about whether a skill or
a job does the right thing.

`conftest.py` points the assistant's state folder at a temporary folder for every test, so a run
never reads or writes `~/.hermes/assistant`.

## What the standalone suites cover

| Suite | What it checks |
|---|---|
| `test_exercise_playbook.py` | Exercise names and their variants map to the right entry |
| `test_health_cards.py` | The numbers on the health cards, the coach's check on model output, and when a message stays silent |
| `test_wearable_invariants.py` | Merging Apple and Fitbit data, sleep days, time zones, and running the scripts in the server's flat folder layout |
| `test_log_append.py` | The activity log writer |
| `test_decide.py` | The write guard's decisions, case by case (pytest runs these cases too) |

## What is not tested

- **Which skill the model picks for a message.** That needs a running agent.
- **The wording of model replies.** The tests use fixed replies and check what the code does with
  them.
- **How the cards look.** Their numbers are tested. The images are not.
- **Live services:** Telegram, Gmail, Google Calendar, Google Health, the Anthropic API and the
  food-tracker server.
- **A real deploy.** `deploy.sh` is only checked for syntax and for a few required steps.

## CI

`.github/workflows/test.yml` runs pytest and the standalone suites on every push to `main` and on
every pull request, on Python 3.11 and 3.13. A failure shows up as a failed check. It does not block
a merge unless you turn on branch protection in your own copy.
