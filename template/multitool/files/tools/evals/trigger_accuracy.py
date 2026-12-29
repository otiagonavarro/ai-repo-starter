#!/usr/bin/env python3
"""Trigger-accuracy eval for project skills: runs each case prompt in
tools/evals/cases.json through an agent CLI in plan
mode (read-only — no scaffolding actually happens) and checks whether the
expected skill fired, catching both missed fires and false triggers.

Usage:
    python3 tools/evals/trigger_accuracy.py [--cli claude|cursor]
        [--cases tools/evals/cases.json]

`--cli cursor` runs the Cursor Agent CLI (`agent`, override with
CURSOR_AGENT_BIN) instead of Claude Code; skill detection adapts to each
CLI's stream-json event shape.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
from safe_subprocess import resolve_cli_binary, run_argv  # noqa: E402

CLI_FLAGS: dict[str, list[str]] = {
    "claude": [
        "--permission-mode",
        "plan",
        "--output-format",
        "stream-json",
        "--verbose",
    ],
    "cursor": ["--plan", "--output-format", "stream-json", "--trust"],
}


def _iter_stream_events(stream_json: str):
    for line in stream_json.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def _skills_from_claude(stream_json: str) -> set[str]:
    invoked: set[str] = set()
    for event in _iter_stream_events(stream_json):
        for block in event.get("message", {}).get("content", []):
            if (
                isinstance(block, dict)
                and block.get("type") == "tool_use"
                and block.get("name") == "Skill"
            ):
                if skill := block.get("input", {}).get("skill"):
                    invoked.add(skill)
    return invoked


def _cursor_tool_name(tool_call: dict) -> str | None:
    function = tool_call.get("function")
    if isinstance(function, dict) and function.get("name"):
        return str(function["name"]).lower()
    return next(
        (
            key[: -len("ToolCall")].lower()
            for key in tool_call
            if key.endswith("ToolCall")
        ),
        None,
    )


def _cursor_tool_args(tool_call: dict) -> dict:
    function = tool_call.get("function")
    if isinstance(function, dict):
        args = function.get("arguments")
        if isinstance(args, str):
            try:
                return json.loads(args)
            except json.JSONDecodeError:
                return {}
        if isinstance(args, dict):
            return args
    return next(
        (
            value["args"]
            for value in tool_call.values()
            if isinstance(value, dict) and isinstance(value.get("args"), dict)
        ),
        {},
    )


def _skills_from_cursor(stream_json: str) -> set[str]:
    invoked: set[str] = set()
    for event in _iter_stream_events(stream_json):
        if event.get("type") != "tool_call":
            continue
        tool_call = event.get("tool_call")
        if not isinstance(tool_call, dict) or _cursor_tool_name(tool_call) != "skill":
            continue
        args = _cursor_tool_args(tool_call)
        for field in ("skill", "name", "skillId"):
            if isinstance(args.get(field), str):
                invoked.add(args[field])
                break
    return invoked


SKILL_PARSERS = {
    "claude": _skills_from_claude,
    "cursor": _skills_from_cursor,
}


def _run_case(cli: str, prompt: str) -> set[str]:
    binary = (
        resolve_cli_binary("agent", env_var="CURSOR_AGENT_BIN")
        if cli == "cursor"
        else cli
    )
    # argv-only: prompt and flags are separate tokens, not a shell string.
    result = run_argv(
        [binary, "-p", prompt, *CLI_FLAGS[cli]],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return SKILL_PARSERS[cli](result.stdout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", choices=sorted(SKILL_PARSERS), default="claude")
    parser.add_argument("--cases", default=str(REPO_ROOT / "tools/evals/cases.json"))
    args = parser.parse_args()

    cases = json.loads(Path(args.cases).read_text())
    failures = 0

    for case in cases:
        prompt = case["prompt"]
        expected_skill = case["expected_skill"]
        should_trigger = case["should_trigger"]

        try:
            invoked = _run_case(args.cli, prompt)
        except subprocess.TimeoutExpired:
            print(
                f"[FAIL] cli={args.cli} expected_skill={expected_skill} "
                f'should_trigger={should_trigger} -> timed out | "{prompt[:60]}"'
            )
            failures += 1
            continue
        fired = expected_skill in invoked
        passed = fired == should_trigger

        status = "PASS" if passed else "FAIL"
        detail = "fired" if fired else "did not fire"
        print(
            f'[{status}] cli={args.cli} expected_skill={expected_skill} should_trigger={should_trigger} -> {detail} | "{prompt[:60]}"'
        )
        if invoked:
            print(f"       skills invoked: {sorted(invoked)}")
        if not passed:
            failures += 1

    print(f"\n{len(cases) - failures}/{len(cases)} passed (cli={args.cli})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
