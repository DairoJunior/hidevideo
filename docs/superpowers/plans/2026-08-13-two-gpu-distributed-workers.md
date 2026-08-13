# Two-GPU Distributed Workers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Process two media jobs concurrently on two isolated NVIDIA A4500 workers with atomic PostgreSQL coordination and private Cloudflare R2 storage.

**Architecture:** The existing API instance submits jobs and continues to run worker `gpu-a4500-01`; a second private instance runs `gpu-a4500-02`. PostgreSQL provides atomic job claims and leases, while R2 becomes the shared source of truth for uploads and results; local disk is bounded temporary workspace only.

**Tech Stack:** Python 3.10, FastAPI, SQLAlchemy/PostgreSQL, Supabase pooler, boto3/S3 API, Cloudflare R2, PyTorch/CUDA, Alembic, unittest.

**Spec:** `docs/superpowers/specs/2026-08-13-two-gpu-distributed-workers-design.md`

## Global Constraints

- Keep the current application available during migration.
- Never expose PostgreSQL, worker, R2 credentials, or a second HTTP origin publicly.
- Keep uploads and results for 24 hours by default.
- Never load a complete video into application memory.
- A job may have only one valid worker lease at a time.
- Use the Supabase pooler with small bounded connection pools.
- Keep R2 buckets private and use least-privilege credentials.

---

### Task 1: R2 configuration contract and object-store adapter

**Files:**
- Modify: `backend/config.py`
- Create: `backend/storage/object_store.py`
- Test: `tests/test_object_store.py`
- Modify: `.env.example`

**Interfaces:**
- Produces: `ObjectStore.put_file(key: str, path: Path) -> ObjectMetadata`, `download_file(key: str, destination: Path) -> ObjectMetadata`, `delete(key: str) -> bool`, and `head(key: str) -> ObjectMetadata | None`.
- Consumes: `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_REGION=auto`.

- [ ] **Step 1: Write failing adapter tests**

Create tests with a fake S3 client that assert uploads use `upload_file`, downloads use `download_file`, object keys reject `..` and leading `/`, and no method calls `read_bytes()`.

- [ ] **Step 2: Verify the adapter tests fail**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_object_store -v`

Expected: import failure for `backend.storage.object_store`.

- [ ] **Step 3: Implement the minimal streaming adapter**

Implement an immutable `ObjectMetadata(key, size, etag)` record, strict key validation, S3 transfer methods, and configuration validation that never logs secrets.

- [ ] **Step 4: Verify adapter and configuration tests**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_object_store tests.test_config -v`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add backend/config.py backend/storage/object_store.py tests/test_object_store.py .env.example
git commit -m "feat: add private r2 object storage adapter"
```

### Task 2: Durable artifact catalog migration

**Files:**
- Create: `backend/persistence/migrations/versions/0003_distributed_workers.py`
- Modify: `backend/persistence/models.py`
- Modify: `backend/storage/upload_repository.py`
- Test: `tests/test_distributed_migration_contract.py`

**Interfaces:**
- Produces: upload/result `object_key`, `storage_backend`, and checksum fields plus job `attempt_count`, `max_attempts`, `worker_id`, and `lease_expires_at` constraints/indexes.
- Consumes: existing private `hidevideo.uploads`, `jobs`, and `job_results` tables.

- [ ] **Step 1: Write failing migration-contract tests**

Assert revision `0003` follows `0002`, adds object-location fields, adds a partial claim index on pending jobs, bounds attempts, and leaves every table in schema `hidevideo`.

- [ ] **Step 2: Verify migration tests fail**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_distributed_migration_contract -v`

Expected: revision `0003` not found.

- [ ] **Step 3: Add models and reversible migration**

Add nullable object fields for the dual-read migration period, lease/attempt constraints, and partial indexes supporting pending claims and expired leases.

- [ ] **Step 4: Render and test migration**

Run: `/opt/hidevideo/venv/bin/alembic upgrade head --sql` and `/opt/hidevideo/venv/bin/python -m unittest tests.test_migration_contract tests.test_distributed_migration_contract -v`.

