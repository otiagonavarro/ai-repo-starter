#!/usr/bin/env python3
"""PostToolUse gate for Edit/Write: run the checks in .ai/gates.toml for the
project that owns the edited file, on every edit, instead of trusting the agent
to remember them.

Reads the Claude Code hook payload from stdin. Exits 0 (pass, or nothing to
check) or 2 with the failure on stderr, which blocks and hands it back to the
agent to fix. A project whose `requires` paths are missing (no .venv, no
node_modules yet) is skipped rather than triggering a live install.

.ai/gates.toml:

    [settings]
    enabled = true
    timeout = 120                 # seconds per command

    [[project]]                   # first project whose root and globs match wins
    name = "app"
    root = "."                    # relative to the repository root
    match = ["*.py"]              # fnmatch globs, relative to root ("*" spans "/")
    exclude = ["migrations/*"]
    requires = [".venv"]
    format = "..."                # any of format, lint, typecheck, test; run in
    lint = "uv run ruff check {file}"   # that order. {file} is the edited file,
    test = "uv run pytest -q -x"        # shell-quoted, relative to root.
"""

from __future__ import annotations

import fnmatch
import json
import os
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
from safe_subprocess import run_trusted_sh  # noqa: E402

CONFIG = Path(".ai/gates.toml")
CHECKS = ("format", "lint", "typecheck", "test")
DEFAULT_TIMEOUT = 120
TAIL_LINES = 40
# Gates must not leave the artifacts the cleanup hooks delete.
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}


def load_config(root: Path) -> dict:
    path = root / CONFIG
    if not path.is_file():
        return {}
    with path.open("rb") as handle:
        return tomllib.load(handle)


def edited_file(payload: dict, root: Path) -> Path | None:
    """Repo-relative path of the edited file, or None when outside the repo.

    The payload may name the file through an alias of the root (/tmp ->
    /private/tmp on macOS, a symlinked checkout), so fall back to real paths.
    """
    raw = (payload.get("tool_input") or {}).get("file_path")
    if not isinstance(raw, str) or not raw:
        return None
    path = Path(os.path.abspath(root / raw))
    for candidate, base in (
        (path, root),
        (Path(os.path.realpath(path)), root.resolve()),
    ):
        try:
            rel = candidate.relative_to(base)
        except ValueError:
            continue
        return None if rel.parts[:1] == (".git",) else rel
    return None


def owning_project(config: dict, rel: Path) -> tuple[dict, Path] | None:
    """(project, file relative to the project root) of the first match."""
    for project in config.get("project", []):
        root = Path(project.get("root", "."))
        try:
            inner = rel.relative_to(root) if root != Path(".") else rel
        except ValueError:
            continue
        text = inner.as_posix()
        if not any(fnmatch.fnmatch(text, g) for g in project.get("match", ["*"])):
            continue
        if any(fnmatch.fnmatch(text, g) for g in project.get("exclude", [])):
            continue
        return project, inner
    return None


def run_checks(project: dict, inner: Path, root: Path, timeout: int) -> str | None:
    """First failure message, or None when every configured check passes."""
    cwd = root / project.get("root", ".")
    if not all((cwd / required).exists() for required in project.get("requires", [])):
        return None
    name = project.get("name", project.get("root", "."))
    for check in CHECKS:
        template = project.get(check)
        if not template:
            continue
        command = template.replace("{file}", shlex.quote(inner.as_posix()))
        try:
            # Commands come from the in-repo .ai/gates.toml, not from agent input.
            result = run_trusted_sh(
                command,
                cwd=cwd,
                env=ENV,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return f"[{name}] {check} timed out after {timeout}s: {command}"
        if result.returncode != 0:
            output = (result.stdout + result.stderr).strip().splitlines()
            tail = "\n".join(output[-TAIL_LINES:])
            return f"[{name}] {check} failed ({command}):\n{tail}\nFix it before moving on."
    return None


def main(root: Path = REPO_ROOT) -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    rel = edited_file(payload, root)
    if rel is None or not (root / rel).exists():
        return 0
    try:
        config = load_config(root)
    except tomllib.TOMLDecodeError as error:
        print(f"post_edit_gate: invalid {CONFIG}: {error}", file=sys.stderr)
        return 2
    settings = config.get("settings", {})
    if not settings.get("enabled", True):
        return 0
    match = owning_project(config, rel)
    if match is None:
        return 0
    failure = run_checks(*match, root, int(settings.get("timeout", DEFAULT_TIMEOUT)))
    if failure:
        print(failure, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
