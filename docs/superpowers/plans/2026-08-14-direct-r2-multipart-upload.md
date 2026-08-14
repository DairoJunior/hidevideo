# Direct R2 Multipart Upload Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upload videos and images directly from authenticated clients to private Cloudflare R2 with adaptive multipart concurrency, resumability, validation, and a feature-flagged legacy fallback.

**Architecture:** FastAPI remains the control plane and creates server-owned object keys plus R2 multipart sessions. The browser sends 16 MiB parts directly to R2 using short-lived presigned `UploadPart` URLs, then asks FastAPI to complete and validate the object. PostgreSQL owns lifecycle/idempotency state; media bytes do not traverse FastAPI in the direct path.

**Tech Stack:** Python 3.10, FastAPI, Pydantic, SQLAlchemy/PostgreSQL, Alembic, boto3 S3 API, Cloudflare R2, vanilla JavaScript, Python `unittest`, Node.js frontend tests.

**Spec:** `docs/superpowers/specs/2026-08-14-hidevideo-hybrid-local-cloud-design.md`

## Global Constraints

- At most 10 files per batch.
- Videos are limited to 300 MiB, 120 seconds, and 1920 x 1080.
- Default multipart part size is 16 MiB; client concurrency adapts from 2 through 6 and starts at 4.
- At most 2 active files and 8 active part requests per user.
- The private R2 bucket is never made public and permanent credentials never reach clients.
- Presigned `UploadPart` URLs expire after 30 minutes and are scoped to one key, upload id, and part number.
- FastAPI never reads complete media into RAM; workers and validation use disk streaming.
- PostgreSQL/Alembic history is append-only and remains in schema `hidevideo`.
- Existing `/api/uploads/start`, chunk, and complete endpoints remain behind a rollback feature flag until direct upload acceptance passes.
- All behavior changes follow test-first red-green-refactor cycles.

---

## File structure

- `backend/storage/multipart_upload.py`: R2 multipart control service and lifecycle policy.
- `backend/storage/object_store.py`: narrow S3 multipart and presigning primitives.
- `backend/storage/upload_repository.py`: transactional multipart/idempotency persistence.
- `backend/api/routes_multipart_upload.py`: authenticated HTTP control-plane endpoints.
- `backend/core/media_inspection.py`: bounded R2-to-temp validation shared by completion and workers.
- `backend/persistence/models.py`: runtime multipart columns and constraints.
- `backend/persistence/migrations/versions/0004_direct_r2_multipart.py`: append-only database migration.
- `frontend/js/multipart-upload.js`: adaptive scheduler, retries, resume state, and abort.
- `frontend/js/upload.js`: choose direct versus legacy transport and normalize UI events.
- `backend/main.py`: register the router and multipart janitor.
- `tests/test_multipart_object_store.py`: S3 API contract and secret-safety tests.
- `tests/test_multipart_repository.py`: ownership, state, and idempotency tests.
- `tests/test_multipart_upload_api.py`: endpoint and authorization integration tests.
- `tests/test_media_inspection.py`: bounded validation tests.
- `tests/test_multipart_upload_frontend.js`: browser scheduler contract tests.
- `tests/test_multipart_limits.py`: product limit and concurrency policy tests.

---

### Task 1: Product limits and feature configuration

**Files:**
- Modify: `backend/config.py`
- Modify: `backend/api/routes_upload.py`
- Modify: `frontend/js/upload.js`
- Create: `tests/test_multipart_limits.py`
- Modify: `tests/test_resumable_upload_frontend.py`

**Interfaces:**
- Produces: `MAX_VIDEO_SIZE_MB=300`, `MAX_VIDEO_DURATION_SEC=120`, `MULTIPART_PART_SIZE_BYTES`, `MULTIPART_URL_TTL_SEC`, `DIRECT_R2_UPLOAD_ENABLED`, `MULTIPART_MAX_ACTIVE_FILES_PER_USER`, and `MULTIPART_MAX_ACTIVE_PARTS_PER_USER`.
- Consumes: existing environment-loading conventions in `backend/config.py`.

- [ ] **Step 1: Write failing configuration tests**

