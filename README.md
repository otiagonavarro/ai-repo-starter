<div align="center">
  <img src="./assets/logo.svg" alt="forge" width="200" />
    <h1>ai-repo-starter</h1>
</div>

Inicializador de repositórios para **desenvolvimento assistido por IA**. Aplica, num repo novo ou existente, a estrutura que faz agentes (Claude Code, Cursor, Codex, Antigravity, OpenCode...) trabalharem com contexto, gates determinísticos e revisão medida — extraída de um monorepo de produção que já usa esse fluxo.

## O que o kit instala

| Camada | O quê | Módulo |
| --- | --- | --- |
| **Instruções** | `AGENTS.md` (fonte para qualquer agente) + `CLAUDE.md` (importa `@AGENTS.md` e `@REVIEW.md`), `CONTEXT.md` (glossário), `docs/adr/` | core |
| **Ciclo de vida** | `docs/intent/<key>-<slug>/{intent,spec,plan}.md + provenance.json` com as skills `intent-writer` → `spec-plan-writer` → `to-spec`/`to-tickets` | core |
| **Skills de engenharia** | `tdd`, `grill-me`, `grilling`, `codebase-design`, `handoff`, `pr-template` | core |
| **Revisão** | `REVIEW.md` (severidades 🔴🟡🟣, evidência `arquivo:linha`, "sempre verificar") e template de PR | core |
| **Gates** | Hooks do Claude Code: lint/test do projeto afetado a cada edição (`.ai/gates.toml`, agnóstico de stack), pre-commit antes do `git commit` e no fim do turno | hooks |
| **Revisão medida** | `/pre-pr-review` (Claude, Cursor e Codex revisando em sessão nova, só leitura), ledger `docs/code-reviews/*.jsonl` + `/review-log` + métricas, workflow `Review Ledger` | review |
| **Multi-ferramenta** | `.claude/` como fonte única; `tools/sync_agent_configs.py` gera `.agent/skills/` + `.agents/hooks.json` (Antigravity, com adapter dos hooks) e `.cursor/commands/`; workflow que falha com cópias desatualizadas; evals de disparo de skills | multitool |
| **Grafo de código** | Regras de uso do GitNexus (impacto antes de editar, `detect_changes` antes de commitar) | gitnexus |

Presets de stack para os gates e o pre-commit: `python` (uv + ruff + pytest), `node` (eslint, tsc, npm test), `go` (gofmt, vet, test) e `generic`.

## Uso

Requer Python 3.11+ (só biblioteca padrão), `git` e, para os gates, `pre-commit`.

### Repo novo a partir do template

```bash
gh repo create meu-projeto --template <owner>/ai-repo-starter --private --clone
cd meu-projeto
python3 starter/init.py --self          # pergunta nome, prefixo de ticket, preset e módulos
git add -A && git commit -m "chore: aplica ai-repo-starter"
```

`--self` renderiza o kit na raiz e remove a maquinaria do starter (`starter/`, `template/`, `presets/`, `tests/`).

### Repo existente

```bash
git clone --depth 1 <url-do-ai-repo-starter> ~/ai-repo-starter
python3 ~/ai-repo-starter/starter/init.py /caminho/do/repo --dry-run   # mostra o que mudaria
python3 ~/ai-repo-starter/starter/init.py /caminho/do/repo
```

Sem perguntas: `-y --name x --ticket-prefix PROJ --preset python --modules core,hooks,review`.

### Atualizar depois

```bash
git -C ~/ai-repo-starter pull
python3 ~/ai-repo-starter/starter/init.py /caminho/do/repo --update
```

A configuração escolhida fica em `.ai-starter.json` e é reaproveitada.

## Como ele trata o que já existe

Nada que o projeto escreveu é sobrescrito sem `--force`:

| Tipo | Exemplos | Comportamento |
| --- | --- | --- |
| **Gerenciado** | skills, hooks, `tools/`, workflows | Criado se não existe. Se existe e difere, a versão nova vai para `<arquivo>.starter-new`. Com `--update`, arquivo que o projeto não editou desde a última aplicação (hash no `.ai-starter.json`) é substituído. |
| **Semente** | `REVIEW.md`, `CONTEXT.md`, `.ai/gates.toml`, ledgers, `.pre-commit-config.yaml`, template de PR | Escrito uma única vez; depois é do projeto. |
| **Bloco** | `AGENTS.md`, `CLAUDE.md` | Só o trecho entre `<!-- ai-starter:start -->` e `<!-- ai-starter:end -->` é do starter. Escreva o resto fora do bloco. |
| **Merge** | `.gitignore`, `.claude/settings.json` | Acrescenta linhas e hooks que faltam; mantém permissões e hooks próprios. |

## Depois de aplicar

1. Preencha `CONTEXT.md` (glossário) e a linha 🔴 do `REVIEW.md` com o que é grave **no seu domínio**.
2. Ajuste `.ai/gates.toml`: comandos rápidos, um `[[project]]` por pasta num monorepo.
3. `pre-commit install` se quiser o mesmo gate em commits humanos.
4. Com o módulo gitnexus: `npx gitnexus@latest analyze`.
5. No GitHub, opcional: variável `REQUIRE_REVIEW_LOG=true` para exigir o registro de revisão em todo PR.

## Evoluir o kit

```text
template/<módulo>/
  files/      arquivos gerenciados (atualizáveis); ".tmpl" é renderizado
  seed/       arquivos escritos uma vez
  fragments/  AGENTS.md, CLAUDE.md, gitignore, settings.json, pre-commit.yaml
presets/<stack>/{gates.toml,pre-commit.yaml}
starter/init.py
tests/test_init.py
```

Em `.tmpl` e fragments: `{{ai.project_name}}`, `{{ai.description}}`, `{{ai.ticket_prefix}}`, `{{ai.ticket_example}}`, `{{ai.preset}}`, `{{ai.default_branch}}`, `{{ai.modules}}`, `{{ai.version}}`; e blocos de linha `{{if:<módulo>}}` … `{{endif}}`. Expressões `${{ github... }}` dos workflows passam intactas.

Skill nova: `template/<módulo>/files/.claude/skills/<nome>/SKILL.md`, uma linha na tabela de skills do fragment `AGENTS.md`, e casos positivos e negativos em `template/multitool/files/tools/evals/cases.json`. Suba o `VERSION`.

```bash
python3 -m unittest discover -s tests   # testa o starter, incluindo os testes do kit gerado
```
