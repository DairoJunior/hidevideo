# Grafo do repositório

Última geração: **2026-09-02**. Commit e fingerprint constam abaixo e devem ser confirmados com `stats`, pois o SQLite é local e regenerável.

- Repositório coberto: `hidevideo` (working tree completa).
- Granularidade: componente.
- Commit: `9d0782f402f5d16159cce88dea0eba013793ae95`.
- Fingerprint: `5209fdd62369831fbd41cc09ea191acddf279183fe14fd22181da3cf3ae0e071` (`dirty=true`).
- Pontos cegos: chamadas construídas dinamicamente, reflexão, SQL montado em várias expressões, resolução entre aliases de routers e infraestrutura configurada apenas fora deste checkout. Documentos históricos não são fontes de arestas.

## Mapa reduzido atual

```mermaid
flowchart LR
    Browser[Browser] --> SPA[webapp: SPA Next atual]
    SPA --> CF[Cloudflare Worker]
    CF -->|/api e /ws| Go[Go control plane no Fly.io]
    CF -.->|duas rotas legadas, desativadas| Py[FastAPI legado]
    Go --> PG[(Supabase Postgres)]
    Go --> R2[(Cloudflare R2)]
    Go --> RP[Runpod workers]
    RP --> Engine[engine / pipeline IA]
    RP --> R2
    RP -->|callbacks internos| Go
    Py --> PG
    Legacy[frontend estático legado] --> Py
    Experimental[frontend-next experimental] -.-> Py
```

O fluxo-alvo é SPA → Cloudflare → Go no Fly → Runpod, com estado em Supabase/Postgres e objetos no R2. `webapp/` é o frontend atual. `frontend/` é a interface estática legada; `frontend-next/` é uma etapa experimental anterior; `backend/` é a API FastAPI legada. Endpoints carregam o runtime no nome (`go`, `python`, `next` ou `client`) para impedir a mistura entre superfícies.

## Consultas

```sh
python3 scripts/repo_graph.py stats
python3 scripts/repo_graph.py neighbors component:frontend-current --depth 2 --max-fanout 20
python3 scripts/repo_graph.py subgraph --files 'go/internal/dispatch/*.go' 'engine/runpod_handler.py' --depth 2 --max-fanout 20
python3 scripts/repo_graph.py export --format mermaid --output /tmp/hidevideo-repo-graph.mmd
python3 scripts/repo_graph.py gaps
```

O Mermaid acima é um resumo editorial versionado. Para evidência detalhada e atualizada, consulte o SQLite por meio do script; toda aresta determinística inclui extrator, confiança, commit, fingerprint, `last_seen` e `arquivo:linha`.
