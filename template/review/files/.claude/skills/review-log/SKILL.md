---
name: review-log
description: Registra e classifica os achados de revisão de código de um PR no ledger de docs/code-reviews/ (reviews.jsonl, findings.jsonl, escapes.jsonl, rules.jsonl). Use com "/review-log <PR>", "registra a revisão do PR", "classifica os achados", antes do merge de todo PR, depois de um /code-review ou /pre-pr-review local, ou com "/review-log escape <incidente>" para registrar um defeito que chegou à produção.
---

<!-- markdownlint-disable -->
# Registrar revisão de código

O formato e a taxonomia estão em `docs/code-reviews/README.md`; a calibração de severidade, em `REVIEW.md`. Leia os dois antes de classificar. `tools/code_review_report.py` é a referência dos campos: se ele rejeitar uma linha, corrija a linha, não o script.

## Modo PR: `/review-log <número>`

1. **Coletar as conversas de revisão.**

   ```bash
   repo=$(gh repo view --json owner,name -q '.owner.login + " " + .name')
   set -- $repo
   gh api graphql -F owner="$1" -F name="$2" -F n=<número> -f query='query($owner:String!,$name:String!,$n:Int!){repository(owner:$owner,name:$name){pullRequest(number:$n){
     headRefOid baseRefName commits(last:50){nodes{commit{oid abbreviatedOid committedDate messageHeadline}}}
     reviews(first:50){nodes{author{login} submittedAt state body commit{abbreviatedOid}}}
     reviewThreads(first:100){nodes{isResolved path line originalLine comments(first:20){nodes{author{login} body createdAt url}}}}
   }}}'
   ```

   Comentários no corpo do PR que apontam defeitos também contam: `gh pr view <número> --comments`.

2. **Montar as rodadas** (`reviews.jsonl`). Cada combinação de fonte e commit revisado é uma rodada, numerada a partir de `1` na ordem em que aconteceram. A rodada `0` é a revisão local antes do PR (`/code-review`, `/pre-pr-review`). Registre também rodadas sem achados (`"findings": 0`).

3. **Mapear a fonte pelo autor.** `sourcery-ai[bot]` → `sourcery`. `claude[bot]` → `claude-code-review`. Outros bots → `other-bot`. Pessoas → `human`. Revisão local do Claude Code → `claude-local` (ou `claude-security-review`). **Nunca grave nome ou login de pessoa.**

4. **Classificar cada achado.**
   - `severity`: pela definição do `REVIEW.md`, não pelo rótulo do bot. Defeito anterior ao PR → `pre-existing`.
   - `category`: uma das categorias do README.
   - `theme`: identificador curto em kebab-case do tipo de defeito (ex.: `retry-cap-bypass`). Antes de criar um tema, procure em `findings.jsonl` e `escapes.jsonl` um equivalente e reuse-o.
   - `outcome` pela evidência: `fixed` (commit posterior corrige; `fix_commit` com SHA curto), `wrong`, `intentional`, `not-worth-it` ou `deferred` (exige `followup` com link).
   - `file`, `line` (pode ser `null`), `url` (`null` na rodada 0) e `summary`: uma frase dizendo o defeito, não a correção.

5. **Confirmar com a pessoa.** Tabela com rodada, fonte, severidade, categoria, tema, desfecho e resumo. Destaque desfechos inferidos sem evidência clara. Só grave depois da confirmação.

6. **Gravar e validar.** Acrescente as linhas no fim dos `.jsonl` (uma linha JSON por registro, UTF-8, sem reescrever linhas existentes) e rode `python3 tools/code_review_report.py`. Se o relatório listar tema repetido sem regra, proponha a regra (`REVIEW.md` em *Sempre verificar*, lint ou teste) e, aceita, registre-a em `rules.jsonl`.

7. **Incluir no PR.** Commit no branch do PR (`chore(code-review): registra revisão do PR #<número>`) e push. Se o PR já foi mergeado, abra um PR só com o registro e o rótulo `skip-review-log`.

## Modo escape: `/review-log escape <descrição ou link>`

Para defeito que chegou à produção: descubra o PR de origem (`git log -S`, `git blame`), a camada que deveria ter pegado (`should_have_caught`: `review`, `test`, `lint`, `monitoring` ou `design`) e a ação para pegar essa classe de defeito da próxima vez (`action`). Sem ação ainda, grave `null` e proponha uma. Acrescente a linha em `escapes.jsonl` e valide.
