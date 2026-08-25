# Aceite local — frontend Next.js fase 1

Data: 2026-08-23

## Resultado

O novo workspace Next.js está implementado, compilado e disponível localmente em `http://127.0.0.1:3000`. O frontend legado permanece disponível em `http://127.0.0.1:8000` e o backup externo verificado não foi alterado.

O fluxo entregue organiza o trabalho em cinco etapas: mídia, força, ajustes, destino e processamento. A interface é responsiva, restaura jobs persistidos, mantém progresso monotônico, tenta WebSocket antes do polling limitado e oferece downloads individuais para resultados concluídos. Usuários comuns veem apenas vocabulário genérico de proteção; administradores preservam os diagnósticos técnicos.

## Evidências

- React/Vitest: 10 arquivos e 16 testes aprovados.
- Contratos Python do frontend, backup, presets, isolamento local e Compose: 8 testes aprovados.
- TypeScript: `tsc --noEmit` aprovado.
- Next.js 16.3.2: build de produção aprovado.
- Auditoria de dependências de produção: 0 vulnerabilidades conhecidas no registro npm na data do aceite.
- HTTP local do novo frontend: 200.
- Backend local: `health/live` 200 e `health/ready` 200 na revisão `0009`.
- Proxy autenticado do Next.js: login 200 e upload de vídeo sintético com áudio 200; mídia de teste removida após a validação.
- Inspeção visual anterior em desktop e viewport 390x844: sem overflow horizontal e com navegação dinâmica funcional.
- Backend preservado durante o processamento; três amostras posteriores ficaram abaixo de 0,4% de CPU antes da ativação exclusiva do frontend.

## Integração local concluída

O backend foi recriado de forma controlada após autorização explícita. A política local agora permite apenas os aliases internos esperados (`local-web` e `hidevideo-hv5-local`), sem aceitar curingas nem hosts públicos. O serviço usa o código versionado atual em mounts somente leitura, enquanto banco, objetos, uploads, jobs, resultados, modelos e caches continuam em volumes persistentes separados.

A imagem reaproveitada não continha a migração `0009`, embora o banco já estivesse nessa revisão. O mount versionado eliminou a divergência sem reinstalar dependências ou alterar dados. Após a recriação, a prontidão confirmou `ready=true`, revisão `0009`, e o upload autenticado atravessou o proxy Next.js com sucesso. Nenhum processamento adversarial foi iniciado durante o aceite.

## Gate público

A publicação pública continua bloqueada até a correção crítica de segurança do Next.js anunciada para 2026-08-26, seguida de atualização do lockfile e repetição de build, testes, auditoria e aceite autenticado de upload, WebSocket, restauração e download.

## Observação sobre a suíte histórica

A tentativa de executar toda a suíte histórica pelo `venv` local encontrou limitações do ambiente: o executável aponta para Python 3.9 enquanto partes do projeto exigem Python 3.12, `pytest` não está instalado nesse ambiente e dois testes de loopback são bloqueados pela sandbox. Os gates focados no frontend passaram integralmente; os erros históricos não foram classificados como regressões deste trabalho.
