## Gates automáticos

- `.ai/gates.toml` define, por projeto/pasta, os comandos de format, lint, typecheck e test. Em Claude Code (e Cursor/Antigravity, via hooks) eles rodam a cada edição; em outros agentes, **rode você mesmo** os comandos do projeto afetado antes de declarar a tarefa pronta.
- `pre-commit run --files <arquivos>` antes de terminar; o commit também passa por ele.
