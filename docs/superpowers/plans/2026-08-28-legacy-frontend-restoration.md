# Legacy Frontend Restoration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restaurar o frontend legado com HV6 local e online, remover o frontend Next.js e revisar o fluxo completo.

**Architecture:** O FastAPI volta a ser o único servidor de frontend, entregando os arquivos estáticos de `frontend/`. O HV6 permanece como módulo de vídeo completo, e artefatos exclusivamente Next são removidos depois de um backup verificável e de testes locais.

**Tech Stack:** FastAPI, JavaScript/CSS/HTML estáticos, Python 3.12, Docker Compose, PostgreSQL, MinIO, pytest e Node test runner.

**Spec:** `docs/superpowers/specs/2026-08-28-legacy-frontend-restoration-design.md`

## Global Constraints

- Não perder alterações existentes nem credenciais.
- Não interromper jobs de processamento ativos.
- Validar local antes de publicar online.
- Preservar HV6, estimativa, upload, autenticação, progresso e download.
- Não afirmar sucesso sem evidência de testes e verificações HTTP.

---

### Task 1: Preserve and inventory both frontends

**Files:**
- Use: `scripts/backup_legacy_frontend.py`
- Create: `.backups/frontend-restoration-2026-08-28/`
- Inspect: `frontend/`, `frontend-next/`, `compose.local.yml`, `compose.next-local.yml`

**Interfaces:**
- Consumes: current dirty worktree and Git HEAD.
- Produces: SHA-256 manifests and an exact removal inventory.

- [ ] Run the backup helper independently for `frontend/` and `frontend-next/`.
- [ ] Verify both manifests and ensure excluded files are absent.
- [ ] Record active containers/jobs without changing runtime state.

### Task 2: Establish legacy + HV6 acceptance tests

**Files:**
- Modify: `tests/test_hv6_frontend.py`
- Modify: `tests/test_hv6_request.py`
- Test: `tests/test_upload_validation_frontend.js`
- Test: `tests/test_admin_modules_frontend.js`

**Interfaces:**
- Consumes: legacy DOM IDs, `HV6.buildHV6Config`, and `/api/process` request schema.
- Produces: regression gates for HV6 visibility, configuration, estimate and submission.

- [ ] Run existing focused tests and capture every failure.
- [ ] Add only missing assertions that prove the legacy frontend is the shipped interface.
- [ ] Re-run each new assertion and confirm it fails for the intended missing contract before implementation.

### Task 3: Restore the legacy operational path

**Files:**
- Modify: `frontend/index.html`
- Modify: `frontend/js/app.js`
- Modify: `frontend/js/hv6.js`
- Modify: `frontend/js/upload.js`
- Modify: `frontend/service-worker.js`
- Modify: `Dockerfile`

**Interfaces:**
- Consumes: FastAPI auth/upload/process/job APIs.
- Produces: one browser application with HV1–HV6, upload, estimate, progress and result download.

- [ ] Trace the legacy upload-to-job data flow and identify contract mismatches.
- [ ] Apply the smallest fixes required by failing tests.
- [ ] Run legacy frontend, HV6, API routing and pipeline tests.

### Task 4: Remove the Next.js operational frontend

**Files:**
- Delete: `frontend-next/`
- Delete: `compose.next-local.yml`
- Delete: `docs/frontend-next-runbook.md`
- Delete: `tests/test_next_local_compose.py`
- Delete: `tests/test_next_frontend_security.py`
- Delete: `tests/test_next_preset_contract.py`
- Modify: `.gitignore` and docs only if they contain active Next runtime instructions.

**Interfaces:**
- Consumes: verified backup and passing legacy tests.
- Produces: a repository with a single frontend runtime.

- [ ] Search for every operational Next.js reference and classify documentation/history versus runtime.
- [ ] Delete only Next-specific runtime, tests and runbook files.
- [ ] Run repository tests that cover static serving and container configuration.

### Task 5: Validate the local stack

**Files:**
- Use: `compose.local.yml`
- Use: `.env.local`

**Interfaces:**
- Consumes: local PostgreSQL, object storage and FastAPI container.
- Produces: healthy `http://127.0.0.1:8000` legacy application.

- [ ] Check for active jobs before recreating any service.
- [ ] Build and start only the normal local stack.
- [ ] Verify health, login page, authenticated root, static assets and HV6 assets.
- [ ] Submit a safe fixture through the API/UI contract and verify persisted job lifecycle when resources permit.

### Task 6: Review the shared code and environment boundaries

**Files:**
- Inspect: `backend/`, `frontend/`, `tests/`, `Dockerfile`, `compose*.yml`, deployment scripts and migrations.
- Create: `docs/reports/2026-08-28-local-online-code-review.md`

**Interfaces:**
- Consumes: test results, diffs and runtime evidence.
- Produces: findings with severity, evidence, affected environment and remediation status.

- [ ] Run syntax, unit, integration and container contract checks available in the repository.
- [ ] Review auth, upload, process routing, HV6 fallbacks, storage, job persistence and deployment boundaries.
- [ ] Fix only validated release-blocking regressions with failing tests first.
- [ ] Record remaining non-blocking findings in the report.

### Task 7: Publish and verify online

**Files:**
- Use: production deployment configuration discovered in the repository/server workflow.

**Interfaces:**
- Consumes: passing local release candidate and a recoverable Git revision.
- Produces: `https://hidevideo.pro/` serving the same legacy frontend with HV6.

- [ ] Verify current online version and health read-only.
- [ ] Create a focused commit containing the restoration and required HV6 fixes.
- [ ] Push/deploy using the repository's established production workflow.
- [ ] Verify TLS, login, static asset versions, HV6 visibility and API health online.
- [ ] Roll back immediately if any release gate fails.
