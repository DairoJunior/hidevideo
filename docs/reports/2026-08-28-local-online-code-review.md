# HideVideo — revisão local e online (2026-08-28)

## Resultado executivo

O frontend operacional voltou a ser exclusivamente o frontend estático servido pelo FastAPI. O workspace, overlay de Compose, contêiner e imagem Docker do Next.js foram removidos depois de backup verificável. O Hide Video 6 permanece no frontend legado e no backend.

## Evidências verificadas

- Backup SHA-256: `.backups/frontend-restoration-2026-08-28/` (não versionado e sem segredos).
- Local: login `200`, raiz autenticada `200`, assets HV6/upload/CSS `200`.
- Navegador: título `Hide Video & Image`, frontend legado autenticado e card/configuração HV6 presentes no DOM.
- Testes focados HV6/roteamento: 27 aprovados em Python 3.12.
- Suíte completa: 385 testes e 75 subtestes aprovados em Python 3.12, com uploads/jobs/modelos isolados em `/tmp`.
- JavaScript: todos os testes legados e todas as verificações de sintaxe aprovados.
- Backend: `compileall` Python 3.12 aprovado.
- Dependências: `pip-audit` não encontrou vulnerabilidades conhecidas nas dependências diretas.
- Produção antes da publicação: `https://hidevideo.pro/health/ready` retornou `200` e `ready=true`, revisão de banco `0009`.

## Achados e tratamento

### Alta — dois frontends operacionais divergentes

**Causa:** `frontend-next/` e `compose.next-local.yml` criavam uma segunda aplicação na porta 3000, enquanto local/produção também mantinham o frontend legado na porta 8000.

**Impacto:** fluxos, nomes, autenticação e upload divergentes; mudanças pareciam não chegar ao site servido pelo FastAPI.

**Tratamento:** corrigido. Next.js, overlay, runbook, testes exclusivos, contêiner e imagem foram removidos. O histórico Git e o backup permitem recuperação.

### Alta — CI chamava pytest sem instalá-lo

**Causa:** `.github/workflows/ci.yml` instalava apenas `requirements.txt`, que deliberadamente não contém dependências de teste.

**Impacto:** o gate oficial podia falhar antes de executar qualquer teste.

**Tratamento:** corrigido com `requirements-dev.txt`, `pytest==9.1.1` e teste de contrato do CI.

### Média — retenção local remove resultados antigos ao iniciar

**Evidência:** ao iniciar o runtime local, o janitor registrou a limpeza de 213 jobs antigos. O padrão local atual é uma hora (`ADVERSARIAL_VIDEO_JOB_RETENTION_SEC=3600`).

**Impacto:** resultados antigos podem desaparecer quando o backend volta a subir.

**Tratamento:** não alterado nesta restauração porque envolve política de retenção e capacidade de armazenamento, não o frontend. Deve ser decidido separadamente antes de novos lotes longos.

### Baixa — suíte depende de ambiente explícito

**Evidência:** o `venv` local usa Python 3.9, enquanto o projeto e a imagem usam Python 3.12. Testes de modelos também herdam `MODEL_OFFLINE_REQUIRED` quando executados dentro da imagem.

**Tratamento:** validação oficial executada em Python 3.12 com diretórios temporários e flags isoladas. O CI já fixa Python 3.12.

## Limites da revisão

- Nenhuma mídia real foi enviada durante a restauração para evitar consumo prolongado e criação de jobs desnecessários.
- A publicação online depende do fluxo existente de Git/servidor; saúde e conteúdo serão revalidados após o push.
- A ausência de vulnerabilidades conhecidas no `pip-audit` não equivale a uma auditoria ofensiva completa.
