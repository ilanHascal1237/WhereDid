"""Guards for the Claude Code agents (docs/security.md, R10 and "Claude Code
permissions").

- Every claude-code-action step in CI passes `--setting-sources user`, so CI
  never loads .claude/ (settings, hooks, subagents) or CLAUDE.md from the repo.
- The checked-in .claude/settings.json keeps its deny rules for merges, pushes
  to main and production access.

No network or Mongo needed: these only read files in the repo.
"""
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
SETTINGS = REPO / ".claude" / "settings.json"


def _claude_steps():
    """(workflow, text of the step) for each step that uses claude-code-action."""
    steps = []
    for wf in sorted(WORKFLOWS.glob("*.y*ml")):
        text = wf.read_text()
        # Split on step starts ("- name:" or "- uses:" at any indent).
        for chunk in re.split(r"\n\s*- (?=name:|uses:|id:)", text):
            if "anthropics/claude-code-action@" in chunk:
                steps.append((wf.name, chunk))
    return steps


def test_ci_has_claude_steps():
    # If this fails, the parsing above broke, not the guard.
    assert len(_claude_steps()) >= 2


@pytest.mark.parametrize("wf,step", [
    pytest.param(wf, step, id=f"{wf}-{i}") for i, (wf, step) in enumerate(_claude_steps())
])
def test_ci_agents_never_load_repo_claude_config(wf, step):
    code = "\n".join(line for line in step.splitlines() if not line.lstrip().startswith("#"))
    assert re.search(r"^\s*--setting-sources\s+user\s*$", code, re.M), (
        f"{wf}: a claude-code-action step must pass `--setting-sources user` in "
        "claude_args, so the repo's .claude/ and CLAUDE.md never steer CI"
    )


def _deny_rules():
    return set(json.loads(SETTINGS.read_text())["permissions"]["deny"])


@pytest.mark.parametrize("rule", [
    "Bash(gh pr merge *)",
    "Bash(gh api *merge*)",
    "Bash(git push * main)",
    "Bash(git push * *:main)",
    "Bash(git push --force*)",
    "Bash(git push * --force*)",
    "Bash(gh workflow run *)",
    "Bash(gh secret *)",
    "Bash(*mongodb+srv*)",
    "Bash(*ADMIN_TOKEN*)",
    "Bash(*wheredid-api.onrender.com*)",
    "Edit(./.claude/settings.json)",
])
def test_subagent_settings_keep_key_deny_rules(rule):
    assert rule in _deny_rules()


def test_settings_allow_nothing_dangerous():
    perms = json.loads(SETTINGS.read_text())["permissions"]
    for rule in perms["allow"]:
        assert "push" not in rule and "merge" not in rule, rule
        assert rule not in ("Bash", "Bash(*)"), rule
