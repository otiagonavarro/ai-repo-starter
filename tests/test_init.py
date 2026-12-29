import importlib.util
import io
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "starter_init", ROOT / "starter" / "init.py"
)
init = importlib.util.module_from_spec(_spec)
sys.modules["starter_init"] = init  # dataclasses look the module up while it loads
_spec.loader.exec_module(init)
PLACEHOLDER = "¦"  # the authoring placeholder for a backtick must never leak


def run(target, *args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = init.main([str(target), "-y", "--no-sync", *args])
    return code, out.getvalue()


class TempRepo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name).resolve() / "repo"
        self.repo.mkdir()

    def read(self, rel):
        return (self.repo / rel).read_text(encoding="utf-8")


class RenderTests(unittest.TestCase):
    def test_variables_and_module_conditionals(self):
        text = "a {{ai.project_name}}\n{{if:review}}\nreview on\n{{endif}}\n{{if:gitnexus}}\ngn on\n{{endif}}\n"
        out = init.render(text, {"project_name": "x"}, ["core", "review"], "t")
        self.assertEqual(out, "a x\nreview on\n")

    def test_nested_conditionals_need_every_module(self):
        text = "{{if:review}}\n{{if:hooks}}\nboth\n{{endif}}\n{{endif}}\n"
        self.assertEqual(init.render(text, {}, ["review"], "t"), "")
        self.assertEqual(init.render(text, {}, ["review", "hooks"], "t"), "both\n")

    def test_unknown_variable_module_or_unbalanced_block_is_an_error(self):
        for text in (
            "{{ai.nope}}",
            "{{if:nope}}\n{{endif}}\n",
            "{{if:review}}\n",
            "{{endif}}\n",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                init.render(text, {}, [], "t")

    def test_github_expressions_are_left_alone(self):
        text = "x: $" + "{{ github.event.number }}\n"
        self.assertEqual(init.render(text, {}, [], "t"), text)

    def test_every_preset_and_module_combination_renders_cleanly(self):
        optional = [m for m in init.MODULES if m != "core"]
        for preset in init.PRESETS:
            for size in range(len(optional) + 1):
                for combo in itertools.combinations(optional, size):
                    config = init.Config(
                        "demo", preset=preset, modules=["core", *combo]
                    )
                    with self.subTest(preset=preset, modules=combo):
                        items = init.build_plan(config)
                        paths = [i.path for i in items]
                        self.assertEqual(
                            len(paths), len(set(paths)), "duplicate output path"
                        )
                        for item in items:
                            self.assertNotIn("{{ai.", item.content, item.path)
                            self.assertNotIn("{{if:", item.content, item.path)
                            self.assertNotIn("{{endif", item.content, item.path)
                            self.assertNotIn(PLACEHOLDER, item.content, item.path)
                            if item.path.endswith(".json"):
                                json.loads(item.content or "{}")

    def test_skills_and_tools_of_disabled_modules_are_not_planned(self):
        paths = {i.path for i in init.build_plan(init.Config("demo", modules=["core"]))}
        self.assertIn(".claude/skills/intent-writer/SKILL.md", paths)
        self.assertNotIn(".claude/skills/review-log/SKILL.md", paths)
        self.assertNotIn(".claude/settings.json", paths)
        self.assertNotIn(".ai/gates.toml", paths)


class ApplyTests(TempRepo):
    def test_fresh_repo_gets_the_kit_and_a_manifest(self):
        code, _ = run(
            self.repo, "--name", "demo", "--ticket-prefix", "dem", "--preset", "python"
        )
        self.assertEqual(code, 0)
        self.assertIn("DEM-123", self.read("AGENTS.md"))
        self.assertIn("@AGENTS.md", self.read("CLAUDE.md"))
        manifest = json.loads(self.read(".ai-starter.json"))
        self.assertEqual(manifest["config"]["preset"], "python")
        self.assertIn(".claude/skills/tdd/SKILL.md", manifest["files"])
        self.assertNotIn("REVIEW.md", manifest["files"])  # seeds are project-owned

    def test_second_run_changes_nothing(self):
        run(self.repo)
        _, out = run(self.repo)
        for icon in (" + ", " ~ ", " ? ", " ! "):
            self.assertNotIn(icon, out)

    def test_edited_managed_file_is_kept_and_new_version_goes_next_to_it(self):
        run(self.repo)
        skill = self.repo / ".claude/skills/tdd/SKILL.md"
        skill.write_text("mine\n")
        run(self.repo, "--update")
        self.assertEqual(skill.read_text(), "mine\n")
        self.assertTrue(
            (self.repo / ".claude/skills/tdd/SKILL.md.starter-new").exists()
        )

    def test_update_replaces_untouched_files_but_not_edited_ones(self):
        run(self.repo)
        untouched = self.repo / ".claude/skills/handoff/SKILL.md"
        edited = self.repo / ".claude/skills/tdd/SKILL.md"
        manifest = json.loads(self.read(".ai-starter.json"))
        # Simulate files written by an older starter version.
        for path in (untouched, edited):
            path.write_text("old\n")
            manifest["files"][path.relative_to(self.repo).as_posix()] = init.sha256(
                "old\n"
            )
        (self.repo / ".ai-starter.json").write_text(json.dumps(manifest))
        edited.write_text("old, then edited by the project\n")

        run(self.repo, "--update")
        self.assertNotEqual(untouched.read_text(), "old\n")
        self.assertEqual(edited.read_text(), "old, then edited by the project\n")
        self.assertTrue(Path(str(edited) + ".starter-new").exists())
        # The edited file keeps the old hash, so a later --update still sees the edit.
        hashes = json.loads(self.read(".ai-starter.json"))["files"]
        self.assertEqual(hashes[".claude/skills/tdd/SKILL.md"], init.sha256("old\n"))

    def test_without_update_even_untouched_old_files_are_not_replaced(self):
        run(self.repo)
        skill = self.repo / ".claude/skills/handoff/SKILL.md"
        manifest = json.loads(self.read(".ai-starter.json"))
        skill.write_text("old\n")
        manifest["files"][".claude/skills/handoff/SKILL.md"] = init.sha256("old\n")
        (self.repo / ".ai-starter.json").write_text(json.dumps(manifest))
        run(self.repo)
        self.assertEqual(skill.read_text(), "old\n")

    def test_force_overwrites_edits(self):
        run(self.repo)
        skill = self.repo / ".claude/skills/tdd/SKILL.md"
        skill.write_text("mine\n")
        run(self.repo, "--force")
        self.assertNotEqual(skill.read_text(), "mine\n")

    def test_seed_files_are_never_overwritten(self):
        (self.repo / "REVIEW.md").write_text("our rules\n")
        run(self.repo, "--force")
        self.assertEqual(self.read("REVIEW.md"), "our rules\n")

    def test_existing_agents_md_keeps_its_text_and_block_is_replaced_in_place(self):
        (self.repo / "AGENTS.md").write_text("# Ours\n\nkeep me\n")
        run(self.repo, "--name", "first")
        (self.repo / "AGENTS.md").write_text(self.read("AGENTS.md") + "\ntail\n")
        (self.repo / ".ai-starter.json").unlink()  # let --name change
        run(self.repo, "--name", "second")
        text = self.read("AGENTS.md")
        self.assertTrue(text.startswith("# Ours\n\nkeep me\n"))
        self.assertTrue(text.endswith("tail\n"))
        self.assertEqual(text.count("ai-starter:start"), 1)
        self.assertIn("# second", text)
        self.assertNotIn("# first", text)

    def test_gitignore_gets_only_missing_lines(self):
        (self.repo / ".gitignore").write_text(".venv/\n.scratch/")
        run(self.repo)
        run(self.repo)
        lines = self.read(".gitignore").splitlines()
        self.assertEqual(lines.count(".scratch/"), 1)
        self.assertEqual(lines.count("# ai-repo-starter"), 1)
        self.assertEqual(lines[0], ".venv/")
        self.assertIn(".pre-pr-review/", lines)

    def test_settings_keep_user_permissions_and_hooks_without_duplicates(self):
        (self.repo / ".claude").mkdir()
        own = {
            "permissions": {"allow": ["Bash(make test)"]},
            "hooks": {
                "Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]
            },
        }
        (self.repo / ".claude/settings.json").write_text(json.dumps(own))
        run(self.repo)
        run(self.repo)
        settings = json.loads(self.read(".claude/settings.json"))
        self.assertEqual(settings["permissions"], own["permissions"])
        commands = [h["command"] for g in settings["hooks"]["Stop"] for h in g["hooks"]]
        self.assertEqual(commands[0], "echo mine")
        self.assertEqual(len(commands), 2)

    def test_invalid_settings_are_left_alone(self):
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.json").write_text("{not json")
        _, out = run(self.repo)
        self.assertEqual(self.read(".claude/settings.json"), "{not json")
        self.assertIn("invalid JSON", out)

    def test_saved_config_is_reused_by_later_runs(self):
        run(
            self.repo,
            "--name",
            "demo",
            "--modules",
            "core,review",
            "--ticket-prefix",
            "abc",
        )
        run(self.repo, "--update")
        config = json.loads(self.read(".ai-starter.json"))["config"]
        self.assertEqual(config["modules"], ["core", "review"])
        self.assertEqual(config["ticket_prefix"], "abc")
        self.assertFalse((self.repo / ".claude/settings.json").exists())

    def test_dry_run_writes_nothing(self):
        run(self.repo, "--dry-run")
        self.assertEqual(list(self.repo.iterdir()), [])

    def test_preset_is_detected_from_the_repo(self):
        (self.repo / "package.json").write_text("{}")
        run(self.repo)
        self.assertIn("eslint", self.read(".ai/gates.toml"))

    def test_unknown_module_is_rejected(self):
        with self.assertRaises(SystemExit):
            run(self.repo, "--modules", "core,nope")

    def test_starter_refuses_to_initialize_itself_without_self(self):
        with redirect_stdout(io.StringIO()):
            code = init.main([str(ROOT), "-y"])
        self.assertEqual(code, 2)


class GeneratedKitTests(TempRepo):
    """The rendered kit works: its own tests pass and its generated configs are in sync."""

    def test_full_kit_tests_and_sync_pass(self):
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        code, out = run(self.repo, "--preset", "python")
        self.assertEqual(code, 0, out)
        sync = [sys.executable, "-B", "tools/sync_agent_configs.py"]
        subprocess.run(sync, cwd=self.repo, capture_output=True)
        check = subprocess.run(
            [*sync, "--check"], cwd=self.repo, capture_output=True, text=True
        )
        self.assertEqual(check.returncode, 0, check.stderr)
        tests = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "unittest",
                "discover",
                "-s",
                "tools/tests",
                "-t",
                ".",
            ],
            cwd=self.repo,
            capture_output=True,
            text=True,
        )
        self.assertEqual(tests.returncode, 0, tests.stderr[-3000:])
        ledger = subprocess.run(
            [sys.executable, "-B", "tools/code_review_report.py", "--check"],
            cwd=self.repo,
        )
        self.assertEqual(ledger.returncode, 0)


class SelfModeTests(unittest.TestCase):
    def test_self_mode_renders_in_place_and_removes_the_starter(self):
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "new-project"
            shutil.copytree(
                ROOT, clone, ignore=shutil.ignore_patterns(".git", "__pycache__")
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "starter/init.py",
                    "--self",
                    "-y",
                    "--no-sync",
                    "--name",
                    "novo",
                ],
                cwd=clone,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            for rel in init.SELF_CLEANUP:
                self.assertFalse((clone / rel).exists(), rel)
            self.assertIn("# novo", (clone / "README.md").read_text())
            self.assertTrue((clone / "AGENTS.md").exists())


if __name__ == "__main__":
    unittest.main()
