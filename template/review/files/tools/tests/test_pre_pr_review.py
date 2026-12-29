import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "pre_pr_review.py"
_spec = importlib.util.spec_from_file_location("pre_pr_review", SCRIPT_PATH)
review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review)


def _completed(stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")


class BuildPromptTests(unittest.TestCase):
    def test_prompt_points_to_diff_and_review_md_without_spec(self):
        prompt = review.build_prompt(review.OUT_ROOT / "x" / "diff.patch", None)
        self.assertIn(".pre-pr-review/x/diff.patch", prompt)
        self.assertIn("REVIEW.md", prompt)
        self.assertNotIn("requirements in", prompt)

    def test_prompt_includes_spec_when_given(self):
        prompt = review.build_prompt(review.OUT_ROOT / "diff.patch", "docs/spec.md")
        self.assertIn("requirements in docs/spec.md", prompt)


class ReviewerCommandTests(unittest.TestCase):
    def test_claude_runs_read_only_with_model(self):
        cmd = review.reviewer_command("claude", "p", "sonnet")
        self.assertEqual(
            cmd, ["claude", "-p", "p", "--permission-mode", "plan", "--model", "sonnet"]
        )

    def test_codex_runs_in_read_only_sandbox(self):
        with patch.dict("os.environ", {"CODEX_BIN": "/opt/codex"}):
            cmd = review.reviewer_command("codex", "p", "gpt-5")
        self.assertEqual(
            cmd,
            ["/opt/codex", "exec", "--sandbox", "read-only", "p", "--model", "gpt-5"],
        )

    def test_cursor_honours_binary_override_and_plan_mode(self):
        with patch.dict("os.environ", {"CURSOR_AGENT_BIN": "/opt/agent"}):
            cmd = review.reviewer_command("cursor", "p", None)
        self.assertEqual(cmd[0], "/opt/agent")
        self.assertIn("--plan", cmd)
        self.assertNotIn("--model", cmd)


class RunReviewerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name) / "r.md"

    def test_missing_binary_is_skipped_and_reported_as_failure(self):
        with patch.object(review.shutil, "which", return_value=None):
            ok = review.run_reviewer("cursor", ["agent"], self.out, 5)
        self.assertFalse(ok)
        self.assertIn("SKIPPED", self.out.read_text())

    def test_timeout_is_reported_as_failure(self):
        timeout = subprocess.TimeoutExpired(["claude"], 5)
        with (
            patch.object(review.shutil, "which", return_value="/bin/claude"),
            patch.object(review, "run_argv", side_effect=timeout) as run,
        ):
            ok = review.run_reviewer("claude", ["claude"], self.out, 5)
        self.assertFalse(ok)
        self.assertIn("timed out", self.out.read_text())
        self.assertEqual(run.call_args.kwargs["timeout"], 5)

    def test_output_is_written(self):
        with (
            patch.object(review.shutil, "which", return_value="/bin/claude"),
            patch.object(review, "run_argv", return_value=_completed("achados")),
        ):
            ok = review.run_reviewer("claude", ["claude"], self.out, 5)
        self.assertTrue(ok)
        self.assertEqual(self.out.read_text(), "achados")

    def test_stderr_is_kept_when_the_cli_fails(self):
        failed = subprocess.CompletedProcess([], 2, stdout="partial", stderr="boom")
        with (
            patch.object(review.shutil, "which", return_value="/bin/claude"),
            patch.object(review, "run_argv", return_value=failed),
        ):
            ok = review.run_reviewer("claude", ["claude"], self.out, 5)
        self.assertFalse(ok)
        self.assertIn("partial", self.out.read_text())
        self.assertIn("boom", self.out.read_text())


class RunGatesTests(unittest.TestCase):
    def test_missing_precommit_fails_the_gates_without_crashing(self):
        self._assert_gates_fail_when_precommit_raises(FileNotFoundError, "not found")

    def test_precommit_timeout_fails_the_gates_without_crashing(self):
        timeout = subprocess.TimeoutExpired(["pre-commit"], review.GATE_TIMEOUT)
        self._assert_gates_fail_when_precommit_raises(timeout, "timed out")

    def _assert_gates_fail_when_precommit_raises(self, error, expected_message):
        with patch.object(review, "run_argv", side_effect=error):
            passed, report = review.run_gates("main", [])
        self.assertFalse(passed)
        self.assertIn(expected_message, report)

    def test_precommit_stderr_reaches_the_report(self):
        failed = subprocess.CompletedProcess([], 1, stdout="", stderr="hook error")
        with patch.object(review, "run_argv", return_value=failed):
            passed, report = review.run_gates("main", [])
        self.assertFalse(passed)
        # The GitNexus section gets the same mocked stderr; check pre-commit's own.
        self.assertIn("hook error", report.split("== gitnexus")[0])


