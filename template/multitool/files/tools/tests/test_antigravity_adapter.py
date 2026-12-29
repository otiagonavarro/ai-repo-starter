import importlib.util
import io
import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import fcntl
except ImportError:  # Windows: the lock tests are skipped, the rest still runs
    fcntl = None

ADAPTER_PATH = (
    Path(__file__).resolve().parents[2] / ".claude/hooks/antigravity_adapter.py"
)
_spec = importlib.util.spec_from_file_location("antigravity_adapter", ADAPTER_PATH)
adapter = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(adapter)

# Saves the Claude payload and CLAUDE_PROJECT_DIR it received, then blocks.
BLOCKING_HOOK = 'cat > "$CLAUDE_PROJECT_DIR/payload.json"; echo "$CLAUDE_PROJECT_DIR" > "$CLAUDE_PROJECT_DIR/env.txt"; echo \'gate failed\' >&2; exit 2'


def _payload(tool: str, args: dict, conversation: str = "c1") -> dict:
    return {"conversationId": conversation, "toolCall": {"name": tool, "args": args}}


class AntigravityAdapterTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        state_patch = patch.object(adapter, "STATE_DIR", self.root / "state")
        state_patch.start()
        self.addCleanup(state_patch.stop)

    def tearDown(self):
        self._tmp.cleanup()

    def _settings(self, hooks: dict) -> None:
        (self.root / ".claude").mkdir(exist_ok=True)
        (self.root / ".claude/settings.json").write_text(json.dumps({"hooks": hooks}))

    def _hook(self, matcher: str | None, command: str) -> list:
        group = {"hooks": [{"type": "command", "command": command}]}
        if matcher is not None:
            group["matcher"] = matcher
        return [group]

    def test_pre_tool_use_exit_2_denies_with_the_hook_stderr(self):
        self._settings({"PreToolUse": self._hook("Bash", BLOCKING_HOOK)})

        response = adapter.handle(
            "PreToolUse",
            _payload("run_command", {"CommandLine": "git commit -m x"}),
            self.root,
        )

        self.assertEqual(response, {"decision": "deny", "reason": "gate failed"})
        sent = json.loads((self.root / "payload.json").read_text())
        self.assertEqual(sent["tool_name"], "Bash")
        self.assertEqual(sent["tool_input"], {"command": "git commit -m x"})
        self.assertEqual((self.root / "env.txt").read_text().strip(), str(self.root))

    def test_edit_tools_map_to_claude_edit_and_write_with_file_path(self):
        self._settings({"PreToolUse": self._hook("Edit|Write", BLOCKING_HOOK)})

        for tool, claude_tool in (
            ("write_to_file", "Write"),
            ("replace_file_content", "Edit"),
            ("multi_replace_file_content", "Edit"),
        ):
            adapter.handle(
                "PreToolUse", _payload(tool, {"TargetFile": "/repo/a.py"}), self.root
            )
            sent = json.loads((self.root / "payload.json").read_text())
            self.assertEqual(sent["tool_name"], claude_tool)
            self.assertEqual(sent["tool_input"], {"file_path": "/repo/a.py"})

    def test_pre_tool_use_allows_when_no_hook_matches(self):
        self._settings({"PreToolUse": self._hook("Bash", BLOCKING_HOOK)})

        response = adapter.handle(
            "PreToolUse", _payload("write_to_file", {"TargetFile": "a.py"}), self.root
        )

        self.assertEqual(response, {"decision": "allow"})
        self.assertFalse((self.root / "payload.json").exists())

    def test_unmapped_tools_only_run_catch_all_hooks(self):
        self._assert_catch_all_hook_denies_unmapped_tool("*")

    def test_non_blocking_failures_do_not_deny(self):
        self._settings({"PreToolUse": self._hook(None, "echo warn >&2; exit 1")})

        response = adapter.handle("PreToolUse", _payload("run_command", {}), self.root)

        self.assertEqual(response, {"decision": "allow"})

    def test_post_tool_use_failure_is_returned_at_the_next_stop(self):
        self._settings({"PostToolUse": self._hook("Edit|Write", BLOCKING_HOOK)})
        edit = _payload("replace_file_content", {"TargetFile": "a.py"})

        self.assertEqual(adapter.handle("PostToolUse", edit, self.root), {})
        first_stop = adapter.handle("Stop", {"conversationId": "c1"}, self.root)
        second_stop = adapter.handle("Stop", {"conversationId": "c1"}, self.root)

        self.assertEqual(first_stop, {"decision": "continue", "reason": "gate failed"})
        self.assertEqual(second_stop, {"decision": "stop"})

    def test_feedback_is_kept_per_conversation(self):
        self._settings({"PostToolUse": self._hook(None, BLOCKING_HOOK)})

        adapter.handle("PostToolUse", _payload("write_to_file", {}, "c1"), self.root)

        self.assertEqual(
            adapter.handle("Stop", {"conversationId": "c2"}, self.root),
            {"decision": "stop"},
        )

    def test_stop_continues_at_most_max_continues_times_in_a_row(self):
        self._settings({"Stop": self._hook(None, "echo 'still failing' >&2; exit 2")})

        decisions = [
            adapter.handle("Stop", {"conversationId": "c1"}, self.root)["decision"]
            for _ in range(adapter.MAX_CONTINUES + 1)
        ]

        self.assertEqual(decisions, ["continue"] * adapter.MAX_CONTINUES + ["stop"])

    def test_saved_feedback_is_readable_only_by_its_owner(self):
        self._settings({"PostToolUse": self._hook(None, BLOCKING_HOOK)})

        adapter.handle("PostToolUse", _payload("write_to_file", {}), self.root)

        state_dir = self.root / "state"
        self.assertEqual(stat.S_IMODE(state_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((state_dir / "c1.json").stat().st_mode), 0o600)

    @unittest.skipIf(fcntl is None, "needs fcntl file locks")
    def test_post_tool_use_waits_for_the_state_lock_instead_of_overwriting(self):
        self._settings({"PostToolUse": self._hook(None, "echo second >&2; exit 2")})
        state_dir = self.root / "state"
        state_dir.mkdir(mode=0o700)
        state_file = state_dir / "c1.json"
        state_file.write_text(json.dumps({"feedback": ["first"], "continues": 0}))
        script = (
            "import importlib.util, json, sys\n"
            f"spec = importlib.util.spec_from_file_location('a', {str(ADAPTER_PATH)!r})\n"
            "a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a)\n"
            f"a.STATE_DIR = __import__('pathlib').Path({str(state_dir)!r})\n"
            "payload = {'conversationId': 'c1', 'toolCall': {'name': 'write_to_file', 'args': {}}}\n"
            f"a.handle('PostToolUse', payload, __import__('pathlib').Path({str(self.root)!r}))\n"
        )

        with open(state_file, "r+") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            child = subprocess.Popen([sys.executable, "-B", "-c", script])
            with self.assertRaises(subprocess.TimeoutExpired):
                child.wait(timeout=1)
            # Simulates a concurrent PostToolUse saving feedback while the child waits.
            held.seek(0)
            held.truncate()
            held.write(json.dumps({"feedback": ["first", "parallel"], "continues": 0}))
            held.flush()
        self.assertEqual(child.wait(timeout=10), 0)

        response = adapter.handle("Stop", {"conversationId": "c1"}, self.root)
        self.assertEqual(response["reason"], "first\n\nparallel\n\nsecond")

    def test_non_blocking_failures_forward_stdout_and_stderr(self):
        self._settings(
            {
                "Stop": self._hook(
                    None, "echo 'hook failed on stdout'; echo detail >&2; exit 1"
                )
            }
        )
        stderr = io.StringIO()

        with patch("sys.stderr", new=stderr):
            response = adapter.handle("Stop", {"conversationId": "c1"}, self.root)

        self.assertEqual(response, {"decision": "stop"})
        self.assertIn("hook failed on stdout", stderr.getvalue())
        self.assertIn("detail", stderr.getvalue())

    def test_regex_catch_all_matcher_runs_for_unmapped_tools(self):
        self._assert_catch_all_hook_denies_unmapped_tool(".*")

    def _assert_catch_all_hook_denies_unmapped_tool(self, catch_all_matcher):
        self._settings(
            {
                "PreToolUse": (
                    self._hook("Bash", BLOCKING_HOOK)
                    + self._hook(catch_all_matcher, "exit 2")
                )
            }
        )
        response = adapter.handle("PreToolUse", _payload("browser_open", {}), self.root)
        self.assertEqual(response, {"decision": "deny", "reason": ""})
        self.assertFalse((self.root / "payload.json").exists())

    def test_finished_conversation_leaves_no_state_file(self):
        self._settings({"PostToolUse": self._hook(None, BLOCKING_HOOK)})

        adapter.handle("Stop", {"conversationId": "idle"}, self.root)
        adapter.handle("PostToolUse", _payload("write_to_file", {}), self.root)
        adapter.handle("Stop", {"conversationId": "c1"}, self.root)
        last = adapter.handle("Stop", {"conversationId": "c1"}, self.root)

        self.assertEqual(last, {"decision": "stop"})
        self.assertEqual(list((self.root / "state").iterdir()), [])

    @unittest.skipIf(fcntl is None, "needs fcntl file locks")
    def test_post_tool_use_reopens_a_state_file_deleted_while_waiting(self):
        self._settings({"PostToolUse": self._hook(None, "echo late >&2; exit 2")})
        state_dir = self.root / "state"
        state_dir.mkdir(mode=0o700)
        state_file = state_dir / "c1.json"
        state_file.write_text("{}")
        script = (
            "import importlib.util\n"
            f"spec = importlib.util.spec_from_file_location('a', {str(ADAPTER_PATH)!r})\n"
            "a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a)\n"
            f"a.STATE_DIR = __import__('pathlib').Path({str(state_dir)!r})\n"
            "payload = {'conversationId': 'c1', 'toolCall': {'name': 'write_to_file', 'args': {}}}\n"
            f"a.handle('PostToolUse', payload, __import__('pathlib').Path({str(self.root)!r}))\n"
        )

        with open(state_file, "r+") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            child = subprocess.Popen([sys.executable, "-B", "-c", script])
            with self.assertRaises(subprocess.TimeoutExpired):
                child.wait(timeout=1)
            # A Stop that finished the conversation deletes the file it had locked.
            state_file.unlink()
        self.assertEqual(child.wait(timeout=10), 0)

        response = adapter.handle("Stop", {"conversationId": "c1"}, self.root)
        self.assertEqual(response, {"decision": "continue", "reason": "late"})

    def test_runs_without_fcntl_or_getuid(self):
        with (
            patch.dict(sys.modules, {"fcntl": None}),
            patch.object(adapter.os, "getuid", None, create=True),
        ):
            spec = importlib.util.spec_from_file_location(
                "adapter_windows", ADAPTER_PATH
            )
            windows = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(windows)
        self.assertIsNone(windows.fcntl)
        windows.STATE_DIR = self.root / "state"
        self._settings({"PostToolUse": self._hook(None, BLOCKING_HOOK)})

        windows.handle("PostToolUse", _payload("write_to_file", {}), self.root)

        self.assertEqual(
            windows.handle("Stop", {"conversationId": "c1"}, self.root),
            {"decision": "continue", "reason": "gate failed"},
        )

    def test_without_fcntl_a_finished_conversation_empties_instead_of_deleting(self):
        with patch.dict(sys.modules, {"fcntl": None}):
            spec = importlib.util.spec_from_file_location(
                "adapter_windows", ADAPTER_PATH
            )
            windows = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(windows)
        windows.STATE_DIR = self.root / "state"
        self._settings({"PostToolUse": self._hook(None, BLOCKING_HOOK)})
        windows.handle("PostToolUse", _payload("write_to_file", {}), self.root)
        windows.handle("Stop", {"conversationId": "c1"}, self.root)

        # Windows raises PermissionError when deleting a file that is still open.
        with patch.object(Path, "unlink", side_effect=PermissionError):
            last = windows.handle("Stop", {"conversationId": "c1"}, self.root)

        self.assertEqual(last, {"decision": "stop"})
        self.assertEqual((self.root / "state" / "c1.json").read_text(), "")

    def test_invalid_settings_file_is_reported_not_silently_skipped(self):
        (self.root / ".claude").mkdir()
        (self.root / ".claude/settings.json").write_text("{not json")
        stderr = io.StringIO()

        with patch("sys.stderr", new=stderr):
            response = adapter.handle(
                "PreToolUse", _payload("run_command", {}), self.root
            )

        self.assertEqual(response, {"decision": "allow"})
        self.assertIn("ignoring .claude/settings.json", stderr.getvalue())

    def test_main_fails_open_when_the_adapter_breaks(self):
        with (
            patch.object(adapter, "handle", side_effect=RuntimeError("boom")),
            patch("sys.stdin", new=_Stdin("{}")),
            patch("builtins.print") as printed,
        ):
            self.assertEqual(adapter.main(["adapter", "PreToolUse"]), 0)

        self.assertEqual(printed.call_args.args[0], json.dumps({"decision": "allow"}))


class _Stdin:
    def __init__(self, text: str):
        self._text = text

    def read(self, *_):
        return self._text


if __name__ == "__main__":
    unittest.main()