```python
class MultipartLimitTests(unittest.TestCase):
    def test_product_video_limits_are_300_mib_and_120_seconds(self):
        self.assertEqual(config.MAX_VIDEO_SIZE_MB, 300)
        self.assertEqual(config.MAX_VIDEO_DURATION_SEC, 120)

    def test_multipart_defaults_are_bounded(self):
        self.assertEqual(config.MULTIPART_PART_SIZE_BYTES, 16 * 1024 * 1024)
        self.assertEqual(config.MULTIPART_URL_TTL_SEC, 1800)
        self.assertEqual(config.MULTIPART_MAX_ACTIVE_FILES_PER_USER, 2)
        self.assertEqual(config.MULTIPART_MAX_ACTIVE_PARTS_PER_USER, 8)
```

- [ ] **Step 2: Run the tests and verify RED**

Run: `python -m unittest tests.test_multipart_limits tests.test_resumable_upload_frontend -v`  
Expected: failures because multipart configuration does not exist and legacy limits are 500 MiB/300 seconds.

- [ ] **Step 3: Add minimal environment-backed configuration**

```python
MAX_VIDEO_DURATION_SEC = int(os.environ.get("HIDEVIDEO_MAX_VIDEO_DURATION_SEC", "120"))
MAX_VIDEO_SIZE_MB = int(os.environ.get("HIDEVIDEO_MAX_VIDEO_SIZE_MB", "300"))
MULTIPART_PART_SIZE_BYTES = int(os.environ.get("HIDEVIDEO_MULTIPART_PART_BYTES", str(16 * 1024**2)))
MULTIPART_URL_TTL_SEC = int(os.environ.get("HIDEVIDEO_MULTIPART_URL_TTL_SEC", "1800"))
MULTIPART_MAX_ACTIVE_FILES_PER_USER = int(os.environ.get("HIDEVIDEO_MULTIPART_ACTIVE_FILES", "2"))
MULTIPART_MAX_ACTIVE_PARTS_PER_USER = int(os.environ.get("HIDEVIDEO_MULTIPART_ACTIVE_PARTS", "8"))
DIRECT_R2_UPLOAD_ENABLED = os.environ.get("HIDEVIDEO_DIRECT_R2_UPLOAD", "0") == "1"
```

Update API declarations and frontend preflight to reject oversized files before reserving storage. Keep server validation authoritative.

- [ ] **Step 4: Run targeted tests and verify GREEN**

Run: `python -m unittest tests.test_multipart_limits tests.test_resumable_upload_frontend tests.test_media_safety -v`  
Expected: all pass with 300 MiB/120-second defaults.

- [ ] **Step 5: Commit**

```bash
git add backend/config.py backend/api/routes_upload.py frontend/js/upload.js tests/test_multipart_limits.py tests/test_resumable_upload_frontend.py
git commit -m "feat: enforce production media limits"
```

---

### Task 2: Persist multipart lifecycle and idempotency

**Files:**
- Modify: `backend/persistence/models.py`
- Create: `backend/persistence/migrations/versions/0004_direct_r2_multipart.py`
- Modify: `backend/storage/upload_repository.py`
- Create: `tests/test_multipart_repository.py`
- Modify: `tests/test_migration_contract.py`

**Interfaces:**
- Produces: `reserve_multipart(...)`, `record_multipart_part(...)`, `mark_multipart_completing(...)`, `mark_uploaded_unverified(...)`, `mark_validation_failed(...)`, `list_expired_multipart(...)`.
- Lifecycle: `multipart_pending -> multipart_uploading -> multipart_completing -> uploaded_unverified -> available`, or terminal `rejected/deleted`.
- Consumes: owner UUID, idempotency key, expected size, R2 object key, R2 multipart upload id.

- [ ] **Step 1: Write repository and migration tests**

Tests must assert:

```python
self.assertEqual(reserved["multipart_state"], "multipart_pending")
self.assertEqual(replayed["upload_id"], reserved["upload_id"])
self.assertRaises(ValueError, repository.reserve_multipart, other_owner, same_owner_key, ...)
self.assertFalse(repository.record_multipart_part(upload_id, other_owner, 1, "etag"))
self.assertTrue(repository.mark_multipart_completing(upload_id, owner))
self.assertFalse(repository.mark_multipart_completing(upload_id, owner))
```

The migration test must require revision `0004`, `down_revision = "0003"`, schema `hidevideo`, a unique `(owner_id, idempotency_key)` constraint, a multipart-state check constraint, and an expiry index for active multipart rows.

- [ ] **Step 2: Run tests and verify RED**

Run: `python -m unittest tests.test_multipart_repository tests.test_migration_contract -v`  
Expected: failures for missing revision, columns, and repository methods.

- [ ] **Step 3: Implement migration and transactional repository methods**

