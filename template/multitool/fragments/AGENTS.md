## Várias ferramentas, uma fonte

- `.claude/` é a fonte única de skills, commands e hooks. `tools/sync_agent_configs.py` gera o que as outras ferramentas precisam — **nunca edite as cópias**:
  - **Cursor** lê `.claude/skills/` e os hooks de `.claude/settings.json` nativamente (ative uma vez *Settings → Rules, Skills, Subagents → Include third-party Plugins, Skills, and other configs*); commands viram `.cursor/commands/<grupo>-<nome>.md`.
  - **Antigravity** recebe um symlink por skill em `.agent/skills/` e `.agents/hooks.json`, que roda `.claude/hooks/antigravity_adapter.py` (traduz ferramentas e códigos de saída dos hooks do Claude).
  - **Codex, OpenCode, Gemini e outros** leem este `AGENTS.md`; as skills estão em `.claude/skills/<nome>/SKILL.md` para quando a tarefa pedir.
- O hook de edição, o pre-commit (`sync-agent-configs`) e o workflow `Agent Configs` mantêm as cópias em dia.
- Mudou a `description` de uma skill? Rode `python3 tools/evals/trigger_accuracy.py` (ver `tools/evals/README.md`).