class CollectDiffTests(unittest.TestCase):
    def test_untracked_files_are_included_but_own_output_is_not(self):
        git_outputs = {
            ("merge-base", "main", "HEAD"): "abc\n",
            ("diff", "abc"): "tracked-diff\n",
            ("diff", "--name-only", "-z", "abc"): "my doc.md\0a.py\0",
            (
                "ls-files",
                "--others",
                "--exclude-standard",
                "-z",
            ): "new file.md\0.pre-pr-review/x/diff.patch\0",
        }
        with (
            patch.object(review, "_git", side_effect=lambda *a: git_outputs[a]),
            patch.object(
                review, "run_argv", return_value=_completed("new-diff\n")
            ) as run,
        ):
            diff, changed = review.collect_diff("main")
        self.assertEqual(diff, "tracked-diff\nnew-diff\n")
        self.assertEqual(changed, ["my doc.md", "a.py", "new file.md"])
        run.assert_called_once()
        self.assertEqual(
            run.call_args.args[0],
            ["git", "diff", "--no-index", "--", "/dev/null", "new file.md"],
        )


class MainTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        out_patch = patch.object(review, "OUT_ROOT", Path(self._tmp.name))
        out_patch.start()
        self.addCleanup(out_patch.stop)
        # --reviewers auto looks for the CLIs on PATH; pretend claude and cursor exist.
        on_path = {"claude": "/bin/claude", "agent": "/bin/agent"}
        which_patch = patch.object(review.shutil, "which", side_effect=on_path.get)
        which_patch.start()
        self.addCleanup(which_patch.stop)

    def test_failed_gates_stop_before_any_reviewer(self):
        with (
            patch.object(review, "collect_diff", return_value=("d", ["a.py"])),
            patch.object(review, "run_gates", return_value=(False, "boom")),
            patch.object(review, "run_reviewer") as reviewer,
        ):
            code = review.main([])
        self.assertEqual(code, 1)
        reviewer.assert_not_called()

    def test_empty_diff_exits_cleanly(self):
        with (
            patch.object(review, "collect_diff", return_value=("", [])),
            patch.object(review, "run_reviewer") as reviewer,
        ):
            code = review.main([])
        self.assertEqual(code, 0)
        reviewer.assert_not_called()

    def _run_main_with(
        self, results: dict[str, bool], reviewers: str = "auto"
    ) -> tuple[int, list[str]]:
        with (
            patch.object(review, "collect_diff", return_value=("d", ["a.py"])),
            patch.object(
                review, "run_reviewer", side_effect=lambda n, *a: results[n]
            ) as reviewer,
        ):
            code = review.main(["--skip-gates", "--reviewers", reviewers])
        return code, sorted(c.args[0] for c in reviewer.call_args_list)

    def test_all_reviewers_ok_succeeds(self):
        self._assert_both_reviewers_run_and_exit_with(
            cursor_passes=True, expected_code=0
        )

    def test_one_failed_reviewer_fails_the_run(self):
        self._assert_both_reviewers_run_and_exit_with(
            cursor_passes=False, expected_code=1
        )

    def _assert_both_reviewers_run_and_exit_with(self, cursor_passes, expected_code):
        code, called = self._run_main_with({"claude": True, "cursor": cursor_passes})
        self.assertEqual(code, expected_code)
        self.assertEqual(called, ["claude", "cursor"])

    def test_unknown_reviewer_is_rejected(self):
        with self.assertRaises(SystemExit):
            review.parse_args(["--reviewers", "claude,gemini"])

    def test_empty_reviewer_list_is_rejected(self):
        with self.assertRaises(SystemExit):
            review.parse_args(["--reviewers", " , "])

    def test_auto_picks_only_reviewers_on_path(self):
        on_path = {"claude": "/bin/claude", "codex": "/bin/codex"}
        with patch.object(review.shutil, "which", side_effect=on_path.get):
            args = review.parse_args([])
        self.assertEqual(args.reviewers, ["claude", "codex"])

    def test_auto_without_any_cli_is_rejected(self):
        with (
            patch.object(review.shutil, "which", return_value=None),
            self.assertRaises(SystemExit),
        ):
            review.parse_args([])

    def test_repeated_reviewer_runs_once(self):
        args = review.parse_args(["--reviewers", "claude,cursor,claude"])
        self.assertEqual(args.reviewers, ["claude", "cursor"])


if __name__ == "__main__":
    unittest.main()
