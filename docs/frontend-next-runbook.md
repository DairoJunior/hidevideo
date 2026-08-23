# Frontend Next.js — execução local reversível

O frontend novo roda em `http://127.0.0.1:3000` e o legado continua disponível em `http://127.0.0.1:8000`. Ambos usam o mesmo FastAPI local; fechar qualquer aba não interrompe os jobs persistidos no servidor.

## Iniciar

```bash
docker compose -f compose.local.yml -f compose.next-local.yml up -d --build
curl -fsS http://127.0.0.1:3000/
curl -fsS http://127.0.0.1:8000/api/health
```

Consulte estado e logs sem imprimir o ambiente do contêiner:

```bash
docker compose -f compose.local.yml -f compose.next-local.yml ps
docker compose -f compose.local.yml -f compose.next-local.yml logs --tail=100 next-frontend
```

## Voltar imediatamente ao legado

```bash
docker compose -f compose.local.yml -f compose.next-local.yml stop next-frontend
open http://127.0.0.1:8000
```

O overlay não redefine banco, objetos, uploads, jobs ou modelos. Por isso, parar o Next.js não remove resultados nem altera o processamento.

## Verificar o backup

O backup externo fica em `/Users/dairojunior/Projetos Dev Dairo/adversarial-video-tool-front-legacy-2026-08-23`. Recalcule os SHA-256 dos arquivos e compare com `BACKUP-MANIFEST.txt` antes de uma restauração.

## Gate público

Esta fase é apenas local. A ativação pública permanece bloqueada até a publicação da correção crítica do Next.js anunciada para 26 de agosto de 2026, atualização do lockfile e repetição integral dos testes, auditoria e aceite no navegador.
