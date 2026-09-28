# Restauração do Front Legado com HV6 — Design

## Objetivo

Restaurar o frontend estático servido pelo FastAPI como a única interface operacional do HideVideo nos ambientes local e online, preservar o Hide Video 6 e remover o frontend Next.js depois de validar a reversão.

## Estado observado

- `frontend/` é a interface estática servida pelo FastAPI e copiada pela imagem de produção.
- `frontend-next/` é uma aplicação paralela, ativada localmente por `compose.next-local.yml` na porta 3000.
- O HV6 já possui interface no legado (`frontend/index.html`, `frontend/js/hv6.js`, `frontend/js/app.js`) e implementação no backend.
- A árvore de trabalho contém alterações não commitadas em ambos os frontends e no backend; nenhuma delas pode ser perdida silenciosamente.

## Arquitetura final

1. FastAPI continua servindo `frontend/` na raiz da aplicação.
2. O frontend legado oferece HV1–HV6 e Hide Image, com os controles e estimativa do HV6.
3. `frontend-next/`, `compose.next-local.yml`, testes e documentação exclusivamente Next deixam de fazer parte da árvore ativa.
4. Local usa `compose.local.yml` e `http://127.0.0.1:8000`.
5. Online usa a mesma imagem Docker, com o mesmo frontend estático e as configurações próprias de produção.

## Segurança e reversibilidade

- Criar backups verificáveis dos diretórios `frontend/` e `frontend-next/` antes da remoção.
- Não copiar `.env`, credenciais, mídia, bancos, caches, pesos ou dependências.
- Não interromper jobs ativos; confirmar estado do runtime antes de recriar contêineres.
- Validar local antes de qualquer push ou implantação online.
- Manter rollback pelo histórico Git e pelos manifestos SHA-256 dos backups.

## Critérios de aceite

- O frontend legado abre e autentica localmente.
- O catálogo exibe HV6 e seus três modos explicados.
- Upload, validação, estimativa, criação do job, progresso e resultado permanecem conectados ao backend.
- Os testes do frontend legado e do HV6 passam.
- Não existem referências operacionais ao Next.js.
- A imagem de produção contém o frontend legado e o HV6.
- `hidevideo.pro` responde com a versão validada após implantação.
- A auditoria registra achados por gravidade sem esconder falhas.