Add upload columns:

```text
idempotency_key text
multipart_upload_id text
multipart_state varchar(24)
multipart_parts jsonb not null default '{}'
validation_error text
```

Never persist presigned URLs. Store part numbers and normalized ETags only. All mutating queries include both upload id and owner id plus the expected current state.

- [ ] **Step 4: Run repository and migration suites**

Run: `python -m unittest tests.test_multipart_repository tests.test_migration_contract tests.test_postgres_upload_repository -v`  
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/persistence/models.py backend/persistence/migrations/versions/0004_direct_r2_multipart.py backend/storage/upload_repository.py tests/test_multipart_repository.py tests/test_migration_contract.py
git commit -m "feat: persist multipart upload lifecycle"
```

---

### Task 3: Add narrow R2 multipart primitives

**Files:**
- Modify: `backend/storage/object_store.py`
- Create: `tests/test_multipart_object_store.py`

**Interfaces:**
- Produces:
  - `create_multipart(key: str, content_type: str) -> str`
  - `presign_upload_part(key: str, upload_id: str, part_number: int, expires_sec: int) -> str`
  - `complete_multipart(key: str, upload_id: str, parts: list[dict]) -> ObjectMetadata`
  - `abort_multipart(key: str, upload_id: str) -> None`
  - `list_uploaded_parts(key: str, upload_id: str) -> list[dict]`
- Consumes: private S3 client and validated relative object keys.

- [ ] **Step 1: Write failing S3 contract tests**

Use a fake client and assert exact operations and arguments, including `ClientMethod="upload_part"`, `Params={"Bucket", "Key", "UploadId", "PartNumber"}`, and `ExpiresIn=1800`. Assert unsafe keys and part numbers outside `1..10000` fail before a client call. Assert exception strings never contain access keys or full presigned query strings.

- [ ] **Step 2: Run tests and verify RED**

Run: `python -m unittest tests.test_multipart_object_store -v`  
Expected: missing multipart methods.

- [ ] **Step 3: Implement minimal primitives**

Normalize ETags by stripping surrounding quotes. Sort completion parts by `PartNumber`, reject duplicates, and compare `head()` size after completion. Do not add a public-object or bucket-policy API.

- [ ] **Step 4: Run object-store tests and verify GREEN**

Run: `python -m unittest tests.test_multipart_object_store tests.test_object_store -v`  
Expected: all pass and existing streaming transfers remain unchanged.

- [ ] **Step 5: Commit**

```bash
git add backend/storage/object_store.py tests/test_multipart_object_store.py
git commit -m "feat: add private R2 multipart primitives"
```

---

### Task 4: Build the multipart control service

**Files:**
- Create: `backend/storage/multipart_upload.py`
- Create: `tests/test_multipart_upload_service.py`

**Interfaces:**
- Produces: `MultipartUploadService.start`, `.sign_parts`, `.status`, `.complete`, `.abort`, and `.cleanup_expired`.
- Consumes: `UploadRepository`, `ObjectStore`, product limits, authenticated owner id.

- [ ] **Step 1: Write failing service tests**

Cover owner-scoped idempotent start, opaque object keys, image/video allowlists, 300 MiB rejection, maximum active sessions, signing only requested missing parts, sorted/unique completion, `HEAD` size mismatch, idempotent completion, owner-only abort, and expired-session cleanup.

The expected object-key shape is:

```text
uploads/<owner-uuid>/<upload-uuid>/original.<normalized-extension>
```

- [ ] **Step 2: Run tests and verify RED**

Run: `python -m unittest tests.test_multipart_upload_service -v`  
Expected: module missing.

- [ ] **Step 3: Implement the service**

Keep coordination methods synchronous because boto3 and the repository are synchronous. Perform no media-byte reads. Treat a repeated start with the same owner/idempotency key and identical declaration as recovery; reject conflicting declarations.

- [ ] **Step 4: Run service tests and verify GREEN**

Run: `python -m unittest tests.test_multipart_upload_service tests.test_multipart_repository tests.test_multipart_object_store -v`  
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/storage/multipart_upload.py tests/test_multipart_upload_service.py
git commit -m "feat: orchestrate direct multipart uploads"
```

---

### Task 5: Expose authenticated multipart endpoints

**Files:**
- Create: `backend/api/routes_multipart_upload.py`
- Modify: `backend/main.py`
- Create: `tests/test_multipart_upload_api.py`
- Modify: `tests/test_security_hardening.py`

