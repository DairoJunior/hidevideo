# Instruções do repositório HideVideo

## Grafo do repositório

O índice local de arquitetura é um cache SQLite regenerável. Crie ou atualize-o na raiz:

```sh
python3 scripts/repo_graph.py scan --fresh --granularity component
python3 scripts/repo_graph.py scan --granularity component
python3 scripts/repo_graph.py stats
```

Antes de usar o grafo, confira em `stats` a data do último scan, o commit, o `fingerprint` e `dirty`. Compare também com `git rev-parse HEAD` e `git status --short`. Se qualquer estado divergir, execute `scan` novamente. O índice representa a working tree, inclusive arquivos ainda não commitados.

Para revisão de PR ou análise de impacto, comece pelos arquivos alterados:

```sh
python3 scripts/repo_graph.py subgraph --files 'go/internal/httpapi/*.go' 'webapp/src/lib/api.ts' --depth 2 --max-fanout 20
python3 scripts/repo_graph.py neighbors component:go-control-plane --depth 2 --max-fanout 20
python3 scripts/repo_graph.py gaps
```

Cada aresta com `source=deterministic` é um fato extraído e deve possuir evidência `arquivo:linha`. Saídas de `gaps`, nomes dinâmicos e qualquer interpretação sem evidência são hipóteses: confirme no código antes de afirmar. Esta primeira versão não usa LLM para enriquecer relações.

`docs/architecture/architecture-of-record.md`, código e configurações de implantação atuais são fontes atuais. `docs/superpowers/`, `docs/handoff/` e `docs/reports/` são históricos e não geram arestas executáveis. O frontend atual é `webapp/`; `frontend/`, `frontend-next/` e `backend/` são superfícies legadas ou de transição, não devem ser misturadas com o controle Go.

Não altere `main`. Neste estado do projeto, `master` e o PR #15 são a linha de implantação; preserve as mudanças locais da migração Runpod. Toda resposta baseada no grafo deve ser em português do Brasil e declarar data do scan, repositórios cobertos e pontos cegos.
