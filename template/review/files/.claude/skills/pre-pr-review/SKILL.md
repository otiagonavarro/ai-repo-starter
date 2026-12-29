---
name: pre-pr-review
description: Revisão das mudanças locais antes de abrir o PR, feita por agentes que não escreveram o código. Roda tools/pre_pr_review.py (pre-commit, GitNexus quando houver, e revisores Claude, Cursor e Codex em sessões novas e só de leitura) e consolida os achados para a pessoa decidir. Use com "/pre-pr-review", "revisa antes do PR", "review independente", "segunda opinião antes de abrir o PR".
---

<!-- markdownlint-disable -->
# Revisão pré-PR por agentes independentes

O motor é `tools/pre_pr_review.py`. Ele roda as checagens automáticas e chama os revisores em processos novos (`claude -p` em modo plano, `agent -p --plan` do Cursor, `codex exec --sandbox read-only`), que recebem só o diff, o `REVIEW.md` e, se houver, a especificação. Esta skill roda o script e apresenta os achados. Ela **não** revisa o código por conta própria: a independência vem dos processos do script.

## Passos

1. **Avisar se esta sessão escreveu o código.** Se nesta conversa você editou os arquivos revisados, diga isso numa frase: os revisores continuam independentes, mas a triagem feita aqui não. Recomende uma sessão nova e só continue se a pessoa quiser.

2. **Montar os argumentos.** Repasse os argumentos recebidos (`$ARGUMENTS`). Opções: `--base`, `--spec`, `--reviewers auto|claude,cursor,codex`, `--claude-model`, `--cursor-model`, `--codex-model`, `--skip-gates`, `--timeout` (veja `python3 tools/pre_pr_review.py --help`). Se a mudança tem `spec.md` em `docs/intent/<key>-<slug>/` e `--spec` não foi passado, sugira passá-lo: o revisor julga melhor contra requisitos do que contra o diff sozinho.

3. **Rodar em segundo plano.** Os revisores podem levar até `--timeout` segundos (900 por padrão). Rode `python3 tools/pre_pr_review.py <argumentos>` em background e espere o término, sem ficar consultando a saída.

4. **Tratar o resultado.** O script imprime a pasta `.pre-pr-review/<timestamp>/`.
   - `Gates failed`: mostre o trecho relevante de `gates.txt` e pare.
   - Revisor com `[FAIL]`, `SKIPPED` ou `FAILED`: diga qual e por quê e siga com os outros.
   - Sem mudanças em relação à base: diga isso e pare.

5. **Consolidar.** Leia o `.md` de cada revisor e monte uma única tabela: número, severidade (🔴/🟡/🟣 como o revisor disse), `arquivo:linha`, resumo em uma frase e fonte (`claude`, `cursor`, `codex` ou vários). Regras:
   - Mostre **todos** os achados; não descarte nem rebaixe nenhum.
   - Você pode abrir o `arquivo:linha` citado e anotar só fatos verificáveis ("a linha citada não existe"). Não julgue se o achado procede.
   - Achados apontados por mais de um revisor vêm primeiro: concordância entre modelos diferentes é sinal forte.
   - Revisor que não achou nada também aparece na tabela.

6. **O que fica com a pessoa:** decidir, achado por achado, entre corrigir, discordar (`wrong`), manter (`intentional`) ou adiar; e desfazer só a mudança de produção para ver os testes novos falharem.

7. **Registro.** Depois de aberto o PR, os achados entram como rodada `0` com `/review-log <PR>`: os do Claude com fonte `claude-local`, os outros com `other-bot`.

A pasta `.pre-pr-review/` é ignorada pelo git.
