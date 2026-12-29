@AGENTS.md
@REVIEW.md

## Claude Code

- `.claude/` é a fonte única de skills, commands e hooks. Outras ferramentas recebem cópias geradas; nunca edite as cópias.
{{if:hooks}}
- Hooks em `.claude/settings.json`: a cada `Edit`/`Write`, `post_edit_gate.py` roda lint e testes do projeto afetado conforme `.ai/gates.toml` e bloqueia (exit 2) se falharem — corrija antes de seguir. Antes de `git commit`, `pre_commit_gate.py` roda o pre-commit. No fim do turno, `stop_gate.py` roda o pre-commit nos arquivos alterados.
{{endif}}
- Preferências pessoais vão em `CLAUDE.local.md` ou `.claude/settings.local.json` (ignorados pelo git), não aqui.
