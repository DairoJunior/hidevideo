# Hubla, Planos, Landing e Execução Híbrida Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar assinatura Hubla segura, quotas mensais transacionais, landing pública com três planos e autorização uniforme para processamento local e cloud.

**Architecture:** A Hubla é a fonte financeira e webhooks assinados alimentam uma projeção autorizativa no PostgreSQL. Um ledger imutável reserva quotas atomicamente; APIs e workers usam um serviço central de entitlements. Landing e clientes exibem somente capacidades públicas, enquanto checkout, IDs externos e regras permanecem no backend.

**Tech Stack:** FastAPI, SQLAlchemy, PostgreSQL/Supabase, Alembic, Hubla Webhooks v2, Jinja/HTML/CSS/JavaScript, pytest.

**Spec:** `docs/superpowers/specs/2026-08-15-hubla-planos-landing-hibrido-design.md`

## Global Constraints

- Essencial: 10 vídeos e 40 imagens por ciclo mensal.
- Profissional: 20 vídeos e 100 imagens por ciclo mensal.
- Escala: sem quota mensal, com limites técnicos e política de uso justo.
- Todos os planos liberam Meta, Google, TikTok, Hide Image 1 e Hide Image 2.
- Retry, multipart e idempotência não consomem nova unidade.
- Remoção de arquivo não devolve unidade.
- Frontend e desktop nunca autorizam operações sozinhos.
- Segredos e payloads pessoais da Hubla não entram em logs ou Git.
- O checkout utiliza URLs/IDs configurados no ambiente, nunca embutidos no frontend.

---

### Task 1: Schema versionado de billing e quotas

**Files:**
- Modify: `backend/persistence/models.py`
- Create: `backend/persistence/migrations/versions/0006_billing_subscriptions_and_usage.py`
- Create: `backend/billing/catalog.py`
- Create: `tests/test_billing_migration_contract.py`
- Create: `tests/test_billing_catalog.py`

**Interfaces:**
- Produces: `PlanDefinition`, tabelas `billing_plans`, `subscriptions`, `billing_events`, `usage_periods`, `usage_ledger`, `billing_overrides`.

- [ ] Escrever teste que exige revisão `0006`, constraints únicas para evento e idempotência, e índices por usuário/status/período.
- [ ] Executar o teste e confirmar falha por ausência da migração.
- [ ] Implementar catálogo imutável com slugs `essential`, `professional`, `scale` e limites exatos.
- [ ] Implementar migração aditiva; nenhuma tabela existente é removida ou renomeada.
- [ ] Executar testes de migração existentes e novos.
- [ ] Commitar com `feat: add versioned billing schema`.

### Task 2: Ledger transacional e autorização central

**Files:**
- Create: `backend/billing/entitlements.py`
- Create: `backend/billing/repository.py`
- Create: `backend/billing/service.py`
- Create: `tests/test_billing_entitlements.py`
- Create: `tests/test_billing_usage.py`

**Interfaces:**
- Produces: `authorize_operation(user_id, media_kind, idempotency_key, now)` e `finalize_usage(...)`.

- [ ] Escrever testes de assinatura ativa, cancelada vigente, incompleta, inativa, expirada, override e plano ilimitado.
- [ ] Escrever teste concorrente no qual dez reservas disputam a última unidade e exatamente uma é aceita.
- [ ] Implementar autorização fail-closed e reserva atômica vinculada à chave idempotente.
- [ ] Implementar virada de ciclo, ledger imutável e reconstrução de contador.
- [ ] Executar testes novos e de upload/worker.
- [ ] Commitar com `feat: enforce subscription entitlements and quotas`.

### Task 3: Webhook Hubla seguro e reconciliação

**Files:**
- Create: `backend/billing/hubla.py`
- Create: `backend/api/routes_billing.py`
- Modify: `backend/main.py`
- Modify: `backend/config.py`
- Create: `tests/test_hubla_webhook.py`
- Create: `tests/test_hubla_reconciliation.py`

**Interfaces:**
- Produces: `POST /api/billing/hubla/webhook`, `GET /api/billing/status` e adapter de reconciliação.

