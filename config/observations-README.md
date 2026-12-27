# Observations

This directory is where Hermes writes patterns + learnings it observes from real usage.

## Purpose

These files are NOT operational — they don't change skill behavior on their own. Writing here is the **safe** alternative to silently editing skill source files (which causes drift between the canonical repo and the live VPS, bypasses CI, and removes the human review gate).

If you (the agent) notice that:
- A skill description should be more emphatic
- A new routing rule would prevent a recurring bug
- A user-correction pattern keeps coming up
- A meal or workout pattern recurs that's worth a template

→ write it here as a markdown file. **Do NOT edit `skills/<name>/SKILL.md` directly on the VPS.**

A human sweeps this directory periodically and promotes useful patterns into:
- `config/SOUL.md` if it's a routing or write-scope rule
- `skills/<skill>/SKILL.md` if it's a skill-specific pattern
- `docs/` if it is a system-level lesson

## Format

- One file per topic. Filename = kebab-case slug (`meal-correction-cases.md`, `workout-incremental-logging.md`).
- Append-only. Date each new observation: `### YYYY-MM-DD`.
- Be concrete: include the user message that triggered it, your interpretation, and the rule you'd propose.

## Example shape

```markdown
# Meal correction cases

### 2026-01-15

**Trigger:** User said "that was turkey, not chicken, and there was no cheese"

**Observation:** After a meal is logged, the user often corrects the description. The macros that were looked up are then wrong.

**Proposed rule for log-food:** When the user corrects an ingredient, brand or portion of a meal that is already logged, treat it as a correction: replace the existing entry and recompute the totals. Do not add a second entry unless the user says it is an extra item.

**Promotion candidate:** the Corrections rule in log-food/SKILL.md.
```

## What lives here vs Hermes' built-in memory

- `~/.hermes/memories/MEMORY.md` and `USER.md` — built-in auto-curation by Hermes itself. Prose facts the agent re-reads. Lightweight.
- `~/.hermes/memories/observations/` (this dir) — structured proposals for changing how the agent behaves. A human reviews them.

