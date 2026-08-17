# Modelos R2 e Painel Administrativo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Disponibilizar os seis módulos no painel administrativo e tornar os workers web independentes de downloads públicos durante o processamento, com modelos privados no R2, prontidão, atualização manual e rollback.

**Architecture:** Um manifesto Git define os artefatos; o PostgreSQL registra releases e inventário; o R2 privado armazena os pesos; cada worker sincroniza, verifica e aquece sua release antes de reivindicar jobs. APIs e UI administrativas apresentam saúde e operações sem expor segredos.

**Tech Stack:** FastAPI, SQLAlchemy/PostgreSQL/Supabase, Alembic, boto3/Cloudflare R2, JavaScript sem framework, pytest/unittest, Docker/systemd.

**Spec:** `docs/superpowers/specs/2026-08-17-modelos-r2-painel-admin-design.md`

## Global Constraints

- Pesos permanecem no R2 privado e nunca em colunas PostgreSQL.
- Pacotes permanecem na imagem Docker imutável.
- Nenhum carregador pode baixar da internet durante o processamento web.
- Apenas workers `ready` podem reivindicar jobs.
- Atualização é manual, administrativa, auditada e reversível.
- Usuários comuns não recebem nomes, versões ou avisos técnicos dos modelos.
- Toda mudança funcional segue TDD e preserva permissões existentes.

---

### Task 1: Permissões Hide Image no painel

**Files:**
- Modify: `frontend/admin.html`
- Test: `tests/test_admin_module_controls.py`

**Interfaces:**
- Consumes: `backend.auth.models.ALL_MODULES`
- Produces: lista JS `MODULES` com os seis IDs canônicos e agrupamento visual.

- [ ] **Step 1: Write the failing test**

```python
def test_admin_panel_exposes_both_image_modules():
    html = Path("frontend/admin.html").read_text()
    assert "{ id: 'hide_image_1', label: 'Hide Image 1'" in html
    assert "{ id: 'hide_image_2', label: 'Hide Image 2'" in html
    assert "Módulos HIDE VIDEO E IMAGE liberados" in html
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest -q tests/test_admin_module_controls.py`
Expected: FAIL because `hide_image_1` is absent from `frontend/admin.html`.

- [ ] **Step 3: Implement the minimal UI**

Extend `MODULES` with:

```javascript
{ id: 'hide_image_1', label: 'Hide Image 1', kind: 'image' },
{ id: 'hide_image_2', label: 'Hide Image 2', kind: 'image' },
```

Add `kind: 'video'` to existing entries and render headings “Vídeo” and
“Imagem” while preserving checkbox values and form serialization.

- [ ] **Step 4: Run focused and authorization tests**

Run: `pytest -q tests/test_admin_module_controls.py tests/test_auth_api.py tests/test_module_access.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/admin.html tests/test_admin_module_controls.py
git commit -m "feat: expose image module permissions in admin"
```

### Task 2: Manifesto de produção validado

**Files:**
- Create: `backend/models/artifact_manifest.py`
- Modify: `packaging/model_manifest.json`
- Test: `tests/test_model_artifact_manifest.py`

**Interfaces:**
- Produces: `ModelArtifact`, `ModelManifest.load(path)`, `validate_manifest(manifest)`.
- Consumed by: Tasks 3, 4 and 5.

- [ ] **Step 1: Write failing validation tests**

```python
def test_manifest_requires_version_r2_key_size_and_sha256():
    manifest = ModelManifest.load(MANIFEST)
    assert manifest.release
    assert len(manifest.artifacts) == 14
    for item in manifest.artifacts:
        assert item.version and item.r2_key.startswith("models/")
        assert item.size_bytes > 0 and len(item.sha256) == 64

def test_manifest_rejects_duplicate_r2_keys():
    with pytest.raises(ValueError, match="duplicate_r2_key"):
        validate_manifest(duplicate_fixture())
```

- [ ] **Step 2: Verify RED**

