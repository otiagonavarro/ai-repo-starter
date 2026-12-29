import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "code_review_report",
    Path(__file__).resolve().parent.parent / "code_review_report.py",
)
report = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = report
_SPEC.loader.exec_module(report)

REVIEW = {
    "pr": 1,
    "round": 1,
    "source": "sourcery",
    "reviewed_at": "2026-10-22",
    "commit": "abc1234",
    "findings": 1,
}
FINDING = {
    "pr": 1,
    "round": 1,
    "source": "sourcery",
    "severity": "important",
    "category": "cost",
    "theme": "retry-cap-bypass",
    "file": "services/cloud-function/x/main.py",
    "line": 10,
    "summary": "s",
    "outcome": "fixed",
    "fix_commit": "def5678",
    "followup": None,
    "url": None,
}
ESCAPE = {
    "recorded_at": "2026-10-22",
    "origin_pr": 2,
    "detected_by": "incident",
    "severity": "important",
    "category": "cost",
    "theme": "retry-cap-bypass",
    "file": None,
    "summary": "s",
    "should_have_caught": "review",
    "action": None,
    "reference": None,
}
RULE = {
    "recorded_at": "2026-10-22",
    "theme": "retry-cap-bypass",
    "action": "REVIEW.md: Sempre verificar > Limites de tempo e de tentativas",
    "reference": None,
}

INVALID_CASES = [
    (
        "unknown_severity",
        [{**FINDING, "severity": "high"}],
        [REVIEW],
        "severity 'high'",
    ),
    (
        "fixed_without_commit",
        [{**FINDING, "fix_commit": None}],
        [REVIEW],
        "needs fix_commit",
    ),
    (
        "deferred_without_followup",
        [{**FINDING, "outcome": "deferred", "fix_commit": None}],
        [REVIEW],
        "needs followup",
    ),
    (
        "finding_without_review",
        [{**FINDING, "round": 2}],
        [{**REVIEW, "findings": 0}],
        "no review (1, 2, 'sourcery')",
    ),
    (
        "review_count_mismatch",
        [FINDING],
        [{**REVIEW, "findings": 3}],
        "findings=3 but findings.jsonl has 1",
    ),
    ("unknown_field", [{**FINDING, "extra": 1}], [REVIEW], "unknown fields ['extra']"),
    (
        "missing_field",
        [{k: v for k, v in FINDING.items() if k != "theme"}],
        [REVIEW],
        "missing field 'theme'",
    ),
    ("duplicate_review", [FINDING], [REVIEW, REVIEW], "duplicate review"),
    (
        "negative_round",
        [],
        [{**REVIEW, "round": -1, "findings": 0}],
        "round -1 is negative",
    ),
    (
        "skipped_round",
        [FINDING],
        [REVIEW, {**REVIEW, "round": 3, "findings": 0}],
        "PR 1 has rounds [1, 3]",
    ),
    (
        "rounds_not_starting_at_0_or_1",
        [],
        [{**REVIEW, "round": 2, "findings": 0}],
        "PR 1 has rounds [2]",
    ),
]


def _write(
    root: Path, reviews=(REVIEW,), findings=(FINDING,), escapes=(), rules=()
) -> str:
    for name, rows in (
        ("reviews", reviews),
        ("findings", findings),
        ("escapes", escapes),
        ("rules", rules),
    ):
        (root / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(root)


def _run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = report.main(list(args))
    return code, out.getvalue(), err.getvalue()


class CodeReviewReportTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_repository_ledger_is_valid(self):
        code, _, err = _run("--check")
        self.assertEqual(code, 0, err)

    def test_valid_ledger_prints_metrics(self):
        code, out, _ = _run("--dir", _write(self.root))
        self.assertEqual(code, 0)
        self.assertIn("sourcery: 1 achados, aproveitados 100%, falso positivo 0%", out)

    def test_consecutive_rounds_from_local_review_are_valid(self):
        local = {**REVIEW, "round": 0, "source": "claude-local", "findings": 0}
        second = {**REVIEW, "round": 2, "findings": 0}
        ledger = _write(self.root, reviews=[local, REVIEW, second])
        code, _, err = _run("--check", "--dir", ledger)
        self.assertEqual(code, 0, err)

    def test_invalid_ledger_fails(self):
        for case, findings, reviews, error in INVALID_CASES:
            with self.subTest(case):
                ledger = _write(self.root, reviews=reviews, findings=findings)
                code, _, err = _run("--check", "--dir", ledger)
                self.assertEqual(code, 1)
                self.assertIn(error, err)

    def test_repeated_theme_without_rule_is_flagged(self):
        _, out, _ = _run("--dir", _write(self.root, escapes=[ESCAPE]))
        self.assertIn("retry-cap-bypass: PRs [1, 2]", out)

    def test_escape_without_origin_pr_does_not_count_as_a_pr(self):
        escape = {**ESCAPE, "origin_pr": None}
        _, out, _ = _run("--dir", _write(self.root, escapes=[escape]))
        self.assertNotIn("retry-cap-bypass", out.split("candidatos")[1])

    def test_non_object_json_line_is_a_validation_error(self):
        ledger = _write(self.root)
        (self.root / "escapes.jsonl").write_text("[1, 2]\nnull\n")
        code, _, err = _run("--check", "--dir", ledger)
        self.assertEqual(code, 1)
        self.assertIn("escapes.jsonl:1", err)
        self.assertIn("escapes.jsonl:2", err)

    def test_repeated_theme_with_rule_is_not_flagged(self):
        escape = {**ESCAPE, "action": "REVIEW.md: retries"}
        _, out, _ = _run("--dir", _write(self.root, escapes=[escape]))
        self.assertNotIn("retry-cap-bypass", out.split("candidatos")[1])

    def test_repeated_theme_with_rule_in_rules_jsonl_is_not_flagged(self):
        _, out, _ = _run("--dir", _write(self.root, escapes=[ESCAPE], rules=[RULE]))
        self.assertNotIn("retry-cap-bypass", out.split("candidatos")[1])

    def test_rule_does_not_count_as_escape(self):
        _, out, _ = _run("--dir", _write(self.root, rules=[RULE]))
        self.assertIn("Escapes para produção: 0", out)

    def test_invalid_rule_fails(self):
        cases = [
            ("empty_action", [{**RULE, "action": " "}], "action is empty"),
            ("duplicate_theme", [RULE, RULE], "duplicate rule for theme"),
            ("bad_date", [{**RULE, "recorded_at": "ontem"}], "not an ISO date"),
            (
                "missing_action",
                [{k: v for k, v in RULE.items() if k != "action"}],
                "missing field 'action'",
            ),
        ]
        for case, rules, error in cases:
            with self.subTest(case):
                code, _, err = _run("--check", "--dir", _write(self.root, rules=rules))
                self.assertEqual(code, 1)
                self.assertIn("rules.jsonl:", err)
                self.assertIn(error, err)

    def test_require_pr_passes_when_pr_is_recorded(self):
        code, _, _ = _run("--check", "--require-pr", "1", "--dir", _write(self.root))
        self.assertEqual(code, 0)

    def test_require_pr_fails_when_pr_is_missing(self):
        code, _, err = _run("--check", "--require-pr", "2", "--dir", _write(self.root))
        self.assertEqual(code, 1)
        self.assertIn("PR 2 has no review in reviews.jsonl", err)


if __name__ == "__main__":
    unittest.main()
