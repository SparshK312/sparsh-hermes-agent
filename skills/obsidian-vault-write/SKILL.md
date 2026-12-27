---
name: obsidian-vault-write
description: Safe patterns for writing to the user's Obsidian vault. Covers the frontmatter rules that Dataview queries depend on, the sections and tables of the task list and daily notes, and the log entry that follows a change. Use it for any vault write that has no more specific skill (tasks, journal notes, dashboards, new pages). Food, workouts, water, weight, sleep and supplements have their own log-* skills.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [obsidian, vault, markdown, frontmatter]
    category: productivity
---

# obsidian-vault-write

## When to Use

Any time you create or change a markdown file under `/home/hermes/vault/` and no log-* skill covers it: adding a task, writing a journal note, updating a dashboard, creating a page. Reading the vault does not need this skill.

The folder names and formats below are the example layout this repo's scripts expect. If the vault is organised differently, change them here and in the scripts.

## Frontmatter

Every note starts with YAML frontmatter, and Dataview queries depend on it.

- **`type`**: reuse a value that is already in the vault (for example `daily`, `dashboard`, `project`, `reference`, `workout`, `food-log`).
- **`status`**: `not-started`, `in-progress`, `draft`, `complete`, `active` or `reference`.
- **Dates**: always `YYYY-MM-DD`. Turn "tomorrow" or "Monday" into a date before writing.
- **`tags`**: hierarchical, with a forward slash: `topic/example`.

When you update a page, set `last_updated` to today. Leave `created` and `date` alone.

## Pages with a fixed shape

### `00 - Dashboard/Action Items.md`

`today_actions.py` reads the table under the `THIS WEEK` heading, so keep its shape:

```
### THIS WEEK

| When | What | Note |
|---|---|---|
| By Jan 16 | Renew the domain | |
| ✅ Jan 14 | Book the dentist | |
```

- Add a new task as a row, in date order.
- `✅` at the start of the When cell marks a row as done. `⬜` marks a step that is still open.
- Do not reorder or rename sections.

### `04 - Daily Notes/YYYY-MM-DD.md`

```markdown
---
date: "YYYY-MM-DD"
type: daily
weight:
sleep_hours:
sleep_quality:
kcal:
protein_g:
carbs_g:
fat_g:
water_l:
lifted:
energy:
mood:
---
# <Day of week, Month D, YYYY>

## Schedule
| Time | Activity |
| --- | --- |

## Tasks
- [ ]

## Health

## Notes

## End of Day Reflection
```

- The morning prefill job creates this note and fills in Schedule and Tasks.
- Never change the health fields by hand. The log-* skills own them, and a guard blocks edits.
- Put journal notes under `## Notes`. Leave the reflection for the user.
- If the note already has content, add to a section. Never replace the whole file.

### Generated pages

`00 - Dashboard/Open Loops.md`, `07 - Health/Food Log/` and `07 - Health/Workouts/` are written by scripts. Do not edit them.

## Links and math

- `[[Note Name]]`, `[[Note Name|text]]`, `[[Note Name#Section]]`. Use the exact file name without `.md`.
- Inline math is `$x = 5$`, display math is `$$…$$`.

## Adding, replacing and deleting

Adding is the default. Before you replace or delete something the user wrote, show them what would change and wait for a yes. A guard also asks for approval when an edit removes a lot from a dashboard. Text that you wrote yourself earlier can be replaced.

If the user says an earlier value was wrong, treat that as authoritative: overwrite the value and do not keep the old one.

## Pitfalls

1. **Unknown `type` or `status` values** drop a note from its dashboard table without an error.
2. **Two `last_updated` lines.** Replace the existing one.
3. **Dates without padding.** `2026-01-5` does not sort or match. Use `2026-01-05`.
4. **Partial reads.** If you only read part of a file, read the part you are about to change again before writing.
5. **Timezone.** Dates in the vault are local time, not the server's UTC. Use the date from the turn context.

## Check the write

1. `grep -c '^---$' <file>` should print 2.
2. Read the changed section again and confirm that only that part changed.

## Log the change

After a meaningful change, add ONE entry to the vault log. Skip typo fixes and routine health logs.

```bash
python3 /home/hermes/.hermes/scripts/vault/log_append.py <action> "<scope>" "<one-line summary>" --body "optional markdown body"
```

- **Actions:** `ingest` (new page), `update` (state change), `decision`, `archive`, `lint`, `schema` (a change to the rules).
- **Scope:** the name of what changed, such as `Action Items`. From a scheduled job, put the job name first: `hermes:daily-note-prefill / Daily Notes`.
- The script picks the day's file, takes a lock and formats the entry. Do not edit log files by hand. To correct an entry, add a new one that names the old date.
