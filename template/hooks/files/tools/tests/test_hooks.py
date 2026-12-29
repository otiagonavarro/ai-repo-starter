import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HOOKS = Path(__file__).resolve().parents[2] / ".claude" / "hooks"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


post_edit = _load("post_edit_gate")
pre_commit = _load("pre_commit_gate")
stop = _load("stop_gate")


def _run_main(module, payload, root):
    stderr = io.StringIO()
    with (
        patch.object(sys, "stdin", io.StringIO(json.dumps(payload))),
        patch.object(sys, "stderr", stderr),
    ):
        code = module.main(root)
    return code, stderr.getvalue()


class PostEditGateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        (self.root / ".ai").mkdir()
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("x = 1\n")

    def _config(self, body):
        (self.root / ".ai" / "gates.toml").write_text(body)

    def _edit(self, path="src/app.py"):
        return _run_main(
            post_edit, {"tool_input": {"file_path": str(self.root / path)}}, self.root
        )

    def test_failing_check_blocks_with_its_output(self):
        self._config(
            '[[project]]\nroot = "."\nmatch = ["*.py"]\nlint = "echo bad {file}; exit 1"\n'
        )
        code, err = self._edit()
        self.assertEqual(code, 2)
        self.assertIn("lint failed", err)
        self.assertIn("bad src/app.py", err)

    def test_checks_run_in_order_and_stop_at_first_failure(self):
        self._config(
            '[[project]]\nmatch = ["*.py"]\n'
            'test = "touch ran-test"\nlint = "exit 1"\nformat = "touch ran-format"\n'
        )
        code, _ = self._edit()
        self.assertEqual(code, 2)
        self.assertTrue((self.root / "ran-format").exists())
        self.assertFalse((self.root / "ran-test").exists())

    def test_file_path_is_relative_to_the_project_root_and_quoted(self):
        (self.root / "src" / "my file.py").write_text("")
        self._config(
            '[[project]]\nroot = "src"\nmatch = ["*.py"]\nlint = "test -f {file} && echo {file} > seen"\n'
        )
        code, err = self._edit("src/my file.py")
        self.assertEqual(code, 0, err)
        self.assertEqual((self.root / "src" / "seen").read_text().strip(), "my file.py")

    def test_first_matching_project_wins_and_exclude_skips(self):
        self._config(
            '[[project]]\nmatch = ["src/*"]\nexclude = ["src/app.py"]\nlint = "exit 1"\n'
            '[[project]]\nmatch = ["*.py"]\nlint = "true"\n'
        )
        self.assertEqual(self._edit()[0], 0)

    def test_missing_requirement_skips_the_project(self):
        self._config(
            '[[project]]\nmatch = ["*.py"]\nrequires = [".venv"]\nlint = "exit 1"\n'
        )
        self.assertEqual(self._edit()[0], 0)

    def test_disabled_or_missing_config_passes(self):
        self.assertEqual(self._edit()[0], 0)
        self._config(
            '[settings]\nenabled = false\n[[project]]\nmatch = ["*"]\nlint = "exit 1"\n'
        )
        self.assertEqual(self._edit()[0], 0)

    def test_path_through_an_alias_of_the_root_is_checked(self):
        # macOS: /tmp -> /private/tmp; the payload may use either spelling.
        alias = Path(self._tmp.name) / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        self._config('[[project]]\nmatch = ["*.py"]\nlint = "exit 1"\n')
        payload = {"tool_input": {"file_path": str(alias / "src" / "app.py")}}
        code, _ = _run_main(post_edit, payload, self.root)
        self.assertEqual(code, 2)

    def test_file_outside_the_repo_is_ignored(self):
        self._config('[[project]]\nmatch = ["*"]\nlint = "exit 1"\n')
        code, _ = _run_main(
            post_edit, {"tool_input": {"file_path": "/etc/hosts"}}, self.root
        )
        self.assertEqual(code, 0)

    def test_invalid_config_blocks_and_says_why(self):
        self._config("[[project]\n")
        code, err = self._edit()
        self.assertEqual(code, 2)
        self.assertIn("invalid .ai/gates.toml", err)

    def test_timeout_is_a_failure(self):
        self._config(
            '[settings]\ntimeout = 1\n[[project]]\nmatch = ["*.py"]\nlint = "sleep 5"\n'
        )
        code, err = self._edit()
        self.assertEqual(code, 2)
        self.assertIn("timed out", err)


class PreCommitGateTests(unittest.TestCase):
    def test_detects_commit_commands_only(self):
        for command, expected in [
            ("git commit -m x", True),
            ("git add . && git commit -am x", True),
            ("git -c user.name=a commit -m x", True),
            ("git commit-tree abc", False),
            ("git log --grep commit", False),
            ("echo git status", False),
        ]:
            with self.subTest(command=command):
                payload = {"tool_name": "Bash", "tool_input": {"command": command}}
                self.assertEqual(pre_commit.is_git_commit(payload), expected)

    def test_failed_pre_commit_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".pre-commit-config.yaml").write_text("repos: []\n")
            failed = subprocess.CompletedProcess(
                [], 1, stdout="trailing-whitespace....Failed", stderr=""
            )
            with (
                patch.object(
                    pre_commit.shutil, "which", return_value="/bin/pre-commit"
                ),
                patch.object(pre_commit, "run_argv", return_value=failed),
            ):
                code, err = _run_main(
                    pre_commit,
                    {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}},
                    root,
                )
        self.assertEqual(code, 2)
        self.assertIn("trailing-whitespace", err)


class StopGateTests(unittest.TestCase):
    def test_second_stop_is_let_through(self):
        with patch.object(stop, "run_argv") as run:
            code, _ = _run_main(stop, {"stop_hook_active": True}, Path("."))
        self.assertEqual(code, 0)
        run.assert_not_called()

    def test_failure_on_changed_files_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".pre-commit-config.yaml").write_text("repos: []\n")
            (root / "a.py").write_text("")
            failed = subprocess.CompletedProcess(
                [], 1, stdout="ruff....Failed", stderr=""
            )
            with (
                patch.object(stop.shutil, "which", return_value="/bin/pre-commit"),
                patch.object(stop, "changed_files", return_value=["a.py"]),
                patch.object(stop, "run_argv", return_value=failed) as run,
            ):
                code, err = _run_main(stop, {}, root)
        self.assertEqual(code, 2)
        self.assertIn("ruff", err)
        self.assertEqual(
            run.call_args.args[0], ["pre-commit", "run", "--files", "a.py"]
        )


if __name__ == "__main__":
    unittest.main()
