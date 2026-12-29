## Revisão de código

- Revisões (humanas, `/code-review`, bots) seguem `REVIEW.md`: severidades 🔴/🟡/🟣, evidência `arquivo:linha` + cenário, no máximo cinco nits.
- Antes de abrir PR: `python3 tools/pre_pr_review.py --spec <spec.md>` (skill `pre-pr-review`) — revisores de outros modelos, em sessão nova e só leitura.
- Antes do merge: registre os achados em `docs/code-reviews/` (skill `review-log`; formato em `docs/code-reviews/README.md`). Nunca grave nome ou login de pessoa.
