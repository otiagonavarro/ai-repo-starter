## GitNexus (grafo de código)

O código é indexado pelo [GitNexus](https://www.npmjs.com/package/gitnexus). Indexe ou reindexe com `npx gitnexus@latest analyze`; o comando escreve o próprio bloco `gitnexus:start/end` neste arquivo e no `CLAUDE.md`, com as regras detalhadas e as skills `gitnexus-*`.

- Antes de editar uma função, classe ou método existente: `impact({target, direction: "upstream"})` e relate chamadores e risco. `risk: UNKNOWN` não é "seguro": confirme com busca textual.
- Antes de commitar: `detect_changes({scope: "all"})` para conferir que o diff tem o alcance esperado.
- Renomeações usam `rename` do GitNexus, não localizar-e-substituir.
- Sem o índice (`.gitnexus/` ausente), siga com busca textual e diga isso.
