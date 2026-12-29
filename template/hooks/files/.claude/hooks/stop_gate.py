#!/usr/bin/env python3
"""Stop gate: before the agent ends its turn, run pre-commit on the files changed
in the working tree (tracked changes since HEAD plus untracked files).

Exits 2 with the failure on stderr so the agent keeps going and fixes it. When
the stop was already forced by this hook (`stop_hook_active`), it lets the agent
stop, so a check that cannot be fixed does not loop forever.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
from safe_subprocess import run_argv  # noqa: E402

TIMEOUT = 540
TAIL_LINES = 60


def changed_files(root: Path) -> list[str]:
    def git(*args: str) -> list[str]:
        result = run_argv(["git", *args], cwd=root, capture_output=True, text=True)
        return (
            [p for p in result.stdout.split("\0") if p]
            if result.returncode == 0
            else []
        )

    tracked = git("diff", "--name-only", "-z", "HEAD") or git(
        "diff", "--name-only", "-z"
    )
    untracked = git("ls-files", "--others", "--exclude-standard", "-z")
    return [p for p in dict.fromkeys(tracked + untracked) if (root / p).is_file()]


def main(root: Path = REPO_ROOT) -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        payload = {}
    if payload.get("stop_hook_active"):
        return 0
    if (
        shutil.which("pre-commit") is None
        or not (root / ".pre-commit-config.yaml").exists()
    ):
        return 0
    files = changed_files(root)
    if not files:
        return 0
    try:
        result = run_argv(
            ["pre-commit", "run", "--files", *files],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return 0  # don't trap the agent on a slow hook; CI still runs it
    if result.returncode != 0:
        tail = "\n".join(
            (result.stdout + result.stderr).strip().splitlines()[-TAIL_LINES:]
        )
        print(f"pre-commit failed on the changed files:\n{tail}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
