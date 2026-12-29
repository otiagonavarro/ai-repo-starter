#!/usr/bin/env python3
"""PreToolUse gate for `git commit`: run pre-commit on the staged files before
the commit executes, so an agent's commit is checked even where nobody ran
`pre-commit install`.

Exits 0 when the command is not a commit, or pre-commit / its config is
missing; exits 2 with the output on stderr to block the commit and hand the
failure back to the agent (fixers may have rewritten files: re-`git add` them).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
from safe_subprocess import run_argv  # noqa: E402

GIT_COMMIT_RE = re.compile(r"(?:^|[;&|(\s])git\s+(?:-[cC]\s+\S+\s+)*commit\b(?!-)")
TIMEOUT = 280
TAIL_LINES = 60


def is_git_commit(payload: dict) -> bool:
    if payload.get("tool_name") != "Bash":
        return False
    command = (payload.get("tool_input") or {}).get("command", "")
    return isinstance(command, str) and bool(GIT_COMMIT_RE.search(command))


def main(root: Path = REPO_ROOT) -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    if not is_git_commit(payload):
        return 0
    if (
        shutil.which("pre-commit") is None
        or not (root / ".pre-commit-config.yaml").exists()
    ):
        return 0
    try:
        result = run_argv(
            ["pre-commit", "run"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        print(
            f"pre_commit_gate: pre-commit timed out after {TIMEOUT}s", file=sys.stderr
        )
        return 2
    if result.returncode != 0:
        tail = "\n".join(
            (result.stdout + result.stderr).strip().splitlines()[-TAIL_LINES:]
        )
        print(
            f"pre-commit failed on the staged files; fix, re-stage and commit again:\n{tail}",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