Run: `pytest -q tests/test_model_artifact_manifest.py`
Expected: FAIL because the module and production fields do not exist.

- [ ] **Step 3: Implement immutable parsing**

Define frozen dataclasses and validate ID, semantic release string, relative
destination, exact size, lowercase SHA-256 and unique ID/R2 key. Evolve the
JSON to schema version 2 with release `2026.08.17.1` and private keys under
`models/releases/2026.08.17.1/`.

- [ ] **Step 4: Verify GREEN**

Run: `pytest -q tests/test_model_artifact_manifest.py tests/test_model_manifest.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/models/artifact_manifest.py packaging/model_manifest.json tests/test_model_artifact_manifest.py tests/test_model_manifest.py
git commit -m "feat: define immutable production model manifest"
```

### Task 3: Catálogo e histórico PostgreSQL

**Files:**
- Create: `backend/persistence/migrations/versions/0008_model_registry.py`
- Modify: `backend/persistence/models.py`
- Create: `backend/models/artifact_repository.py`
- Test: `tests/test_model_registry_migration.py`
- Test: `tests/test_model_artifact_repository.py`

**Interfaces:**
- Produces: `PostgresModelRepository.active_release()`, `.worker_inventory()`,
  `.record_worker_state(...)`, `.promote_release(...)`, `.rollback_release(...)`.

- [ ] **Step 1: Write failing schema/repository tests**

```python
def test_registry_tables_are_private_and_constrained():
    source = MIGRATION.read_text()
    for table in ("model_artifacts", "model_releases", "worker_model_inventory", "model_update_events"):
        assert f'"{table}"' in source
    assert "uq_model_artifact_key_version" in source
    assert "ix_model_release_single_active" in source

def test_promote_release_records_audit_event(repository):
    repository.promote_release(RELEASE_ID, ADMIN_ID)
    assert repository.active_release()["id"] == RELEASE_ID
    assert repository.events()[-1]["event_type"] == "promoted"
```

- [ ] **Step 2: Verify RED**

Run: `pytest -q tests/test_model_registry_migration.py tests/test_model_artifact_repository.py`
Expected: FAIL because migration/repository are absent.

- [ ] **Step 3: Add migration, tables and transactional repository**

Use UUID primary keys, enum-like check constraints, timestamptz, bigint size,
JSONB bounded metadata and partial unique index where `active = true`. Promotion
takes an advisory transaction lock, deactivates the prior release, activates
the candidate and appends an audit event in one transaction.

- [ ] **Step 4: Apply and test migration locally**

Run: `python -m alembic upgrade head`
Expected: revision `0008` applied.

Run: `pytest -q tests/test_model_registry_migration.py tests/test_model_artifact_repository.py tests/test_database_health.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/persistence backend/models/artifact_repository.py tests/test_model_registry_migration.py tests/test_model_artifact_repository.py
git commit -m "feat: persist model releases and worker inventory"
```

### Task 4: Sincronização segura R2 para SSD

**Files:**
- Create: `backend/models/artifact_sync.py`
- Modify: `backend/storage/object_store.py`
- Test: `tests/test_model_artifact_sync.py`

**Interfaces:**
- Produces: `ArtifactSynchronizer.sync(manifest, root) -> SyncReport`.
- `SyncReport` exposes `verified`, `downloaded`, `bytes_downloaded`, `errors`.

- [ ] **Step 1: Write failing synchronization tests**

```python
def test_valid_cached_artifact_is_not_downloaded(tmp_path, store, artifact):
    write_valid(tmp_path, artifact)
    report = ArtifactSynchronizer(store).sync(manifest(artifact), tmp_path)
    assert report.downloaded == 0
    assert store.downloads == []

def test_corrupt_download_never_replaces_active_file(tmp_path, corrupt_store, artifact):
    active = write_valid_previous(tmp_path, artifact)
    with pytest.raises(ArtifactIntegrityError):
        ArtifactSynchronizer(corrupt_store).sync(manifest(artifact), tmp_path)
    assert active.read_bytes() == b"previous"
```

