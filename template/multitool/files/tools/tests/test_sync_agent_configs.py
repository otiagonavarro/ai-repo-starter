import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.sync_agent_configs import main, plan, sync

COMMAND = """---
name: "OPSX: Apply"
description: Implement tasks from an OpenSpec change
category: Workflow
tags: [workflow]
---

Implement the change.
"""


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class SyncAgentConfigsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _write(self.root / ".claude/skills/tdd/SKILL.md", "---\nname: tdd\n---\n")
        (self.root / ".claude/skills/not-a-skill").mkdir(parents=True)
        _write(self.root / ".claude/commands/opsx/apply.md", COMMAND)

    def tearDown(self):
        self._tmp.cleanup()

    def test_links_every_skill_into_antigravity(self):
        sync(self.root)

        link = self.root / ".agent/skills/tdd"
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), "../../.claude/skills/tdd")
        self.assertTrue((link / "SKILL.md").is_file())
        self.assertFalse((self.root / ".agent/skills/not-a-skill").exists())

    def test_publishes_commands_to_cursor_and_as_antigravity_skills(self):
        sync(self.root)

        cursor = (self.root / ".cursor/commands/opsx-apply.md").read_text(
            encoding="utf-8"
        )
        self.assertTrue(
            cursor.startswith('---\nname: "/opsx-apply"\nid: "opsx-apply"\n')
        )
        self.assertIn('category: "Workflow"', cursor)
        self.assertIn("from .claude/commands/opsx/apply.md", cursor)
        self.assertTrue(cursor.endswith("Implement the change.\n"))
        skill = (self.root / ".agent/skills/opsx-apply/SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertTrue(
            skill.startswith(
                '---\nname: "opsx-apply"\n'
                'description: "Implement tasks from an OpenSpec change"\n---\n'
            )
        )

    def test_writes_antigravity_hooks_that_call_the_adapter(self):
        sync(self.root)

        hooks = json.loads(
            (self.root / ".agents/hooks.json").read_text(encoding="utf-8")
        )
        events = hooks["claude-code-hooks"]
        self.assertEqual(set(events), {"PreToolUse", "PostToolUse", "Stop"})
        pre = events["PreToolUse"][0]
        self.assertEqual(pre["matcher"], ".*")
        self.assertIn('antigravity_adapter.py" PreToolUse', pre["hooks"][0]["command"])
        self.assertGreater(pre["hooks"][0]["timeout"], 180)
        self.assertIn('antigravity_adapter.py" Stop', events["Stop"][0]["command"])

    def test_second_sync_changes_nothing(self):
        sync(self.root)

        self.assertEqual(sync(self.root), [])
        self.assertEqual(main(["--check", "--repo-root", str(self.root)]), 0)

    def test_removes_outputs_whose_source_was_deleted(self):
        sync(self.root)
        (self.root / ".claude/skills/tdd/SKILL.md").unlink()
        (self.root / ".claude/commands/opsx/apply.md").unlink()

        sync(self.root)

        self.assertFalse((self.root / ".agent/skills/tdd").is_symlink())
        self.assertFalse((self.root / ".agent/skills/opsx-apply").exists())
        self.assertFalse((self.root / ".cursor/commands/opsx-apply.md").exists())

    def test_check_reports_drift_without_writing(self):
        self.assertEqual(main(["--check", "--repo-root", str(self.root)]), 1)

        self.assertFalse((self.root / ".agent").exists())
        self.assertIn(
            "symlink .agent/skills/tdd -> ../../.claude/skills/tdd", plan(self.root)
        )

    def test_write_mode_fails_when_it_changed_files(self):
        self.assertEqual(main(["--repo-root", str(self.root)]), 1)
        self.assertEqual(main(["--repo-root", str(self.root)]), 0)

    def test_command_with_a_skill_name_does_not_replace_the_skill(self):
        _write(self.root / ".claude/commands/tdd.md", COMMAND)

        sync(self.root)

        self.assertTrue((self.root / ".agent/skills/tdd").is_symlink())
        self.assertTrue((self.root / ".cursor/commands/tdd.md").is_file())

    def _hook(self, file_path: str) -> int:
        payload = json.dumps(
            {"tool_name": "Write", "tool_input": {"file_path": file_path}}
        )
        with patch("sys.stdin", new=io.StringIO(payload)):
            return main(["--hook", "--repo-root", str(self.root)])

    def test_hook_syncs_when_a_skill_is_edited(self):
        self.assertEqual(self._hook(str(self.root / ".claude/skills/tdd/SKILL.md")), 0)

        self.assertTrue((self.root / ".agent/skills/tdd").is_symlink())

    def test_hook_syncs_when_a_command_is_edited_with_a_relative_path(self):
        self.assertEqual(self._hook(".claude/commands/opsx/apply.md"), 0)

        self.assertTrue((self.root / ".cursor/commands/opsx-apply.md").is_file())

    def test_hook_ignores_other_edits_and_bad_payloads(self):
        self.assertEqual(self._hook(str(self.root / "services/app/main.py")), 0)
        self.assertEqual(self._hook("/elsewhere/.claude/skills/x/SKILL.md"), 0)
        with patch("sys.stdin", new=io.StringIO("not json")):
            self.assertEqual(main(["--hook", "--repo-root", str(self.root)]), 0)

        self.assertFalse((self.root / ".agent").exists())

    def test_hook_syncs_an_edit_inside_a_symlinked_skill(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            shared = Path(elsewhere) / "shared-skill"
            _write(shared / "SKILL.md", "---\nname: shared\n---\n")
            (self.root / ".claude/skills/shared").symlink_to(shared)

            self.assertEqual(
                self._hook(str(self.root / ".claude/skills/shared/SKILL.md")), 0
            )

        self.assertTrue((self.root / ".agent/skills/shared").is_symlink())

    def test_hook_ignores_a_non_string_file_path(self):
        payload = json.dumps({"tool_input": {"file_path": 123}})
        with patch("sys.stdin", new=io.StringIO(payload)):
            self.assertEqual(main(["--hook", "--repo-root", str(self.root)]), 0)

        self.assertFalse((self.root / ".agent").exists())

    def test_hook_and_check_cannot_be_combined(self):
        payload = json.dumps(
            {"tool_input": {"file_path": ".claude/skills/tdd/SKILL.md"}}
        )
        with (
            patch("sys.stdin", new=io.StringIO(payload)),
            patch("sys.stderr", new=io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            main(["--hook", "--check", "--repo-root", str(self.root)])

        self.assertFalse((self.root / ".agent").exists())

    def test_reads_frontmatter_after_leading_html_comments(self):
        _write(
            self.root / ".claude/commands/openspec/apply.md",
            "<!-- markdownlint-disable -->\n" + COMMAND,
        )

        sync(self.root)

        cursor = (self.root / ".cursor/commands/openspec-apply.md").read_text(
            encoding="utf-8"
        )
        self.assertIn('category: "Workflow"', cursor)
        self.assertIn('description: "Implement tasks from an OpenSpec change"', cursor)
        self.assertNotIn("tags: [workflow]", cursor)
        self.assertIn("<!-- markdownlint-disable -->\n", cursor.split("---\n", 2)[2])


if __name__ == "__main__":
    unittest.main()