Expected: SQL renders and all migration tests pass.

- [ ] **Step 5: Commit**

```bash
git add backend/persistence backend/storage/upload_repository.py tests/test_distributed_migration_contract.py
git commit -m "feat: catalog shared media and worker leases"
```

### Task 3: Atomic claim, heartbeat, lease renewal, and retry

**Files:**
- Modify: `backend/storage/job_repository.py`
- Create: `backend/workers/lease.py`
- Test: `tests/test_worker_leases.py`

**Interfaces:**
- Produces: `claim_next(worker_id: str, lease_seconds: int) -> Job | None`, `renew_lease(job_id: str, worker_id: str, lease_seconds: int) -> bool`, `complete_owned(...) -> bool`, and `requeue_expired(now) -> int`.
- Consumes: revision `0003` fields and the existing `Job` model.

- [ ] **Step 1: Write concurrent claim tests**

Test that two repository sessions cannot claim the same job, an incorrect worker cannot renew/complete it, an expired lease is requeued, and the retry ceiling yields `failed`.

- [ ] **Step 2: Verify lease tests fail**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_worker_leases -v`

Expected: missing lease methods.

- [ ] **Step 3: Implement transactional claims**

Use one short PostgreSQL transaction with `FOR UPDATE SKIP LOCKED`, set owner and expiry atomically, and condition every renewal/completion on matching `worker_id` and a valid lease.

- [ ] **Step 4: Verify concurrency tests**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_worker_leases tests.test_postgres_job_repository -v`

Expected: all tests pass without duplicate claims.

- [ ] **Step 5: Commit**

```bash
git add backend/storage/job_repository.py backend/workers/lease.py tests/test_worker_leases.py
git commit -m "feat: add atomic gpu worker leases"
```

### Task 4: Standalone bounded GPU worker

**Files:**
- Create: `backend/workers/runner.py`
- Create: `backend/workers/workspace.py`
- Modify: `backend/pipeline/orchestrator.py`
- Modify: `backend/core/device.py`
- Test: `tests/test_worker_runner.py`

**Interfaces:**
- Produces: `run_worker(worker_id: str, device_index: int, stop_event) -> None` and one-job-at-a-time processing per worker.
- Consumes: lease API, ObjectStore, pipeline, and `CUDA_VISIBLE_DEVICES`/device index.

- [ ] **Step 1: Write failing lifecycle tests**

Test claim → download → process → upload → complete, heartbeat renewal, cleanup in `finally`, lease loss cancellation, and failed/retry transitions using fakes.

- [ ] **Step 2: Verify runner tests fail**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_worker_runner -v`

Expected: missing worker runner.

- [ ] **Step 3: Implement worker and temporary workspace**

Create a unique bounded directory under `/var/lib/hidevideo/work`, stream objects through files, process one job, upload the result, clear CUDA cache, and remove the workspace in `finally`.

- [ ] **Step 4: Verify worker and pipeline tests**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_worker_runner tests.test_hv4_orchestrator -v`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add backend/workers backend/pipeline/orchestrator.py backend/core/device.py tests/test_worker_runner.py
git commit -m "feat: run isolated leased gpu workers"
```

### Task 5: Dual-write migration and authenticated result delivery

**Files:**
- Modify: `backend/api/routes_upload.py`
- Modify: `backend/api/routes_results.py`
- Modify: `backend/api/routes_export.py`
- Modify: `backend/storage/file_store.py`
- Test: `tests/test_r2_media_flow.py`

**Interfaces:**
- Produces: R2-backed upload/result paths with local fallback during migration.
- Consumes: ObjectStore and catalog object keys.

- [ ] **Step 1: Write failing media-flow tests**

Test multipart/chunked upload finalization into R2, owner-only reads, result download, 404 for another owner, local fallback for existing objects, and cleanup across both backends.

- [ ] **Step 2: Verify media-flow tests fail**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_r2_media_flow -v`

Expected: uploads remain local only.

- [ ] **Step 3: Implement dual write/read and private delivery**