- [ ] **Step 2: Verify RED**

Run: `pytest -q tests/test_model_artifact_sync.py`
Expected: FAIL because synchronizer does not exist.

- [ ] **Step 3: Implement streaming, hash and atomic replace**

Download to `<destination>.partial-<uuid>`, stream SHA-256 without holding the
file in memory, validate exact size/hash, `fsync`, then `os.replace`. Remove
only the temporary file after failure. Add `head` support to ObjectStore but
trust the manifest hash calculated locally.

- [ ] **Step 4: Verify GREEN**

Run: `pytest -q tests/test_model_artifact_sync.py tests/test_object_store.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/models/artifact_sync.py backend/storage/object_store.py tests/test_model_artifact_sync.py tests/test_object_store.py
git commit -m "feat: securely synchronize model artifacts from r2"
```

### Task 5: Prontidão e bloqueio de downloads públicos

**Files:**
- Create: `backend/models/worker_readiness.py`
- Modify: `backend/workers/runner.py`
- Modify: `backend/core/model_paths.py`
- Modify: `backend/models/model_cache.py`
- Modify: `backend/models/ensemble_registry.py`
- Modify: `backend/audio/asr_attack.py`
- Test: `tests/test_worker_model_readiness.py`
- Test: `tests/test_offline_model_loading.py`

**Interfaces:**
- Produces: `prepare_worker_models(...) -> WorkerReadiness` and
  `assert_offline_artifact(path, model_key)`.
- Consumed by: `run_worker` before `WorkerRunner.run_once()`.

- [ ] **Step 1: Write failing readiness/offline tests**

```python
def test_worker_never_claims_before_models_are_ready(worker, jobs):
    worker.prepare = lambda: WorkerReadiness("blocked", errors=("missing",))
    worker.run_forever_once()
    assert jobs.claim_calls == 0

def test_configured_web_model_dir_rejects_missing_weight(tmp_path):
    with patch.dict(os.environ, {"ADVERSARIAL_VIDEO_MODEL_DIR": str(tmp_path), "MODEL_OFFLINE_REQUIRED": "1"}):
        with pytest.raises(FileNotFoundError, match="model_artifact_missing"):
            resolve_yolo_weight("yolov8n.pt")
```

- [ ] **Step 2: Verify RED**

Run: `pytest -q tests/test_worker_model_readiness.py tests/test_offline_model_loading.py`
Expected: FAIL because readiness and fail-closed loading are absent.

- [ ] **Step 3: Implement preparation gate and safe loaders**

At worker startup load the active manifest, synchronize, smoke-test required
models and publish `ready`. With `MODEL_OFFLINE_REQUIRED=1`, resolve exact
local paths and raise a bounded error before calling libraries that might
download. Do not enable offline-required mode for the development desktop.

- [ ] **Step 4: Verify GREEN and worker regressions**

Run: `pytest -q tests/test_worker_model_readiness.py tests/test_offline_model_loading.py tests/test_worker_runner.py tests/test_model_bootstrap.py tests/test_offline_resources.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/models backend/workers/runner.py backend/core/model_paths.py backend/audio/asr_attack.py tests/test_worker_model_readiness.py tests/test_offline_model_loading.py
git commit -m "feat: gate gpu workers on verified offline models"
```

### Task 6: APIs e painel de modelos

**Files:**
- Create: `backend/api/routes_admin_models.py`
- Modify: `backend/main.py`
- Modify: `frontend/admin.html`
- Create: `frontend/js/admin-models.js`
- Test: `tests/test_admin_model_api.py`
- Test: `tests/test_admin_model_ui.py`

**Interfaces:**
- Produces: rotas GET de releases/workers e POST de validate/promote/rollback.
- Consumes: `PostgresModelRepository` e autenticação `require_admin`.

- [ ] **Step 1: Write failing authorization and UI tests**

