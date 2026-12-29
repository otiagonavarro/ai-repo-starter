---
name: pr-template
description: Use whenever asked to commit + push + open a PR ("abre o PR", "faça a pull request", "create the PR"). Makes the PR body follow the repository template in .github/pull_request_template.md instead of a free-form summary.
---

<!-- markdownlint-disable -->
# PR com o template do repositório

O corpo do PR (`gh pr create --body`) DEVE seguir `.github/pull_request_template.md`, não um `## Summary` / `## Test plan` genérico.

## Passos

1. Leia `.github/pull_request_template.md` antes de montar o corpo (o template muda).
2. Preencha cada seção com conteúdo real, mantendo os cabeçalhos exatos. Seção sem conteúdo leva `N/A` com o motivo; nunca deixe placeholder (`TICKET-XXX`, comentário HTML do template).
3. Se a mudança tem pasta em `docs/intent/`, cite `intent.md`/`spec.md`/`plan.md` e diga como o `Proof` do plano foi cumprido.
4. Passe o corpo com `--body "$(cat <<'EOF' ... EOF)"`.
5. A mensagem de commit segue Conventional Commits; o template rege só o corpo do PR.

## Quando NÃO usar

Se a pessoa pedir explicitamente outro formato, siga o pedido.
