"""Validation tests for the repo's config files: config/mcp_servers.yaml,
config/cron_additions.json, config/SOUL.public.md and config/observations-README.md.

They are copied or merged into a live setup, so a mistake here would otherwise show up only
on the server.

Run: pytest tests/test_config.py -v
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = REPO_ROOT / "config"


def test_mcp_servers_yaml_parses():
    """config/mcp_servers.yaml must be valid YAML."""
    path = CONFIG_DIR / "mcp_servers.yaml"
    assert path.exists(), f"Missing {path}"
    data = yaml.safe_load(path.read_text())
    assert isinstance(data, dict), "Top-level must be a dict"
    assert "mcp_servers" in data, "Must have mcp_servers key"


def test_mcp_servers_has_food_tracker():
    """The food-tracker MCP must be defined with required fields."""
    data = yaml.safe_load((CONFIG_DIR / "mcp_servers.yaml").read_text())
    ft = data["mcp_servers"].get("food-tracker")
    assert ft is not None, "food-tracker MCP missing from config"
    assert ft.get("command") == "node", "food-tracker should run via node"
    assert ft.get("enabled") is True, "food-tracker should be enabled"


def test_mcp_servers_tools_include_allowlist():
    """food-tracker must expose search_food only. With its write tools available the model
    can log a meal there instead of in the vault, which is the record."""
    data = yaml.safe_load((CONFIG_DIR / "mcp_servers.yaml").read_text())
    ft = data["mcp_servers"]["food-tracker"]
    tools = ft.get("tools", {})
    include = tools.get("include", [])
    assert include == ["search_food"], (
        f"tools.include must be exactly ['search_food'], got {include}. "
        "With other tools the vault stops being the only record."
    )


def test_cron_additions_json_parses():
    """config/cron_additions.json must be valid JSON."""
    path = CONFIG_DIR / "cron_additions.json"
    assert path.exists(), f"Missing {path}"
    data = json.loads(path.read_text())
    assert "jobs_to_append" in data, "Must have jobs_to_append key"


def test_cron_jobs_have_required_fields():
    """Each cron job must have name + schedule + script for the script-mode jobs."""
    data = json.loads((CONFIG_DIR / "cron_additions.json").read_text())
    for job in data["jobs_to_append"]:
        assert "name" in job, f"Job missing name: {job}"
        assert "schedule" in job, f"Job {job['name']} missing schedule"
        assert "script" in job, f"Job {job['name']} missing script"


def test_cron_script_paths_point_to_allowed_root():
    """Hermes' cron dispatcher refuses scripts outside ~/.hermes/scripts/, so a job that points
    at the repo checkout never runs. Paths must be the copies deploy.sh makes."""
    data = json.loads((CONFIG_DIR / "cron_additions.json").read_text())
    for job in data["jobs_to_append"]:
        script = job["script"]
        assert script.startswith("/home/hermes/.hermes/scripts/"), (
            f"Job {job['name']} script path '{script}' is outside the allowed "
            "root. Hermes' sandbox will block it. Mirror the script via deploy.sh."
        )


def test_no_secret_keys_in_repo_config():
    """The committed MCP snippet must hold a placeholder, not a real USDA key."""
    yaml_text = (CONFIG_DIR / "mcp_servers.yaml").read_text()
    # USDA keys are 40 alphanumeric characters.
    if re.search(r"USDA_API_KEY:\s*['\"]?[A-Za-z0-9]{40}['\"]?", yaml_text):
        raise AssertionError(
            "A 40-char alphanumeric USDA_API_KEY appears in the committed "
            "config snippet. Use a placeholder like '<REPLACE_ON_VPS>' instead."
        )


# ===== SOUL.md (Hermes system prompt) =====
#
# SOUL.md is the system prompt: it loads on every message, before a skill is chosen. If its
# routing rules are missing or cut off, the agent falls back to the most general tool, for
# example writing a meal into ## Notes instead of using log-food.
#
# config/SOUL.public.md is the committed template. A personal config/SOUL.md is gitignored and
# deploy.sh ships it when it exists, so the template is what can be checked here.

SOUL_REQUIRED_SECTIONS = [
    "## Tone",
    "## Where current state lives",
    "## Hard routing rules",
    "## Persist before acknowledging",
    "## Write scope",
    "## When unsure",
]

SOUL_REQUIRED_ROUTING_TARGETS = [
    "log-food",       # food rule must name the skill
    "log-workout",    # workout rule must name the skill
    "web_search",     # branded/restaurant food rule
    "obsidian-vault-write",  # task/journal rule names the primitive
]

# Of the above, the ones that must resolve to a real skill directory. web_search
# is a Hermes builtin TOOL, not a skill, so it has no directory of its own.
SOUL_ROUTING_SKILLS = [t for t in SOUL_REQUIRED_ROUTING_TARGETS if t != "web_search"]

# Skills bundled with Hermes rather than living in this repo. SOUL rules and cron
# jobs may legitimately name these even though skills/<name>/ is absent here.
BUNDLED_SKILLS = {"google-workspace", "obsidian", "claude-code", "codex", "plan",
                  "hermes-agent", "notion", "linear"}

SKILLS_DIR = REPO_ROOT / "skills"


def test_soul_md_exists():
    """The template must exist and not be a stub: deploy.sh ships it as ~/.hermes/SOUL.md when
    there is no personal copy."""
    path = CONFIG_DIR / "SOUL.public.md"
    assert path.exists(), f"Missing {path}"
    assert path.stat().st_size > 500, (
        f"{path} is suspiciously small ({path.stat().st_size} bytes). "
        "A working SOUL has tone, routing rules and pointers to where state lives."
    )


def test_soul_md_has_required_sections():
    """A missing section weakens routing on every message without any error."""
    text = (CONFIG_DIR / "SOUL.public.md").read_text(encoding="utf-8")
    missing = [s for s in SOUL_REQUIRED_SECTIONS if s not in text]
    assert not missing, (
        f"SOUL.md missing required sections: {missing}. "
        "Routing depends on these sections."
    )


def test_soul_md_names_specialized_skills_in_routing():
    """The routing rules must use the skills' real names. Otherwise the model falls back to
    obsidian-vault-write for everything."""
    text = (CONFIG_DIR / "SOUL.public.md").read_text(encoding="utf-8")
    missing = [s for s in SOUL_REQUIRED_ROUTING_TARGETS if s not in text]
    assert not missing, (
        f"SOUL.md routing rules missing references to: {missing}. "
        "Hard routing only works if the skill names appear in SOUL."
    )


def test_soul_routing_targets_resolve_to_real_skills():
    """Every skill SOUL routes to must exist in skills/.

    The test above only shows that the NAME is in the text. If the skill itself is gone, Hermes
    logs a warning and carries on without it, so the gap is easy to miss."""
    for name in SOUL_ROUTING_SKILLS:
        if name in BUNDLED_SKILLS:
            continue
        skill_md = SKILLS_DIR / name / "SKILL.md"
        assert skill_md.is_file(), (
            f"SOUL routes to '{name}' but {skill_md.relative_to(REPO_ROOT)} does "
            f"not exist. Either restore the skill or remove it from SOUL's routing "
            f"rules. Hermes only logs a warning when a skill is missing."
        )


def test_cron_additions_declared_skills_exist():
    """Any skill a cron job declares must exist.

    Hermes skips a missing skill and runs the job anyway, so the job "succeeds" while doing
    less than it should. The jobs here are all script-mode today; this covers the first
    agent-mode job somebody adds."""
    data = json.loads((CONFIG_DIR / "cron_additions.json").read_text())
    for job in data.get("jobs_to_append", []):
        declared = list(job.get("skills") or [])
        if job.get("skill"):
            declared.append(job["skill"])
        for name in declared:
            if name in BUNDLED_SKILLS:
                continue
            skill_md = SKILLS_DIR / name / "SKILL.md"
            assert skill_md.is_file(), (
                f"Cron job '{job.get('name')}' declares skill '{name}', but "
                f"{skill_md.relative_to(REPO_ROOT)} does not exist. Hermes will "
                f"skip the skill and run the job anyway, so this fails silently."
            )


def test_soul_md_warns_against_notes_section_for_food():
    """A meal written into the daily note's ## Notes never reaches the food log or the daily
    totals, so SOUL must forbid it explicitly."""
    text = (CONFIG_DIR / "SOUL.public.md").read_text(encoding="utf-8")
    assert "## Notes" in text, "SOUL must reference the ## Notes anti-pattern explicitly"
    assert "NEVER" in text or "Never" in text, (
        "SOUL must say NEVER about writing food to ## Notes, not just advise against it."
    )


def test_soul_md_forbids_repo_writes():
    """An agent that edits its own skills in the server's checkout makes that copy drift from
    the repo, and the next deploy fails. SOUL must list the checkout as off limits."""
    text = (CONFIG_DIR / "SOUL.public.md").read_text(encoding="utf-8")
    denied = text.split("**You must not write to:**", 1)[-1].split("\n## ", 1)[0]
    assert "**You must not write to:**" in text and re.search(r"`/home/hermes/[\w.-]+/\*\*`", denied), (
        "SOUL must name the repo checkout under 'You must not write to'."
    )
    assert "observations" in text, (
        "SOUL must point the agent to ~/.hermes/memories/observations/ for its suggestions."
    )


def test_observations_readme_exists():
    """config/observations-README.md is deployed to
    ~/.hermes/memories/observations/README.md by deploy.sh and tells the agent what
    belongs in that directory."""
    path = CONFIG_DIR / "observations-README.md"
    assert path.exists(), f"Missing {path}"
    text = path.read_text(encoding="utf-8")
    # Sanity: the README should mention what NOT to edit + where to write instead
    assert "Do NOT edit" in text or "do NOT" in text or "MUST NOT" in text, (
        "Observations README must clearly forbid editing SKILL.md files directly."
    )
