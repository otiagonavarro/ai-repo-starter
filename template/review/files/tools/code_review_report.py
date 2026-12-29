"""Validate the code review ledger and print its metrics.

The ledger lives in docs/code-reviews/ as three JSON Lines files (one JSON
object per line):

- reviews.jsonl: one review round of a PR by one source, even with no findings.
- findings.jsonl: one finding of a review round, with its severity, category and outcome.
- escapes.jsonl: a defect that reached production, and the rule or test added so
  review catches its class next time.
- rules.jsonl: a rule (REVIEW.md, lint or test) added for a theme that review
  keeps catching, without any defect having reached production.

Usage:
    python tools/code_review_report.py            # validate and print metrics
    python tools/code_review_report.py --check    # validate only (exit 1 on errors)
    python tools/code_review_report.py --check --require-pr 803  # also fail if PR 803 has no review
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

LEDGER_DIR = Path(__file__).resolve().parents[1] / "docs" / "code-reviews"

SOURCES = {
    "claude-code-review",
    "claude-local",
    "claude-security-review",
    "sourcery",
    "human",
    "other-bot",
}
SEVERITIES = {"important", "nit", "pre-existing"}
CATEGORIES = {
    "correctness",
    "data-integrity",
    "reliability",
    "cost",
    "security",
    "observability",
    "performance",
    "maintainability",
    "test-coverage",
}
# fixed/deferred: the finding was real and acted on. The rest is noise:
# wrong (false positive), intentional (real but desired), not-worth-it.
OUTCOMES = {"fixed", "deferred", "wrong", "intentional", "not-worth-it"}
USEFUL_OUTCOMES = {"fixed", "deferred"}
ESCAPE_DETECTORS = {"incident", "revert", "review", "monitoring", "user-report"}
LAYERS = {"review", "test", "lint", "monitoring", "design"}
# A theme seen in this many distinct PRs should become a REVIEW.md rule, a lint
# rule or a test instead of being caught by hand again.
REPEATED_THEME_PRS = 2

REVIEW_FIELDS = {
    "pr": int,
    "round": int,
    "source": str,
    "reviewed_at": str,
    "commit": str,
    "findings": int,
}
FINDING_FIELDS = {
    "pr": int,
    "round": int,
    "source": str,
    "severity": str,
    "category": str,
    "theme": str,
    "file": str,
    "line": (int, type(None)),
    "summary": str,
    "outcome": str,
    "fix_commit": (str, type(None)),
    "followup": (str, type(None)),
    "url": (str, type(None)),
}
ESCAPE_FIELDS = {
    "recorded_at": str,
    "origin_pr": (int, type(None)),
    "detected_by": str,
    "severity": str,
    "category": str,
    "theme": str,
    "file": (str, type(None)),
    "summary": str,
    "should_have_caught": str,
    "action": (str, type(None)),
    "reference": (str, type(None)),
}
RULE_FIELDS = {
    "recorded_at": str,
    "theme": str,
    "action": str,
    "reference": (str, type(None)),
}


def load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if line.strip():
            try:
                value = json.loads(line)
            except json.JSONDecodeError as error:
                rows.append({"_line": number, "_error": f"invalid JSON: {error}"})
                continue
            if isinstance(value, dict):
                rows.append({**value, "_line": number})
            else:
                kind = type(value).__name__
                rows.append(
                    {"_line": number, "_error": f"line is a JSON {kind}, not an object"}
                )
    return rows


def _check_fields(row: dict[str, Any], fields: dict[str, Any]) -> list[str]:
    errors = [row["_error"]] if "_error" in row else []
    if errors:
        return errors
    for name, kind in fields.items():
        if name not in row:
            errors.append(f"missing field {name!r}")
        elif not isinstance(row[name], kind) or isinstance(row[name], bool):
            errors.append(f"field {name!r} has type {type(row[name]).__name__}")
    if extra := set(row) - set(fields) - {"_line"}:
        errors.append(f"unknown fields {sorted(extra)}")
    return errors


def _check_enum(row: dict[str, Any], name: str, allowed: set[str]) -> list[str]:
    value = row.get(name)
    return (
        []
        if value is None or value in allowed
        else [f"{name} {value!r} not in {sorted(allowed)}"]
    )


def _check_date(row: dict[str, Any], name: str) -> list[str]:
    try:
        date.fromisoformat(row.get(name) or "")
        return []
    except ValueError:
        return [f"{name} {row.get(name)!r} is not an ISO date (YYYY-MM-DD)"]


def _check_round_sequence(reviews: list[dict]) -> list[str]:
    # metrics() takes the highest round as the PR's round count, so a gap
    # (rounds 1 and 3) would count a round that never happened.
    rounds = defaultdict(set)
    for row in reviews:
        if isinstance(row.get("pr"), int) and isinstance(row.get("round"), int):
            rounds[row["pr"]].add(row["round"])
    errors = []
    for pr, numbers in sorted(rounds.items()):
        first = min(numbers)
        if first in (0, 1) and numbers == set(range(first, max(numbers) + 1)):
            continue
        errors.append(
            f"reviews.jsonl: PR {pr} has rounds {sorted(numbers)}; "
            "rounds must be consecutive and start at 0 or 1"
        )
    return errors


def validate(
    reviews: list[dict],
    findings: list[dict],
    escapes: list[dict],
    rules: list[dict] = (),
) -> list[str]:
    errors = []

    def report(file: str, row: dict, problems: list[str]) -> None:
        errors.extend(f"{file}:{row['_line']}: {problem}" for problem in problems)

    review_keys = set()
    for row in reviews:
        problems = _check_fields(row, REVIEW_FIELDS)
        if not problems:
            problems += _check_enum(row, "source", SOURCES) + _check_date(
                row, "reviewed_at"
            )
            if row["round"] < 0:
                problems.append(f"round {row['round']} is negative")
            key = (row["pr"], row["round"], row["source"])
            if key in review_keys:
                problems.append(f"duplicate review {key}")
            review_keys.add(key)
        report("reviews.jsonl", row, problems)
    errors.extend(_check_round_sequence(reviews))

    findings_per_review = Counter()
    for row in findings:
        problems = _check_fields(row, FINDING_FIELDS)
        if not problems:
            problems += _check_enum(row, "source", SOURCES)
            problems += _check_enum(row, "severity", SEVERITIES)
            problems += _check_enum(row, "category", CATEGORIES)
            problems += _check_enum(row, "outcome", OUTCOMES)
            key = (row["pr"], row["round"], row["source"])
            findings_per_review[key] += 1
            if key not in review_keys:
                problems.append(f"no review {key} in reviews.jsonl")
            if row["outcome"] == "fixed" and not row["fix_commit"]:
                problems.append("outcome 'fixed' needs fix_commit")
            if row["outcome"] == "deferred" and not row["followup"]:
                problems.append("outcome 'deferred' needs followup (ticket or issue)")
        report("findings.jsonl", row, problems)

    for row in reviews:
        if "_error" in row or "pr" not in row:
            continue
        key = (row.get("pr"), row.get("round"), row.get("source"))
        if row.get("findings") != findings_per_review.get(key, 0):
            report(
                "reviews.jsonl",
                row,
                [
                    f"findings={row.get('findings')} but findings.jsonl has {findings_per_review.get(key, 0)} for {key}"
                ],
            )

    for row in escapes:
        problems = _check_fields(row, ESCAPE_FIELDS)
        if not problems:
            problems += _check_date(row, "recorded_at")
            problems += _check_enum(row, "detected_by", ESCAPE_DETECTORS)
            problems += _check_enum(row, "severity", SEVERITIES - {"pre-existing"})
            problems += _check_enum(row, "category", CATEGORIES)
            problems += _check_enum(row, "should_have_caught", LAYERS)
        report("escapes.jsonl", row, problems)

    rule_themes = set()
    for row in rules:
        problems = _check_fields(row, RULE_FIELDS)
        if not problems:
            problems += _check_date(row, "recorded_at")
            if not row["action"].strip():
                problems.append("action is empty")
            if row["theme"] in rule_themes:
                problems.append(f"duplicate rule for theme {row['theme']!r}")
            rule_themes.add(row["theme"])
        report("rules.jsonl", row, problems)
    return errors


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "-"


def metrics(
    reviews: list[dict],
    findings: list[dict],
    escapes: list[dict],
    rules: list[dict] = (),
) -> str:
    prs = sorted({r["pr"] for r in reviews})
    lines = [
        f"PRs revisados: {len(prs)} | rodadas de revisão: {len(reviews)} | achados: {len(findings)}"
    ]
    useful_prs = {
        f["pr"]
        for f in findings
        if f["outcome"] in USEFUL_OUTCOMES and f["severity"] != "pre-existing"
    }
    lines.append(
        f"PRs com achado aproveitado (introduzido pelo PR): {len(useful_prs)} de {len(prs)} ({_pct(len(useful_prs), len(prs))})"
    )

    rounds = {pr: max(r["round"] for r in reviews if r["pr"] == pr) for pr in prs}
    one_round = sum(n <= 1 for n in rounds.values())
    lines.extend(
        (
            (
                f"PRs resolvidos em até 1 rodada após abertos: {one_round} de {len(prs)} ({_pct(one_round, len(prs))}); "
                f"média de rodadas: {sum(rounds.values()) / len(prs):.2f}"
                if prs
                else "Rodadas: -"
            ),
            "",
            "Por fonte (aproveitado = fixed ou deferred; falso positivo = wrong):",
        )
    )
    by_source = defaultdict(list)
    for f in findings:
        by_source[f["source"]].append(f)
    for source in sorted(by_source):
        rows = by_source[source]
        useful = sum(f["outcome"] in USEFUL_OUTCOMES for f in rows)
        wrong = sum(f["outcome"] == "wrong" for f in rows)
        lines.append(
            f"  {source}: {len(rows)} achados, aproveitados {_pct(useful, len(rows))}, falso positivo {_pct(wrong, len(rows))}"
        )

    lines.extend(("", "Severidade x desfecho:"))
    table = Counter((f["severity"], f["outcome"]) for f in findings)
    for severity in sorted(SEVERITIES):
        counts = ", ".join(
            f"{o}={table[(severity, o)]}"
            for o in sorted(OUTCOMES)
            if table[(severity, o)]
        )
        lines.append(f"  {severity}: {counts or '-'}")

    lines.extend(("", "Por categoria (aproveitados / total):"))
    for category, total in Counter(f["category"] for f in findings).most_common():
        useful = sum(
            f["category"] == category and f["outcome"] in USEFUL_OUTCOMES
            for f in findings
        )
        lines.append(f"  {category}: {useful}/{total}")

    theme_prs = defaultdict(set)
    for f in findings:
        if f["outcome"] in USEFUL_OUTCOMES:
            theme_prs[f["theme"]].add(f["pr"])
    # An escape with an unknown origin PR cannot count as a distinct PR.
    for e in escapes:
        if e["origin_pr"] is not None:
            theme_prs[e["theme"]].add(e["origin_pr"])
    covered = {e["theme"] for e in escapes if e["action"]} | {r["theme"] for r in rules}
    repeated = sorted(
        (theme, sorted(pr_set))
        for theme, pr_set in theme_prs.items()
        if len(pr_set) >= REPEATED_THEME_PRS and theme not in covered
    )
    lines.append("")
    lines.append(
        f"Temas em {REPEATED_THEME_PRS}+ PRs sem regra registrada (candidatos a REVIEW.md, lint ou teste):"
    )
    lines.extend(f"  {theme}: PRs {pr_list}" for theme, pr_list in repeated)
    if not repeated:
        lines.append("  nenhum")

    lines.append("")
    without_action = [e for e in escapes if not e["action"]]
    lines.append(
        f"Escapes para produção: {len(escapes)} | sem regra ou teste adicionado: {len(without_action)}"
    )
    lines.extend(
        f"  deveria ter sido pego por {layer}: {count}"
        for layer, count in Counter(
            e["should_have_caught"] for e in escapes
        ).most_common()
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only validate the ledger")
    parser.add_argument("--dir", type=Path, default=LEDGER_DIR, help="ledger directory")
    parser.add_argument(
        "--require-pr", type=int, help="fail if this PR has no row in reviews.jsonl"
    )
    args = parser.parse_args(argv)

    reviews = load(args.dir / "reviews.jsonl")
    findings = load(args.dir / "findings.jsonl")
    escapes = load(args.dir / "escapes.jsonl")
    rules = load(args.dir / "rules.jsonl")
    errors = validate(reviews, findings, escapes, rules)
    if args.require_pr is not None and all(
        r.get("pr") != args.require_pr for r in reviews
    ):
        errors.append(
            f"PR {args.require_pr} has no review in reviews.jsonl: run /review-log {args.require_pr}"
        )
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    if not args.check:
        print(metrics(reviews, findings, escapes, rules))
    return 0


if __name__ == "__main__":
    sys.exit(main())
