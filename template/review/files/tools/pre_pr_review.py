#!/usr/bin/env python3
"""Pre-PR review by agents that did not write the code.

Runs the cheap deterministic gates first, then sends the diff (committed,
staged, unstaged and untracked changes since the merge base) to independent
reviewers in fresh, read-only sessions: Claude Code (`claude -p`, plan mode),
the Cursor Agent CLI (`agent -p --plan`) and the Codex CLI (`codex exec`,
read-only sandbox). Reviewers from other model vendors catch different bugs.
No reviewer sees the authoring conversation; each gets only the diff,
REVIEW.md and, optionally, the spec/intent the change implements.

Usage:
    python3 tools/pre_pr_review.py [--base main] [--spec docs/intent/<key>-<slug>/spec.md]
        [--reviewers auto|claude,cursor,codex] [--claude-model sonnet]
        [--cursor-model gpt-5] [--codex-model gpt-5] [--skip-gates] [--timeout 900]

`--reviewers auto` (the default) runs every known reviewer whose CLI is on PATH.

Outputs land in .pre-pr-review/<timestamp>/ (gitignored): diff.patch,
gates.txt and one <reviewer>.md per reviewer. Findings are hypotheses: verify
each one against the cited file:line, then record them with /review-log.
Exit code: 0 when gates passed and every requested reviewer ran, 1 otherwise.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
from safe_subprocess import run_argv, resolve_cli_binary  # noqa: E402

OUT_ROOT = REPO_ROOT / ".pre-pr-review"
GATE_TIMEOUT = 600

PROMPT_TEMPLATE = """You are reviewing a change you did not write, before its PR is opened.
Read the unified diff at {diff_path} (relative to the repository root) and
inspect any surrounding code you need. Follow REVIEW.md strictly: its
severities (Important / Nit / Pre-existing), its "always check" list, its
exclusions and its nit limit.
{spec_line}
Rules:
- Every finding cites file:line and a concrete scenario (input or state, then
  the wrong result). Do not infer behaviour from names; read the code.
