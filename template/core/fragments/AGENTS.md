# {{ai.project_name}} — instruções para agentes de IA

{{ai.description}}

Este arquivo vale para qualquer agente (Claude Code, Cursor, Codex, OpenCode, Antigravity, Gemini). O `CLAUDE.md` o importa.

## Onde está o contexto

| Arquivo | Para quê |
| --- | --- |
| `CONTEXT.md` | Glossário do domínio. Use esses nomes em código, testes, specs e tickets. |
| `docs/adr/` | Decisões de arquitetura aceitas. Não proponha de novo o que um ADR já recusou sem dizer por quê. |
| `REVIEW.md` | O que uma revisão reporta, com qual severidade e com qual evidência. |
| `docs/intent/<key>-<slug>/` | `intent.md` → `spec.md` → `plan.md` de cada mudança. |

## Regras de trabalho

- **Mudança não trivial começa no ciclo de vida.** Pedidos de "proposta", "spec" ou "plano" vão para `intent-writer` e depois `spec-plan-writer`. Nada é implementado sem `plan.md` aprovado; correções pequenas e óbvias não precisam do ciclo.
- **Fatos você busca; decisões a pessoa toma.** Leia o código antes de perguntar o que o código responde. Pergunte o que é escolha de produto ou de arquitetura.
- **Teste primeiro** (skill `tdd`): um teste novo falha sem a mudança que cobre. Valores esperados vêm de fonte independente, não recalculados como o código faz.
- **Evidência.** Afirmações sobre comportamento citam `arquivo:linha`. Não deduza comportamento pelo nome de uma função.
- **Segredos e dados pessoais** nunca vão para código, log, commit, prompt de serviço externo ou memória do agente.
- **Artefato gerado** é regenerado no mesmo PR que muda sua fonte.
- Commits seguem Conventional Commits (`feat(escopo): ...`, `fix: ...`). Tickets usam a chave `{{ai.ticket_example}}`.

## Ciclo de vida: intent → spec → plan

1. `intent-writer` entrevista o dono e grava `docs/intent/<key>-<slug>/intent.md` (`Status: approved` depois da aprovação) e `provenance.json`.
2. `spec-plan-writer` gera `spec.md` (requisitos `Requirement`/`Scenario` WHEN/THEN + design) e, depois de aprovado, `plan.md` (arquivos, ordem, riscos, rollback, prova).
3. Opcional: `to-spec` sintetiza a conversa em `.scratch/<slug>/spec.md`; `to-tickets` quebra plano/spec em tickets em `.scratch/<slug>/issues/`.
{{if:review}}
4. `/pre-pr-review --spec docs/intent/<pasta>/spec.md` antes de abrir o PR; `/review-log <PR>` antes do merge.
{{endif}}

## Skills do projeto

| Skill | Quando |
| --- | --- |
| `intent-writer` | Capturar uma ideia/mudança nova como `intent.md` |
| `spec-plan-writer` | Gerar `spec.md` e `plan.md` de um intent aprovado |
| `to-spec` / `to-tickets` | Sintetizar spec da conversa / quebrar em tickets verticais |
| `tdd` | Implementar ou corrigir com red → green |
| `grill-me` / `grilling` | Estressar um plano ou decisão com perguntas |
| `codebase-design` | Vocabulário de módulos, interfaces, seams e profundidade |
| `handoff` | Passar o trabalho para outra sessão |
| `pr-template` | Abrir PR seguindo `.github/pull_request_template.md` |
{{if:review}}
| `pre-pr-review` | Revisão independente (outros agentes/modelos) antes do PR |
| `review-log` | Registrar achados de revisão no ledger antes do merge |
{{endif}}