**Interfaces:**
- `POST /api/multipart/start`
- `POST /api/multipart/{upload_id}/parts/sign`
- `GET /api/multipart/{upload_id}`
- `POST /api/multipart/{upload_id}/complete`
- `DELETE /api/multipart/{upload_id}`

- [ ] **Step 1: Write failing API tests**

Assert authentication on every endpoint; owner isolation; request bounds; no server-generated key override; no credentials or permanent S3 URL in responses; status recovery; completion idempotency; and `503` when direct R2 is disabled/unavailable. Ensure CSRF/origin policy matches other state-changing authenticated routes.

- [ ] **Step 2: Run tests and verify RED**

Run: `python -m unittest tests.test_multipart_upload_api tests.test_security_hardening -v`  
Expected: routes return 404.

- [ ] **Step 3: Implement schemas, dependency factory, and router**

Response contract for start:

```json
{
  "upload_id": "uuid",
  "part_size": 16777216,
  "expected_parts": 19,
  "completed_parts": [],
  "expires_at": "RFC3339"
}
```

Signing returns only `{part_number, url, expires_at}`. Completion accepts only `{part_number, etag}` entries and ignores client-supplied object keys.

- [ ] **Step 4: Run API/security suites**

Run: `python -m unittest tests.test_multipart_upload_api tests.test_security_hardening tests.test_resumable_upload_api -v`  
Expected: all pass; legacy API remains available.

- [ ] **Step 5: Commit**

```bash
git add backend/api/routes_multipart_upload.py backend/main.py tests/test_multipart_upload_api.py tests/test_security_hardening.py
git commit -m "feat: expose authenticated multipart control API"
```

---

### Task 6: Validate completed R2 media without API proxying

**Files:**
- Create: `backend/core/media_inspection.py`
- Modify: `backend/storage/multipart_upload.py`
- Modify: `backend/storage/file_store.py`
- Create: `tests/test_media_inspection.py`

**Interfaces:**
- Produces: `inspect_object(upload: dict, object_store: ObjectStore, workspace_root: Path) -> MediaInspection`.
- `MediaInspection` contains byte size, SHA-256, kind, normalized media facts, and validation outcome.

- [ ] **Step 1: Write failing bounded-I/O tests**

Tests patch `Path.read_bytes` and `ObjectStore.get_bytes` to fail if called, provide tiny valid/invalid fixtures, and assert streamed download, incremental SHA-256, signature validation, image dimension limits, video duration/resolution limits, and workspace deletion on every exit.

- [ ] **Step 2: Run tests and verify RED**

Run: `python -m unittest tests.test_media_inspection -v`  
Expected: module missing.

- [ ] **Step 3: Implement inspection through a unique temporary directory**

Use `ObjectStore.download_file`, existing `is_valid_signature`, `validate_image_file`, `get_video_info`, and `validate_video_facts`. Mark the upload `available` only after successful inspection. On failure, mark it `rejected`, delete the R2 object, retain safe error metadata, and never enqueue a job.

- [ ] **Step 4: Run media and R2 flow tests**

Run: `python -m unittest tests.test_media_inspection tests.test_media_safety tests.test_r2_media_flow -v`  
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/core/media_inspection.py backend/storage/multipart_upload.py backend/storage/file_store.py tests/test_media_inspection.py
git commit -m "feat: validate completed R2 media safely"
```

---

### Task 7: Implement the adaptive browser multipart client

**Files:**
- Create: `frontend/js/multipart-upload.js`
- Modify: `frontend/index.html`
- Modify: `frontend/js/upload.js`
- Create: `tests/test_multipart_upload_frontend.js`
- Modify: `tests/test_resumable_upload_frontend.py`

**Interfaces:**
- Produces: `uploadMultipart(file, options) -> Promise<UploadResult>` and `resumeMultipart(file, savedState, options)`.
- Events: `onProgress({uploadedBytes,totalBytes,percent,activeParts,phase})`, `onState`, and abort signal.
- Consumes: multipart API endpoints and browser `Blob.slice`.

- [ ] **Step 1: Write failing Node tests for the scheduler**

Use fake `fetch`, `Blob`, timers, and storage. Assert 16 MiB slices, initial concurrency 4, maximum 6, reduction to 2 after timeout/429, three retries with jittered backoff, aggregate byte progress, ETag capture, ordered completion, two active files/8 parts per user, abort, reload recovery, and no file bytes in persisted JSON.

- [ ] **Step 2: Run tests and verify RED**

Run: `node --test tests/test_multipart_upload_frontend.js`  
Expected: module missing.

- [ ] **Step 3: Implement the scheduler and transport selection**

The direct transport is used only when `/api/multipart/start` succeeds and the feature capability is enabled. A `503` or explicit disabled response selects `uploadFileResumable`; authentication, validation, ownership, or quota errors do not silently fall back.

Persist state under a versioned owner/session-scoped key containing only upload id, file name, size, last modified, completed part numbers, ETags, and expiry. Re-selection must match all file facts before resume.

- [ ] **Step 4: Run frontend tests and verify GREEN**

Run: `node --test tests/test_multipart_upload_frontend.js tests/test_hv4_frontend.js tests/test_metadata_frontend.js tests/test_visual_noise_frontend.js`  
Run: `python -m unittest tests.test_resumable_upload_frontend tests.test_upload_restore_frontend -v`  
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add frontend/js/multipart-upload.js frontend/js/upload.js frontend/index.html tests/test_multipart_upload_frontend.js tests/test_resumable_upload_frontend.py
git commit -m "feat: upload directly to R2 from browser"
```