```python
def test_model_routes_require_admin(client, user_cookie):
    assert client.get("/api/admin/model-releases", cookies=user_cookie).status_code == 403

def test_admin_page_loads_model_control_without_secrets():
    html = Path("frontend/admin.html").read_text()
    assert "Modelos e workers" in html
    assert "admin-models.js" in html
    assert "R2_SECRET_ACCESS_KEY" not in html
```

- [ ] **Step 2: Verify RED**

Run: `pytest -q tests/test_admin_model_api.py tests/test_admin_model_ui.py`
Expected: FAIL because routes/section are absent.

- [ ] **Step 3: Implement bounded admin API and UI**

Return only release labels, counts, worker state and bounded messages. Mutation
routes require admin, active 2FA, same-origin CSRF token and confirmation body.
Long validations return operation ID and status polling. Render badges and
buttons with disabled/loading/error states.

- [ ] **Step 4: Verify GREEN**

Run: `pytest -q tests/test_admin_model_api.py tests/test_admin_model_ui.py tests/test_auth_api.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/api/routes_admin_models.py backend/main.py frontend/admin.html frontend/js/admin-models.js tests/test_admin_model_api.py tests/test_admin_model_ui.py
git commit -m "feat: add admin model health and release controls"
```

### Task 7: Importação inicial para R2 e implantação

**Files:**
- Create: `scripts/publish_model_release.py`
- Create: `scripts/verify_model_release.py`
- Modify: `Dockerfile`
- Modify: `deploy/systemd/hidevideo-worker.service` if present
- Modify: `.env.example`
- Test: `tests/test_publish_model_release.py`

**Interfaces:**
- Produces CLI `publish_model_release.py --manifest ... --dry-run` e
  `verify_model_release.py --manifest ...`.

- [ ] **Step 1: Write failing CLI tests**

```python
def test_publish_dry_run_never_writes(fake_store, manifest_path):
    result = publish(manifest_path, fake_store, dry_run=True)
    assert result.required == 14
    assert fake_store.put_calls == []

def test_publish_refuses_source_hash_mismatch(fake_store, bad_manifest):
    with pytest.raises(ArtifactIntegrityError):
        publish(bad_manifest, fake_store, dry_run=False)
```

- [ ] **Step 2: Verify RED**

Run: `pytest -q tests/test_publish_model_release.py`
Expected: FAIL because publishing CLI is absent.

- [ ] **Step 3: Implement import/verification CLIs and runtime configuration**

The publisher reads only local source files, verifies size/hash, uploads with
private content type and rechecks object metadata. It never prints credentials.
Docker sets `MODEL_OFFLINE_REQUIRED=1` only for web workers and preserves the
model volume. `.env.example` documents variable names without values.

- [ ] **Step 4: Run dry-run, publish, remote verification and migrations**

Run: `python scripts/publish_model_release.py --manifest packaging/model_manifest.json --dry-run`
Expected: lists 14 verified/planned artifacts and performs no writes.

Run with protected production environment:
`python scripts/publish_model_release.py --manifest packaging/model_manifest.json`
Expected: 14 R2 artifacts uploaded or reused after exact verification.

Run: `python scripts/verify_model_release.py --manifest packaging/model_manifest.json`
Expected: 14/14 valid.

Apply migration `0008` to the configured Supabase database and seed release
`2026.08.17.1` transactionally.

- [ ] **Step 5: Run full local verification**

Run: `pytest -q`
Expected: zero failures.

Run: `node --test tests_js/*.test.js`
Expected: zero failures.

- [ ] **Step 6: Deploy canary worker and web application**

Deploy the commit to one GPU, verify its state reaches `ready`, process one
reference image and one reference video, then deploy remaining workers. Verify
`https://hidevideo.pro/health/ready`, administrator module controls and the
model health panel.

- [ ] **Step 7: Commit deployment assets and push**

```bash
git add scripts/publish_model_release.py scripts/verify_model_release.py Dockerfile deploy .env.example tests/test_publish_model_release.py
git commit -m "feat: deploy verified private model releases"
git push origin main
```

