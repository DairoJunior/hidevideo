# Frontend Laboratory Style and Release Guardrails Implementation Plan

> **Execution:** implementar nesta sessão com TDD, preservando a árvore de trabalho existente e sem delegação.

**Goal:** Reestilizar o frontend legado sem alterar conteúdo ou organização e adicionar gates automatizados contra regressões recorrentes de frontend.

**Architecture:** O FastAPI continua servindo `frontend/`. JavaScript permanece modular por família de modo. Uma matriz executável atravessa a fronteira JavaScript/Pydantic e o CI passa a executar as duas suítes. O visual é uma camada CSS sobre o DOM atual.

**Tech Stack:** HTML/CSS/JavaScript estático, Node test runner, FastAPI/Pydantic, pytest, GitHub Actions e service worker.

**Spec:** `docs/superpowers/specs/2026-09-03-frontend-laboratory-style-and-release-guardrails-design.md`

## Restrições globais

- Não alterar textos nem reordenar elementos.
- Não modificar algoritmos de processamento de mídia.
- Não sobrescrever mudanças não relacionadas já presentes.
- Não criar dependência npm apenas para os testes.
- Não fazer commit ou push.

### Task 1: Baseline e testes de guardrail

**Files:**
- Create: `scripts/frontend_contract_matrix.js`
- Create: `tests/test_frontend_backend_contract.py`
- Create: `scripts/verify_frontend_release.py`
- Create: `tests/test_frontend_release_verifier.py`
- Create: `tests/test_frontend_ci.py`
- Modify: `.github/workflows/ci.yml`

- [x] Registrar a suíte atual de JavaScript e Python.
- [x] Escrever testes para o contrato cruzado, wiring e integridade de assets.
- [x] Confirmar que cada novo teste falha pelo motivo esperado.
- [x] Implementar a matriz e o mínimo necessário para tornar os testes verdes.
- [x] Adicionar a suíte JavaScript ao job de CI.

### Task 2: Isolamento dos contratos de processamento

**Files:**
- Modify: `frontend/js/process-request.js`
- Modify only if required by tests: `frontend/js/hv4.js`, `frontend/js/hv5.js`, `frontend/js/hv6.js`, `frontend/js/hv7.js`, `frontend/js/media-tools.js`, `frontend/js/app.js`
- Test: `tests/test_process_request_frontend.js`
- Test: contract and module wiring tests from Task 1

- [x] Criar casos de contaminação com campos de envelope conflitantes.
- [x] Confirmar que os builders existentes isolam o envelope sem correção adicional.
- [x] Garantir que cada builder devolva o modo e a rota autoritativos.
- [x] Validar todos os payloads com o schema real do backend.

### Task 3: Tema visual de laboratório editorial

**Files:**
- Modify: `frontend/css/styles.css`
- Create: `tests/test_frontend_theme.py`
- Modify: `frontend/index.html` somente para a versão do CSS

- [x] Escrever teste de comportamento visual verificando tokens, foco, responsividade e movimento reduzido.
- [x] Confirmar que o tema atual falha o novo contrato visual.
- [x] Aplicar a camada clara quadriculada preservando DOM e conteúdo.
- [x] Atualizar o hash do CSS sem alterar textos.
- [x] Validar contraste, foco, hover e viewport estreito.

### Task 4: Cache e entrega consistente

**Files:**
- Modify: `frontend/index.html`
- Modify: `frontend/service-worker.js`
- Test: `tests/test_service_worker_cache.js`
- Test: `tests/test_frontend_asset_integrity.py`

- [x] Recalcular hashes dos assets alterados.
- [x] Atualizar a versão do cache e sua lista de assets.
- [x] Confirmar que HTML, disco e service worker concordam.

### Task 5: Verificação completa local

**Files:**
- Test: all `tests/*.js`
- Test: focused Python frontend/contract tests
- Inspect: working tree diff

- [x] Executar todos os testes JavaScript.
- [x] Executar os testes Python focados e depois a suíte cabível.
- [x] Executar validação sintática dos JavaScript alterados.
- [x] Executar `git diff --check`.
- [x] Abrir o frontend local, atualizar sem cache e validar renderização, módulos e controles.
- [x] Fazer inspeção visual em desktop e viewport estreito.
- [x] Relatar resultados e arquivos alterados sem commit/push.
