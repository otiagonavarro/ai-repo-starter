#!/usr/bin/env python3
"""Apply the AI-assisted development kit of ai-repo-starter to a repository.

Usage:
    python3 starter/init.py [TARGET]            # new or existing repository
    python3 starter/init.py --self              # repo created from the GitHub template
    python3 starter/init.py TARGET --update     # pull kit improvements later

Nothing the project owns is overwritten:

- managed files (skills, hooks, tools) are written when missing; when they exist
  and differ, the new version lands next to them as `<file>.starter-new`.
  With `--update`, a managed file still identical to what the starter wrote last
  time (hash in `.ai-starter.json`) is replaced in place.
- seed files (REVIEW.md, CONTEXT.md, ledgers, gates.toml...) are written only once.
- AGENTS.md and CLAUDE.md get a block between ai-starter markers; text outside
  the block is never touched.
- .gitignore gets missing lines; .claude/settings.json gets missing hooks.

Standard library only; needs Python 3.11+.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

STARTER_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = STARTER_ROOT / "template"
PRESETS_DIR = STARTER_ROOT / "presets"
MODULES = ("core", "hooks", "review", "multitool", "gitnexus")
PRESETS = ("python", "node", "go", "generic")
MANIFEST = ".ai-starter.json"
CONFLICT_SUFFIX = ".starter-new"
BLOCK_START = (
    "<!-- ai-starter:start (managed by ai-repo-starter; edit outside this block) -->"
)
BLOCK_END = "<!-- ai-starter:end -->"
BLOCK_RE = re.compile(
    r"<!-- ai-starter:start[^>]*-->.*?<!-- ai-starter:end -->", re.DOTALL
)
VAR_RE = re.compile(r"\{\{ai\.([a-z_]+)\}\}")
IF_RE = re.compile(r"^\s*\{\{if:([a-z]+)\}\}\s*$")
ENDIF_RE = re.compile(r"^\s*\{\{endif\}\}\s*$")
# What --self removes after rendering: the starter's own machinery.
SELF_CLEANUP = (
    "starter",
    "template",
    "presets",
    "tests",
    "init.sh",
    "VERSION",
    ".github/workflows/starter-ci.yml",
)


@dataclass
class Config:
    project_name: str
    description: str = ""
    ticket_prefix: str = ""
    preset: str = "generic"
    default_branch: str = "main"
    modules: list[str] = field(default_factory=lambda: list(MODULES))

    def variables(self) -> dict[str, str]:
        prefix = self.ticket_prefix.strip().upper() or "TICKET"
        return {
            "project_name": self.project_name,
            "description": self.description or "TODO: descreva o projeto em uma frase.",
            "ticket_prefix": prefix,
            "ticket_example": f"{prefix}-123",
            "preset": self.preset,
            "default_branch": self.default_branch,
            "modules": ", ".join(self.modules),
            "version": starter_version(),
        }


@dataclass
class Item:
    """One output of the kit: what to write at `path` and how to merge it."""

    path: str
    content: str
    strategy: str  # managed | seed | block | lines | settings
    mode: int | None = None


@dataclass
class Result:
    path: str
    status: str  # created | updated | overwritten | unchanged | conflict | skipped
    detail: str = ""


def starter_version() -> str:
    path = STARTER_ROOT / "VERSION"
    return path.read_text(encoding="utf-8").strip() if path.exists() else "0.0.0"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------- render


def render(
    text: str, variables: dict[str, str], modules: list[str], source: str
) -> str:
    """Substitute {{ai.var}}; keep {{if:module}} ... {{endif}} lines only for enabled modules."""
    out: list[str] = []
    stack: list[bool] = []
    for number, line in enumerate(text.splitlines(keepends=True), start=1):
        if match := IF_RE.match(line):
            if match.group(1) not in MODULES:
                raise ValueError(
                    f"{source}:{number}: unknown module {match.group(1)!r}"
                )
            stack.append(match.group(1) in modules)
            continue
        if ENDIF_RE.match(line):
            if not stack:
                raise ValueError(f"{source}:{number}: endif without if")
            stack.pop()
            continue
        if all(stack):
            out.append(line)
    if stack:
        raise ValueError(f"{source}: unclosed if")

    def substitute(match: re.Match) -> str:
        name = match.group(1)
        if name not in variables:
            raise ValueError(f"{source}: unknown variable ai.{name}")
        return variables[name]

    return VAR_RE.sub(substitute, "".join(out))


def _walk(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        p
        for p in directory.rglob("*")
        if p.is_file() and p.name != ".DS_Store" and "__pycache__" not in p.parts
    )


def _render_file(path: Path, config: Config) -> str:
    return render(
        path.read_text(encoding="utf-8"),
        config.variables(),
        config.modules,
        str(path.relative_to(STARTER_ROOT)),
    )


def _fragment(module: str, name: str, config: Config) -> str | None:
    path = TEMPLATE_DIR / module / "fragments" / name
    return _render_file(path, config) if path.exists() else None


def build_plan(config: Config) -> list[Item]:
    """Every output of the kit for `config`, in a deterministic order."""
    items: list[Item] = []
    for module in config.modules:
        for kind, strategy in (("files", "managed"), ("seed", "seed")):
            base = TEMPLATE_DIR / module / kind
            for source in _walk(base):
                rel = source.relative_to(base).as_posix()
                if rel.endswith(".tmpl"):
                    rel, text = rel[: -len(".tmpl")], _render_file(source, config)
                else:
                    text = source.read_text(encoding="utf-8")
                mode = 0o755 if os.access(source, os.X_OK) else None
                items.append(Item(rel, text, strategy, mode))

    agents = [
        f.strip() for m in config.modules if (f := _fragment(m, "AGENTS.md", config))
    ]
    items.append(Item("AGENTS.md", "\n\n".join(agents) + "\n", "block"))
    if claude := _fragment("core", "CLAUDE.md", config):
        items.append(Item("CLAUDE.md", claude.strip() + "\n", "block"))

    ignore: list[str] = []
    for module in config.modules:
        if fragment := _fragment(module, "gitignore", config):
            ignore += [line for line in fragment.splitlines() if line.strip()]
    if ignore:
        items.append(
            Item(".gitignore", "\n".join(dict.fromkeys(ignore)) + "\n", "lines")
        )

    hooks: dict[str, list] = {}
    for module in config.modules:
        if fragment := _fragment(module, "settings.json", config):
            for event, groups in json.loads(fragment).get("hooks", {}).items():
                hooks.setdefault(event, []).extend(groups)
    if hooks:
        items.append(
            Item(
                ".claude/settings.json",
                json.dumps({"hooks": hooks}, indent=2) + "\n",
                "settings",
            )
        )

    items.append(Item(".pre-commit-config.yaml", _pre_commit_config(config), "seed"))
    if "hooks" in config.modules:
        gates = PRESETS_DIR / config.preset / "gates.toml"
        items.append(Item(".ai/gates.toml", _render_file(gates, config), "seed"))
    return items


def _pre_commit_config(config: Config) -> str:
    parts = [
        f"# pre-commit for {config.project_name} (ai-repo-starter, preset {config.preset}).\n"
        "# The Claude Code Stop hook and /pre-pr-review run it; `pre-commit install`\n"
        "# also enforces it on every git commit.\n"
        "repos:\n"
    ]
    sources = [
        TEMPLATE_DIR / "core" / "fragments" / "pre-commit.yaml",
        PRESETS_DIR / config.preset / "pre-commit.yaml",
        *(
            TEMPLATE_DIR / m / "fragments" / "pre-commit.yaml"
            for m in config.modules
            if m != "core"
        ),
    ]
    for path in sources:
        if path.exists():
            text = _render_file(path, config)
            parts.append(text if text.endswith("\n") else text + "\n")
    return "".join(parts)


# ---------------------------------------------------------------------- merge


def merge_block(existing: str | None, body: str) -> str:
    block = f"{BLOCK_START}\n{body.rstrip()}\n{BLOCK_END}"
    if existing is None:
        return block + "\n"
    if BLOCK_RE.search(existing):
        return BLOCK_RE.sub(lambda _: block, existing, count=1)
    return existing.rstrip() + "\n\n" + block + "\n"


def merge_lines(existing: str | None, lines_text: str) -> str:
    current = existing or ""
    present = {line.strip() for line in current.splitlines()}
    missing = [line for line in lines_text.splitlines() if line.strip() not in present]
    if not missing:
        return current
    if current and not current.endswith("\n"):
        current += "\n"
    header = "# ai-repo-starter"
    if header not in present:
        missing.insert(0, ("\n" if current else "") + header)
    return current + "\n".join(missing) + "\n"


def merge_settings(existing: str | None, fragment: str) -> str:
    current = json.loads(existing) if existing and existing.strip() else {}
    hooks = current.setdefault("hooks", {})
    for event, groups in json.loads(fragment)["hooks"].items():
        target = hooks.setdefault(event, [])
        known = {
            (g.get("matcher"), h.get("command"))
            for g in target
            for h in g.get("hooks", [])
        }
        for group in groups:
            fresh = [
                h
                for h in group["hooks"]
                if (group.get("matcher"), h.get("command")) not in known
            ]
            if fresh:
                target.append({**group, "hooks": fresh})
    return json.dumps(current, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------------- apply


def _resolve(
    item: Item,
    existing: str | None,
    previous: dict[str, str],
    update: bool,
    force: bool,
):
    """(new content or None, status, detail) for one item."""
    if item.strategy == "block":
        return merge_block(existing, item.content), None, ""
    if item.strategy == "lines":
        return merge_lines(existing, item.content), None, ""
    if item.strategy == "settings":
        try:
            return merge_settings(existing, item.content), None, ""
        except json.JSONDecodeError as error:
            return None, "skipped", f"invalid JSON, hooks not merged: {error}"
    if item.strategy == "seed":
        if existing is not None:
            return None, "skipped", "project-owned seed file already exists"
        return item.content, None, ""
    # managed
    if existing is None or existing == item.content:
        return item.content, None, ""
    untouched = previous.get(item.path) == sha256(existing)
    if force and not untouched:
        return item.content, "overwritten", ""
    if update and untouched:
        return item.content, "updated", ""
    return (
        None,
        "conflict",
        f"local edits kept; new version in {item.path}{CONFLICT_SUFFIX}",
    )


def apply(
    target: Path,
    items: list[Item],
    *,
    previous: dict[str, str],
    update: bool = False,
    force: bool = False,
    dry_run: bool = False,
) -> tuple[list[Result], dict[str, str]]:
    """Write `items` under `target`; return the results and the managed-file hashes."""
    results: list[Result] = []
    hashes: dict[str, str] = {}
    for item in items:
        path = target / item.path
        existing = path.read_text(encoding="utf-8") if path.is_file() else None
        new, status, detail = _resolve(item, existing, previous, update, force)

        if item.strategy == "managed":
            if status == "conflict":
                if item.path in previous:  # keep tracking what we wrote last time
                    hashes[item.path] = previous[item.path]
                if not dry_run:
                    conflict = target / (item.path + CONFLICT_SUFFIX)
                    conflict.write_text(item.content, encoding="utf-8")
            else:
                hashes[item.path] = sha256(item.content)
        if new is None:
            results.append(Result(item.path, status or "skipped", detail))
            continue
        if existing == new:
            results.append(Result(item.path, "unchanged"))
            continue
        if not dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(new, encoding="utf-8")
            if item.mode:
                path.chmod(item.mode)
        results.append(
            Result(
                item.path,
                status or ("created" if existing is None else "updated"),
                detail,
            )
        )
    return results, hashes


# ------------------------------------------------------------------------ cli


def detect_preset(target: Path) -> str:
    if any(
        (target / f).exists() for f in ("pyproject.toml", "uv.lock", "requirements.txt")
    ):
        return "python"
    if (target / "package.json").exists():
        return "node"
    if (target / "go.mod").exists():
        return "go"
    return "generic"


def load_manifest(target: Path) -> dict:
    path = target / MANIFEST
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _ask(question: str, default: str) -> str:
    answer = input(f"{question} [{default}]: ").strip()
    return answer or default


def _modules(value: str) -> list[str]:
    chosen = {m.strip() for m in value.split(",") if m.strip()}
    if unknown := chosen - set(MODULES):
        raise SystemExit(
            f"unknown modules: {', '.join(sorted(unknown))} (known: {', '.join(MODULES)})"
        )
    return [m for m in MODULES if m in chosen | {"core"}]


def build_config(args: argparse.Namespace, target: Path, manifest: dict) -> Config:
    saved = manifest.get("config", {})

    def pick(flag, key, default):
        return flag if flag is not None else saved.get(key, default)

    config = Config(
        project_name=pick(args.name, "project_name", target.name),
        description=pick(args.description, "description", ""),
        ticket_prefix=pick(args.ticket_prefix, "ticket_prefix", ""),
        preset=pick(args.preset, "preset", detect_preset(target)),
        default_branch=pick(args.default_branch, "default_branch", "main"),
        modules=_modules(args.modules)
        if args.modules
        else _modules(",".join(saved.get("modules", MODULES))),
    )
    if not args.yes and not manifest and sys.stdin.isatty():
        config.project_name = _ask("Nome do projeto", config.project_name)
        config.description = _ask("Descrição em uma frase", config.description)
        config.ticket_prefix = _ask(
            "Prefixo dos tickets (ex. PROJ; vazio = sem tracker)", config.ticket_prefix
        )
        config.preset = _ask(f"Preset de stack ({'|'.join(PRESETS)})", config.preset)
        config.modules = _modules(
            _ask(f"Módulos ({','.join(MODULES)})", ",".join(config.modules))
        )
    if config.preset not in PRESETS:
        raise SystemExit(
            f"unknown preset {config.preset!r} (known: {', '.join(PRESETS)})"
        )
    return config


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "target", nargs="?", default=".", help="repository to initialize"
    )
    parser.add_argument(
        "--self",
        dest="self_mode",
        action="store_true",
        help="initialize the repo this starter lives in (created from the template), then remove the starter",
    )
    parser.add_argument("--name")
    parser.add_argument("--description")
    parser.add_argument(
        "--ticket-prefix", help="issue key prefix, e.g. PROJ for PROJ-123"
    )
    parser.add_argument("--preset", choices=PRESETS)
    parser.add_argument(
        "--modules",
        help=f"comma-separated subset of {','.join(MODULES)} (core is always on)",
    )
    parser.add_argument("--default-branch")
    parser.add_argument(
        "--update",
        action="store_true",
        help="replace managed files not edited since the last run",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="overwrite managed files even when edited locally",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show what would change; write nothing"
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="no questions: flags, saved config and defaults",
    )
    parser.add_argument(
        "--no-sync", action="store_true", help="do not run tools/sync_agent_configs.py"
    )
    return parser.parse_args(argv)


ICONS = {
    "created": "+",
    "updated": "~",
    "overwritten": "!",
    "unchanged": "=",
    "conflict": "?",
    "skipped": "-",
}


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 11):
        print("ai-repo-starter needs Python 3.11+", file=sys.stderr)
        return 2
    args = parse_args(sys.argv[1:] if argv is None else argv)
    target = (STARTER_ROOT if args.self_mode else Path(args.target)).resolve()
    if not target.is_dir():
        print(f"{target} is not a directory", file=sys.stderr)
        return 2
    if target == STARTER_ROOT and not args.self_mode:
        print(
            "Refusing to initialize the starter itself; --self is for a repo created from the template.",
            file=sys.stderr,
        )
        return 2

    manifest = load_manifest(target)
    config = build_config(args, target, manifest)
    if args.self_mode and not args.dry_run:
        (target / "README.md").unlink(
            missing_ok=True
        )  # it describes the starter, not the project

    results, hashes = apply(
        target,
        build_plan(config),
        previous=manifest.get("files", {}),
        update=args.update,
        force=args.force,
        dry_run=args.dry_run,
    )
    for result in results:
        if result.status != "unchanged":
            print(
                f"  {ICONS[result.status]} {result.path}"
                + (f"  ({result.detail})" if result.detail else "")
            )
    if args.dry_run:
        print("\n(dry run: nothing written)")
        return 0

    (target / MANIFEST).write_text(
        json.dumps(
            {
                "version": starter_version(),
                "config": asdict(config),
                "files": dict(sorted(hashes.items())),
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    if "multitool" in config.modules and not args.no_sync:
        subprocess.run(
            [sys.executable, "-B", "tools/sync_agent_configs.py"],
            cwd=target,
            check=False,
        )
    if args.self_mode:
        for rel in SELF_CLEANUP:
            path = target / rel
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()

    conflicts = sum(r.status == "conflict" for r in results)
    print(f"\nai-repo-starter {starter_version()} -> {target}")
    print(f"preset {config.preset}; módulos {', '.join(config.modules)}")
    if conflicts:
        print(
            f"{conflicts} arquivo(s) com edição local: compare com o {CONFLICT_SUFFIX} ao lado e apague-o."
        )
    print("Próximos passos:")
    print(
        "  - Ajuste AGENTS.md (fora do bloco), REVIEW.md e CONTEXT.md ao domínio do projeto."
    )
    if "hooks" in config.modules:
        print(
            "  - Confira os comandos de lint/test em .ai/gates.toml; rode `pre-commit install` se quiser o gate no git."
        )
    if "gitnexus" in config.modules:
        print(
            "  - Indexe o código: `npx gitnexus@latest analyze` (gera o bloco e as skills do GitNexus)."
        )
    print("  - git add -A && git commit -m 'chore: aplica ai-repo-starter'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