---

### Task 8: Cleanup, telemetry, load verification, and rollout controls

**Files:**
- Modify: `backend/main.py`
- Modify: `backend/api/routes_health.py`
- Modify: `backend/api/routes_workers.py`
- Modify: `backend/storage/multipart_upload.py`
- Create: `tests/test_multipart_cleanup.py`
- Create: `tests/test_multipart_load_contract.py`
- Modify: `docker-compose.yml`
- Modify: `deploy/gpu-container-start.sh`
- Modify: `docs/architecture/HideVideo_Arquitetura_Completa_2026-08-14.md`

**Interfaces:**
- Produces: multipart janitor, redacted stage metrics, readiness capability, feature flag, and rollback instructions.
- Consumes: upload expiry records, R2 abort/delete APIs, current health/admin patterns.

- [ ] **Step 1: Write failing cleanup and load-policy tests**

Assert expired multipart sessions are aborted before records become deleted, failures remain retryable without leaking URLs, janitor work is bounded per cycle, logs omit query strings, and the scheduler policy caps a simulated 30-user wave at 240 active part requests (30 users x 8 parts).

- [ ] **Step 2: Run tests and verify RED**

Run: `python -m unittest tests.test_multipart_cleanup tests.test_multipart_load_contract -v`  
Expected: missing cleanup and metric behavior.

- [ ] **Step 3: Implement janitor, metrics, health, and deployment flags**

Expose counts and durations, not filenames or signed URLs. Add `HIDEVIDEO_DIRECT_R2_UPLOAD=0` by default to templates; production rollout changes it only after migration and CORS verification. Document rollback as changing the flag to `0` and restarting the API, without deleting multipart database state.

- [ ] **Step 4: Run complete verification**

Run:

```bash
python -m unittest discover -s tests -v
node --test tests/*.js
python -m compileall backend desktop
git diff --check
```

Then run a production-like smoke test with a private test bucket:

```text
1 x 1 MiB image
1 x 20 MiB video
1 x 300 MiB synthetic 1080p/120-second video
10-file mixed batch
interrupted/reloaded upload
invalid signature
cross-owner status/complete attempt
```

Acceptance requires matching object size/checksum, bounded API RSS, no API media-byte request, correct recovery, R2 cleanup, and immediate module reveal after validation.

- [ ] **Step 5: Commit**

```bash
git add backend/main.py backend/api/routes_health.py backend/api/routes_workers.py backend/storage/multipart_upload.py tests/test_multipart_cleanup.py tests/test_multipart_load_contract.py docker-compose.yml deploy/gpu-container-start.sh docs/architecture/HideVideo_Arquitetura_Completa_2026-08-14.md
git commit -m "feat: operationalize direct multipart uploads"
```

---

## Rollout order

1. Deploy migration and API code with `HIDEVIDEO_DIRECT_R2_UPLOAD=0`.
2. Verify R2 bucket CORS for the exact production origin and required `PUT`/ETag exposure.
3. Enable for administrator accounts only.
4. Run real 20 MiB and 300 MiB uploads while observing API RSS, R2 operations, validation, and queue timing.
5. Enable 5%, 25%, 50%, then 100% of authenticated users.
6. Keep legacy resumable upload enabled for one stable release window.
7. Remove legacy proxy upload only under a separately approved cleanup plan.

