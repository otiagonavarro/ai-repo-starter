# 0001 — Registrar decisões de arquitetura

Status: accepted. Data: (data do primeiro commit).

## Contexto

Agentes de IA e pessoas novas no projeto não sabem por que o código é como é, e propõem de novo alternativas já descartadas.

## Decisão

Registrar cada decisão de arquitetura relevante como um ADR em `docs/adr/`, com contexto, decisão, alternativas e consequências.

## Alternativas consideradas

- Só comentários no código: não explicam alternativas descartadas.
- Wiki externa: fora do alcance dos agentes que leem o repositório.

## Consequências

- Toda mudança que contraria um ADR precisa de um ADR novo que o substitua.
