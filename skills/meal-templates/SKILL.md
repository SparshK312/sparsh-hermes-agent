---
name: meal-templates
description: List and show saved meal templates (recurring meals with their macros already worked out) from `07 - Health/Meal Templates/`. Triggers on "/templates", "list my meals", "what templates do I have", "show my breakfast templates". Each template is a markdown file whose frontmatter holds the meal type, items, kcal, protein, carbs and fat. Read-only; `log-food` uses the same files when the user names a saved meal.
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [health, templates, food]
    category: health
---

# meal-templates

## When to Use

- `/templates`, "list my meals" → list everything
- "show me my breakfast templates" → filter by meal type
- "show me the chicken bowl template" → one template in full

This skill is read-only. To add a template, the user creates a markdown file in the folder, using the format below.

## Step-by-step

1. Look in `07 - Health/Meal Templates/`. If the folder does not exist, say that there are no templates yet and how to add one. Do not create it.

2. Read the frontmatter of each `.md` file: `name`, `meal_type` (breakfast, lunch, dinner, snack or shake), `kcal`, `protein_g`, `carbs_g`, `fat_g`, `items`.

3. Filter by meal type or keyword if the user gave one.

4. Reply, grouped by meal type, without empty groups:

   ```
   🍽️ Meal templates (<count>)

   **Breakfast**
   • <name> — <kcal> kcal / <protein>g P

   **Lunch**
   • …
   ```

5. For one template, match the name loosely and show its items and all four numbers.

## Template format

Example: `07 - Health/Meal Templates/eggs-and-toast.md`

```markdown
---
name: eggs-and-toast
meal_type: breakfast
kcal: 330
protein_g: 18
carbs_g: 28
fat_g: 16
items:
  - 2 eggs
  - 2 slices toast
---

# Eggs and toast
```

## Pitfalls

1. **Broken frontmatter.** List the file as "<filename> (frontmatter error)" so the user can fix it.
2. **`kcal` is not a number.** Report it the same way. Do not guess a value.
3. **No `items`.** Show the template anyway. Items are optional.
