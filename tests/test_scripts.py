"""Syntax checks for every script in scripts/, plus a few checks on deploy.sh and the
image-routing patcher.

Run: pytest tests/test_scripts.py -v
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"


def _all_shell_scripts() -> list[Path]:
    """All .sh files in scripts/ (recursive)."""
    return sorted(SCRIPTS_DIR.rglob("*.sh"))


def _all_python_scripts() -> list[Path]:
    """All .py files in scripts/ (recursive)."""
    return sorted(SCRIPTS_DIR.rglob("*.py"))


@pytest.mark.parametrize("script", _all_shell_scripts(), ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_shell_syntax(script: Path):
    """`bash -n` parses the script without running it."""
    result = subprocess.run(
        ["bash", "-n", str(script)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"bash syntax error in {script}:\n{result.stderr}"
    )


@pytest.mark.parametrize("script", _all_python_scripts(), ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_python_compiles(script: Path):
    """py_compile catches syntax errors without executing the script."""
    import py_compile
    try:
        py_compile.compile(str(script), doraise=True)
    except py_compile.PyCompileError as e:
        pytest.fail(f"Python compile error in {script}:\n{e}")


def test_deploy_script_is_executable():
    """scripts/deploy.sh must be executable for `./scripts/deploy.sh` to work."""
    deploy = SCRIPTS_DIR / "deploy.sh"
    assert deploy.exists(), "scripts/deploy.sh missing"
    assert deploy.stat().st_mode & 0o111, (
        "scripts/deploy.sh not executable. Run: chmod +x scripts/deploy.sh"
    )


def test_cron_scripts_have_shebang():
    """Each cron script needs #!/usr/bin/env bash so Hermes can exec it."""
    for script in (SCRIPTS_DIR / "cron").glob("*.sh"):
        first_line = script.read_text(encoding="utf-8").splitlines()[0]
        assert first_line.startswith("#!"), (
            f"{script} missing shebang on first line: {first_line!r}"
        )


def test_deploy_sh_ships_soul_md():
    """deploy.sh must copy SOUL to ~/.hermes/SOUL.md. A personal SOUL.md is gitignored, so it
    goes by scp from the dev machine instead of through git."""
    deploy = (SCRIPTS_DIR / "deploy.sh").read_text(encoding="utf-8")
    assert "scp" in deploy and ".hermes/SOUL.md" in deploy, (
        "deploy.sh missing the SOUL scp step. SOUL edits to the repo "
        "won't reach the live Hermes agent."
    )
    # It must fall back to the committed generic template if the personal one is absent
    assert "SOUL.public.md" in deploy, (
        "deploy.sh should fall back to config/SOUL.public.md when the personal "
        "SOUL.md isn't present (e.g. a fresh clone)."
    )
    # And the rolling backup before overwrite
    assert "SOUL.md.bak" in deploy, (
        "deploy.sh must keep the previous SOUL as ~/.hermes/SOUL.md.bak "
        "so a bad one can be rolled back."
    )


def test_deploy_sh_sets_up_observations_dir():
    """SOUL tells the agent to write its suggestions to the observations directory, so
    deploy.sh must create it, with its README."""
    deploy = (SCRIPTS_DIR / "deploy.sh").read_text(encoding="utf-8")
    assert "mkdir -p ~/.hermes/memories/observations" in deploy, (
        "deploy.sh does not create the observations directory."
    )
    assert "observations-README.md" in deploy, (
        "deploy.sh does not ship the observations README."
    )


def test_image_routing_patch_check_mode():
    """--check on a missing target must report, not crash."""
    patcher = SCRIPTS_DIR / "patch" / "image_routing_patch.py"
    assert patcher.exists(), "image_routing_patch.py missing"
    result = subprocess.run(
        ["python3", str(patcher), "--check"],
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "HERMES_IMAGE_ROUTING": "/tmp/nonexistent-image-routing.py"},
    )
    assert result.returncode in (0, 1, 2), (
        f"image_routing_patch --check exited with unexpected code {result.returncode}\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )


def test_image_routing_patch_roundtrip_on_fixture(tmp_path):
    """On a small fixture: unpatched, patch, patched, patch again (no change), revert,
    unpatched."""
    import os
    patcher = SCRIPTS_DIR / "patch" / "image_routing_patch.py"
    fixture = tmp_path / "image_routing.py"
    fixture.write_text(
        '# minimal copy of the upstream block the patch changes\n'
        'def build_native_content_parts(image_paths, user_text):\n'
        '    text = (user_text or "").strip()\n'
        '    if image_paths:\n'
        '        base_text = text or "What do you see in this image?"\n'
        '        return base_text\n'
    )
    env = {**os.environ, "HERMES_IMAGE_ROUTING": str(fixture)}

    # initial: unpatched
    r = subprocess.run(["python3", str(patcher), "--check"], capture_output=True, text=True, env=env)
    assert "state:  unpatched" in r.stdout, r.stdout

    # apply
    r = subprocess.run(["python3", str(patcher)], capture_output=True, text=True, env=env)
    assert "PATCHED" in r.stdout, r.stdout

    # now: patched
    r = subprocess.run(["python3", str(patcher), "--check"], capture_output=True, text=True, env=env)
    assert "state:  patched" in r.stdout, r.stdout

    # second apply: no-op
    r = subprocess.run(["python3", str(patcher)], capture_output=True, text=True, env=env)
    assert "already patched" in r.stdout, r.stdout

    # revert
    r = subprocess.run(["python3", str(patcher), "--revert"], capture_output=True, text=True, env=env)
    assert "REVERTED" in r.stdout, r.stdout

    # back to unpatched
    r = subprocess.run(["python3", str(patcher), "--check"], capture_output=True, text=True, env=env)
    assert "state:  unpatched" in r.stdout, r.stdout
