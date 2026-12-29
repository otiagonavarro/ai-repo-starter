"""Argv-only subprocess helpers — central place for subprocess.run (no shell=True)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from typing import Any


def argv_list(command: Sequence[str]) -> list[str]:
    """Normalize and sanity-check an argv vector before execution."""
    argv = [str(part) for part in command]
    if not argv:
        raise ValueError("empty command argv")
    for part in argv:
        # shell=False passes each element as one argument; only NUL is invalid.
        if "\x00" in part:
            raise ValueError("NUL in argv element")
    return argv


def run_argv(
    command: Sequence[str], /, **kwargs: Any
) -> subprocess.CompletedProcess[Any]:
    """Run ``command`` as a fixed argv list; never invokes an interactive shell."""
    if kwargs.pop("shell", False):
        raise ValueError("shell=True is forbidden; use run_trusted_sh for hook scripts")
    argv = argv_list(command)
    return subprocess.run(argv, shell=False, **kwargs)  # nosemgrep: argv-only wrapper


def run_argv_trusted(
    command: Sequence[str], /, **kwargs: Any
) -> subprocess.CompletedProcess[Any]:
    """Argv-only run when argv may include trusted config (e.g. broker URLs)."""
    if kwargs.pop("shell", False):
        raise ValueError("shell=True is forbidden; use run_trusted_sh for hook scripts")
    argv = argv_list(command)
    return subprocess.run(argv, shell=False, **kwargs)  # nosemgrep: argv-only wrapper


def popen_argv(command: Sequence[str], /, **kwargs: Any) -> subprocess.Popen[Any]:
    """Popen variant of :func:`run_argv` (streams inherit by default)."""
    if kwargs.pop("shell", False):
        raise ValueError("shell=True is forbidden")
    argv = argv_list(command)
    return subprocess.Popen(argv, shell=False, **kwargs)  # nosemgrep: argv-only wrapper


def run_trusted_sh(
    script: str,
    /,
    *,
    env: Mapping[str, str] | None = None,
    **kwargs: Any,
) -> subprocess.CompletedProcess[Any]:
    """Run a shell script from trusted in-repo hook config (not agent/tool input)."""
    if kwargs.pop("shell", False):
        raise ValueError("shell=True is forbidden")
    if not script.strip():
        raise ValueError("empty hook script")
    # Explicit shell argv (no subprocess shell=True); prefer sh when available (Git Bash).
    shell_bin, shell_flag = _trusted_hook_shell()
    return subprocess.run(  # nosemgrep: hook script authored in .claude/settings.json
        [shell_bin, shell_flag, script],
        shell=False,
        env=env,
        **kwargs,
    )


def _trusted_hook_shell() -> tuple[str, str]:
    sh = shutil.which("sh")
    if sh:
        return sh, "-c"
    if sys.platform == "win32":
        return os.environ.get("COMSPEC", "cmd.exe"), "/c"
    return "/bin/sh", "-c"


_QUEUE_NAME = re.compile(r"^[a-zA-Z0-9_.-]+$")


def validate_queue_names(queues: Sequence[str]) -> None:
    for name in queues:
        if not _QUEUE_NAME.match(name):
            raise ValueError(f"invalid queue name: {name!r}")


def resolve_cli_binary(
    default: str,
    *,
    env_var: str | None = None,
) -> str:
    """Resolve a CLI binary from env; rejects NUL-only unsafe argv[0] values."""
    raw = os.environ.get(env_var, default) if env_var else default
    token = str(raw).strip()
    if not token or "\x00" in token or "\n" in token or "\r" in token:
        raise ValueError(f"invalid CLI binary from {env_var or 'default'!r}")
    return token
