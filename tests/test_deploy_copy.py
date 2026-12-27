"""The server half of deploy.sh, run for real against a throwaway home folder."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def server(tmp_path):
    script = (ROOT / "scripts" / "deploy.sh").read_text()
    remote = script.split("<<'REMOTE' || COPY=$?\n", 1)[1].split("\nREMOTE\n", 1)[0]
    home, up, repo = tmp_path / "home", tmp_path / "up", tmp_path / "repo"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    shutil.copytree(ROOT, up, ignore=shutil.ignore_patterns(".git", ".venv*", "__pycache__"))
    for args in (["init", "-q"], ["add", "-A", "-f"], ["commit", "-q", "-m", "x"]):
        subprocess.run([*git, *args], cwd=up, check=True)
    subprocess.run(["git", "clone", "-q", str(up), str(repo)], check=True)
    py = home / ".hermes" / "hermes-agent" / "venv" / "bin" / "python3"
    py.parent.mkdir(parents=True)
    (home / ".hermes" / ".env").write_text("")
    (home / ".hermes" / "config.yaml").write_text("plugins:\n  enabled: [spend-guard]\n")

    # Only these commands, so a Hermes installed on this machine can never be found or patched.
    tools = tmp_path / "bin"
    tools.mkdir()
    for c in ("bash", "sh", "git", "python3", "cat", "chmod", "cp", "cut", "date", "grep", "head", "ls", "mkdir",
              "mv", "rm", "sed", "sort", "tail", "tr"):
        (tools / c).symlink_to(shutil.which(c))

    def run(python_works=True):
        py.write_text("#!/bin/sh\nexit 0\n")
        py.chmod(0o755 if python_works else 0o644)
        env = {"HOME": str(home), "PATH": str(tools), "REPO": str(repo), "SYNCED": "false", "EXPECT": ""}
        return subprocess.run(["bash", "-s"], input=remote, text=True, env=env, capture_output=True)
    run.home, run.repo = home / ".hermes", repo
    return run


def test_a_deploy_copies_everything_and_says_what_is_not_switched_on(server):
    r = server()
    assert r.returncode == 0, r.stderr
    assert (server.home / "scripts" / "assistant" / "llm.py").exists()
    assert (server.home / "plugins" / "spend-guard" / "__init__.py").exists()
    assert "plugin vault-write-guard is copied but not switched on" in r.stdout
    assert "plugin spend-guard" not in r.stdout and "skills are not loaded" in r.stdout


def test_a_failed_deploy_changes_nothing_and_never_costs_the_backup(server):
    assert server().returncode == 0
    live = server.home / "scripts" / "assistant" / "llm.py"
    live.write_text("the version that was running")
    for _ in range(2):
        assert server(python_works=False).returncode == 1
        assert live.read_text() == "the version that was running"
    assert server().returncode == 0
    kept = [p.read_text() for p in (server.home / "deploy-previous").glob("*/scripts/assistant/llm.py")]
    assert "the version that was running" in kept
