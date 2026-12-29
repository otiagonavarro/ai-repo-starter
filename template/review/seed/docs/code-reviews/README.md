# Registro de revisões de código

Todo achado de revisão deste repositório é registrado com severidade, categoria e desfecho, em arquivos JSON Lines versionados nesta pasta. Com o registro dá para medir se as revisões (humanas, bots e agentes locais) encontram defeitos reais ou só geram ruído, quantas rodadas um PR leva e quais defeitos se repetem. Defeito que se repete vira regra no `REVIEW.md`, regra de lint ou teste.

## Arquivos

| Arquivo | Uma linha por | Para quê |
| --- | --- | --- |
| `reviews.jsonl` | Rodada de revisão de um PR por uma fonte, mesmo sem achados | PRs revisados e rodadas até a aprovação |
| `findings.jsonl` | Achado de uma rodada | Acerto, ruído e temas repetidos |
| `escapes.jsonl` | Defeito que chegou à produção | Camada que deveria ter pegado e regra criada |
| `rules.jsonl` | Regra criada para um tema repetido | Tirar o tema da lista de pendências |

Rodada `0` = revisão local antes do PR; `1` = primeira revisão depois de aberto, e assim por diante.

### Campos

`reviews.jsonl`: `{"pr": 12, "round": 1, "source": "human", "reviewed_at": "YYYY-MM-DD", "commit": "abc1234", "findings": 2}`

`findings.jsonl`: `{"pr": 12, "round": 1, "source": "human", "severity": "important", "category": "reliability", "theme": "retry-cap-bypass", "file": "src/x.py", "line": 42, "summary": "...", "outcome": "fixed", "fix_commit": "def5678", "followup": null, "url": "https://..."}`

`escapes.jsonl`: `{"recorded_at": "YYYY-MM-DD", "origin_pr": 12, "detected_by": "incident", "severity": "important", "category": "data-integrity", "theme": "...", "file": null, "summary": "...", "should_have_caught": "test", "action": "REVIEW.md: ...", "reference": null}`

`rules.jsonl`: `{"recorded_at": "YYYY-MM-DD", "theme": "...", "action": "REVIEW.md: Sempre verificar > ...", "reference": null}`

### Vocabulário

- **source**: `human`, `claude-local`, `claude-security-review`, `claude-code-review`, `sourcery`, `other-bot`.
- **severity**: `important` (🔴), `nit` (🟡), `pre-existing` (🟣) — definidas no `REVIEW.md`.
- **category**: `correctness`, `data-integrity`, `reliability`, `cost`, `security`, `observability`, `performance`, `maintainability`, `test-coverage`.
- **outcome**: `fixed` (exige `fix_commit`) e `deferred` (exige `followup`) contam como aproveitados; `wrong` (falso positivo), `intentional` e `not-worth-it` contam como ruído.
- **theme**: kebab-case curto que agrupa o mesmo defeito em PRs diferentes.

## Como registrar

Com o Claude Code: `/review-log <PR>` antes do merge (e `/review-log escape <incidente>` para escapes). Sem ele: acrescente as linhas à mão e rode `python3 tools/code_review_report.py --check`. Nunca grave nome ou login de pessoa.

O workflow `Review Ledger` valida o formato em todo PR. Com a variável de repositório `REQUIRE_REVIEW_LOG=true`, ele também exige uma linha do PR em `reviews.jsonl` (o rótulo `skip-review-log` dispensa).

## Métricas e ciclo de melhoria

`python3 tools/code_review_report.py` mostra: PRs com achado aproveitado, rodadas por PR, acerto e falso positivo por fonte, severidade × desfecho, temas repetidos sem regra e escapes sem ação.

1. **Tema repetido vira regra** (`REVIEW.md`, lint ou teste) e entra em `rules.jsonl`.
2. **Incidente vira escape** com a camada que deveria ter pegado e a ação tomada.
3. **Fonte ruidosa** (mais de 30% de falso positivo) é recalibrada no `REVIEW.md` ou desligada.
4. **Revisão mensal** do relatório.