Finalize uploads to R2 after SHA-256 verification, keep catalog ownership checks, prefer R2 reads, retain local fallback, and never expose permanent public R2 URLs.

- [ ] **Step 4: Run upload/security regression tests**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_r2_media_flow tests.test_streaming_upload tests.test_security_regressions -v`

Expected: all tests pass with bounded memory behavior.

- [ ] **Step 5: Commit**

```bash
git add backend/api backend/storage/file_store.py tests/test_r2_media_flow.py
git commit -m "feat: share private media through r2"
```

### Task 6: Worker service, deployment scripts, and health telemetry

**Files:**
- Create: `deploy/systemd/hidevideo-worker.service`
- Create: `deploy/install-worker.sh`
- Create: `backend/api/routes_workers.py`
- Modify: `backend/main.py`
- Test: `tests/test_worker_health.py`

**Interfaces:**
- Produces: worker systemd unit parameterized by `HIDEVIDEO_WORKER_ID`, private worker heartbeat records, and admin-only `/api/admin/workers` status.
- Consumes: existing environment file, worker runner, Supabase, and R2 credentials.

- [ ] **Step 1: Write failing health and deployment contract tests**

Assert unauthenticated users cannot read worker state, admins see worker/lease/GPU status, the service restarts on failure, and no service binds a public port.

- [ ] **Step 2: Verify tests fail**

Run: `/opt/hidevideo/venv/bin/python -m unittest tests.test_worker_health -v`

Expected: route/unit missing.

- [ ] **Step 3: Implement admin telemetry and service unit**

Add heartbeat persistence with sanitized metrics and a systemd worker that runs as a dedicated user, reads a mode-0600 environment file, and has restart/resource limits.

- [ ] **Step 4: Verify deployment tests and complete suite**

Run: `/opt/hidevideo/venv/bin/python -m unittest discover -s tests`

Expected: complete suite passes.

- [ ] **Step 5: Commit**

```bash
git add deploy backend/api/routes_workers.py backend/main.py tests/test_worker_health.py
git commit -m "feat: deploy and monitor gpu workers"
```

### Task 7: Production canary, second A4500, and failover acceptance

**Files:**
- Create: `docs/runbooks/two-gpu-deployment.md`
- Modify: `.env.example`

**Interfaces:**
- Consumes: all previous tasks.
- Produces: repeatable deployment and rollback procedure for `gpu-a4500-01` and `gpu-a4500-02`.

- [ ] **Step 1: Create and verify the private R2 bucket and scoped credentials**

Create `hidevideo-media`, keep public access disabled, create separate API/worker tokens, and verify put/head/get/delete against a disposable object without printing secrets.

- [ ] **Step 2: Apply migration and activate the first worker canary**

Back up configuration, run Alembic `0003`, deploy `gpu-a4500-01`, submit one image and one video, and verify checksum/result/cleanup while the current API remains healthy.

- [ ] **Step 3: Migrate current retained objects**

Upload each cataloged local file, compare size and SHA-256, update its object key transactionally, verify retrieval, and preserve local fallback until all objects pass.

- [ ] **Step 4: Provision and activate the second A4500**

Install from the committed revision, configure only worker service `gpu-a4500-02`, validate CUDA and R2/Supabase connectivity, then enable it without exposing an HTTP port.

- [ ] **Step 5: Run concurrency and failure acceptance tests**

Submit two representative videos, prove distinct `worker_id` values and simultaneous GPU utilization, terminate one worker during a disposable test job, and confirm lease expiry/recovery without duplicate completion.

- [ ] **Step 6: Finalize storage migration and document rollback**

After successful acceptance, disable local fallback, retain the verified backup for the agreed window, record exact rollback commands, and confirm 24-hour cleanup in PostgreSQL, R2, and local workspaces.

- [ ] **Step 7: Commit and push the runbook**

```bash
git add docs/runbooks/two-gpu-deployment.md .env.example
git commit -m "docs: add two-gpu deployment runbook"
git push origin codex/deploy-supabase-gpu
```