- Do not report style, formatting or anything linters/pre-commit already check.
- Check whether each new test would fail without the change it covers.
- Do not edit files. If you find nothing, say so explicitly.
Answer in Brazilian Portuguese, findings ordered by severity."""


def _git(*args: str) -> str:
    result = run_argv(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    )
    return result.stdout


def _paths(output: str) -> list[str]:
    """Split NUL-separated git output (-z), keeping paths with spaces whole."""
    return [p for p in output.split("\0") if p]


def collect_diff(base: str) -> tuple[str, list[str]]:
    """Diff from the merge base to the working tree, plus untracked files."""
    merge_base = _git("merge-base", base, "HEAD").strip()
    diff = _git("diff", merge_base)
    changed = _paths(_git("diff", "--name-only", "-z", merge_base))
    untracked = _paths(_git("ls-files", "--others", "--exclude-standard", "-z"))
    for path in untracked:
        if path.startswith(".pre-pr-review/"):
            continue
        # --no-index exits 1 when files differ, so no check=True here.
        diff += run_argv(
            ["git", "diff", "--no-index", "--", "/dev/null", path],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        ).stdout
        changed.append(path)
    return diff, changed


def _run_gate(cmd: list[str]) -> tuple[bool, str]:
    """Run one gate; a missing binary or a timeout is a failure, not a crash."""
    try:
        result = run_argv(
            cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=GATE_TIMEOUT
        )
    except FileNotFoundError:
        return False, f"(exit -) `{cmd[0]}` not found on PATH.\n"
    except subprocess.TimeoutExpired:
        return False, f"(exit -) timed out after {GATE_TIMEOUT}s.\n"
    return (
        result.returncode == 0,
        f"(exit {result.returncode})\n{result.stdout}{result.stderr}",
    )


def run_gates(base: str, files: list[str]) -> tuple[bool, str]:
    """pre-commit on the changed files blocks; GitNexus impact is informational."""
    existing = [f for f in files if (REPO_ROOT / f).exists()]
    passed, output = _run_gate(["pre-commit", "run", "--files", *existing])
    report = [f"== pre-commit {output}"]
    gitnexus = REPO_ROOT / ".gitnexus/run.cjs"
    if gitnexus.exists():
        _, impact = _run_gate(
            [
                "node",
                str(gitnexus),
                "detect-changes",
                "--scope",
                "compare",
                "--base-ref",
                base,
                "--repo",
                ".",
            ]
        )
        report.append(f"== gitnexus detect-changes, informational {impact}")
    return passed, "\n".join(report)


def build_prompt(diff_path: Path, spec: str | None) -> str:
    spec_line = (
        f"Judge the change against the requirements in {spec}, not against any "
        "explanation from its author.\n"
        if spec
        else ""
    )
    shown = (
        diff_path.relative_to(REPO_ROOT)
        if diff_path.is_relative_to(REPO_ROOT)
        else diff_path
    )
    return PROMPT_TEMPLATE.format(diff_path=shown, spec_line=spec_line)


REVIEWERS = ("claude", "cursor", "codex")


def reviewer_binary(name: str) -> str:
    if name == "cursor":
        return resolve_cli_binary("agent", env_var="CURSOR_AGENT_BIN")
    if name == "codex":
        return resolve_cli_binary("codex", env_var="CODEX_BIN")
    return resolve_cli_binary("claude", env_var="CLAUDE_BIN")


def reviewer_command(name: str, prompt: str, model: str | None) -> list[str]:
    binary = reviewer_binary(name)
    if name == "claude":
        cmd = [binary, "-p", prompt, "--permission-mode", "plan"]
    elif name == "cursor":
        cmd = [binary, "-p", prompt, "--plan", "--trust", "--output-format", "text"]
    else:
        cmd = [binary, "exec", "--sandbox", "read-only", prompt]
    if model:
        cmd += ["--model", model]
    return cmd


def run_reviewer(name: str, cmd: list[str], out_file: Path, timeout: int) -> bool:
    if shutil.which(cmd[0]) is None:
        out_file.write_text(f"SKIPPED: `{cmd[0]}` not found on PATH.\n")
        return False
    try:
        result = run_argv(
            cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        out_file.write_text(f"FAILED: {name} timed out after {timeout}s.\n")
        return False
    output = result.stdout
    if result.returncode != 0 or not output.strip():
        output += f"\n== stderr (exit {result.returncode})\n{result.stderr}"
    out_file.write_text(output)
    return result.returncode == 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="main")
    parser.add_argument("--spec", help="intent.md/spec.md the change implements")
    parser.add_argument("--reviewers", default="auto")
    parser.add_argument("--claude-model")
    parser.add_argument("--cursor-model")
    parser.add_argument("--codex-model")
    parser.add_argument("--skip-gates", action="store_true")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args(argv)
    if args.reviewers.strip() == "auto":
        args.reviewers = [
            r for r in REVIEWERS if shutil.which(reviewer_binary(r)) is not None
        ]
        if not args.reviewers:
            parser.error(
                f"--reviewers auto found none of {', '.join(REVIEWERS)} on PATH"
            )
        return args
    # dict.fromkeys drops repeats (two runs would write the same report file).
    args.reviewers = list(
        dict.fromkeys(r.strip() for r in args.reviewers.split(",") if r.strip())
    )
    if not args.reviewers:
        parser.error(f"--reviewers needs at least one of: {', '.join(REVIEWERS)}")
    if unknown := set(args.reviewers) - set(REVIEWERS):
        parser.error(f"unknown reviewers: {', '.join(sorted(unknown))}")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    diff, changed = collect_diff(args.base)
    if not diff.strip():
        print(f"No changes relative to {args.base}; nothing to review.")
        return 0

    out_dir = OUT_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    diff_path = out_dir / "diff.patch"
    diff_path.write_text(diff)
    print(f"{len(changed)} changed files -> {out_dir}")

    if not args.skip_gates:
        passed, report = run_gates(args.base, changed)
        (out_dir / "gates.txt").write_text(report)
        if not passed:
            print(
                f"Gates failed; fix them before the LLM review. See {out_dir / 'gates.txt'}"
            )
            return 1
        print("Gates passed.")

    prompt = build_prompt(diff_path, args.spec)
    models = {
        "claude": args.claude_model,
        "cursor": args.cursor_model,
        "codex": args.codex_model,
    }
    with ThreadPoolExecutor(max_workers=len(args.reviewers)) as pool:
        futures = {
            name: pool.submit(
                run_reviewer,
                name,
                reviewer_command(name, prompt, models[name]),
                out_dir / f"{name}.md",
                args.timeout,
            )
            for name in args.reviewers
        }
    ok = True
    for name, future in futures.items():
        ran = future.result()
        ok = ok and ran
        print(f"[{'OK' if ran else 'FAIL'}] {name}: {out_dir / f'{name}.md'}")
    print(
        "Next: verify each finding at its file:line, revert the production change "
        "to confirm new tests fail, then record with /review-log."
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