- [ ] Obter da documentação/conta Hubla o algoritmo e headers reais de assinatura; não inventar protocolo.
- [ ] Escrever testes com fixture oficial sanitizada para assinatura válida, adulterada, replay, duplicata e evento fora de ordem.
- [ ] Implementar verificação sobre corpo bruto, limite de payload, idempotência e redação de logs.
- [ ] Mapear eventos de assinatura/fatura para projeção local, incluindo refund e cancelamento até fim do período.
- [ ] Implementar reconciliação segura e alertas de divergência.
- [ ] Executar testes de segurança e billing.
- [ ] Commitar com `feat: integrate signed Hubla billing webhooks`.

### Task 4: Aplicar quotas em upload, jobs e desktop

**Files:**
- Modify: `backend/api/routes_upload.py`
- Modify: `backend/api/routes_multipart_upload.py`
- Modify: `backend/jobs/persistent.py`
- Modify: `backend/workers/runner.py`
- Modify: `backend/api/routes_desktop.py`
- Create: `tests/test_billing_upload_enforcement.py`
- Create: `tests/test_billing_worker_enforcement.py`
- Create: `tests/test_billing_desktop_enforcement.py`

**Interfaces:**
- Consumes: serviço de entitlements da Task 2.
- Produces: autorização uniforme para upload normal, multipart, worker e processamento local pareado.

- [ ] Escrever testes que provem uma única cobrança por upload lógico através de retry, refresh e complete duplicado.
- [ ] Escrever teste em que assinatura bloqueada depois da fila impede o início do worker.
- [ ] Inserir reserva antes da aceitação lógica e propagar a mesma chave idempotente entre fluxos.
- [ ] Expor erro público consistente com estado, consumo, limite e URL de regularização.
- [ ] Executar todos os testes de upload, worker, desktop e billing.
- [ ] Commitar com `feat: enforce billing across processing routes`.

### Task 5: Área de assinatura e landing page pública

**Files:**
- Create: `frontend/landing.html`
- Create: `frontend/static/css/landing.css`
- Create: `frontend/static/js/landing.js`
- Modify: `frontend/index.html`
- Modify: `backend/main.py`
- Create: `tests/test_landing_page.py`
- Create: `tests/test_billing_frontend.js`

**Interfaces:**
- Produces: `/`, `/app`, componentes de plano e CTA gerados a partir do status público/configurado.

- [ ] Escrever testes para três planos, quotas 10/40, 20/100 e ilimitado, CTAs seguros e ausência de nomes internos.
- [ ] Criar landing responsiva, acessível e com identidade própria, usando a estrutura e copy aprovadas na especificação.
- [ ] Criar painel autenticado com plano, uso, renovação, bloqueio e link Hubla.
- [ ] Garantir que nenhuma URL secreta, product ID interno ou regra de decisão seja enviada desnecessariamente.
- [ ] Executar testes Python/JS e auditoria visual desktop/mobile.
- [ ] Commitar com `feat: add subscription landing and account experience`.

### Task 6: Aceitação comercial, segurança e operação

**Files:**
- Create: `docs/operations/hubla-setup.md`
- Create: `docs/operations/billing-incident-response.md`
- Create: `scripts/reconcile_billing.py`
- Create: `tests/test_billing_acceptance.py`
- Modify: `.env.example`

**Interfaces:**
- Produces: runbook de configuração, reconciliação e resposta a incidentes.

- [ ] Testar ciclo completo: checkout de teste, pagamento, quota, renovação, cancelamento, inadimplência e refund.
- [ ] Testar 30 usuários disputando quotas e criando jobs local/cloud.
- [ ] Executar secret scan e garantir que fixtures não contenham dados reais.
- [ ] Validar alertas, override administrativo com expiração e reconstrução do ledger.
- [ ] Documentar criação dos três produtos Hubla e configuração de webhook sem registrar segredo.
- [ ] Executar suíte completa e gerar relatório de aceitação ignorado pelo Git.
- [ ] Commitar com `test: validate billing and hybrid commercial flow`.
