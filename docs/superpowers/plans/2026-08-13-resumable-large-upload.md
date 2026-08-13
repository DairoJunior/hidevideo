# Resumable Large Upload Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upload as many as 10 files of up to 500 MB through Cloudflare Free/Pro in bounded, resumable 8 MiB requests and reveal module selection after finalization.

**Architecture:** FastAPI exposes authenticated start, chunk, status, complete, and abort operations backed by PostgreSQL upload reservations and `.part` files on disk. The browser advances from server-confirmed offsets, retries chunks safely, and shows per-file failures. Existing small-file endpoints remain compatible.

**Tech Stack:** FastAPI, SQLAlchemy/PostgreSQL, Alembic, vanilla JavaScript XMLHttpRequest, unittest.

**Spec:** `docs/superpowers/specs/2026-08-13-resumable-large-upload-design.md`

## Global Constraints

- Maximum 10 files per batch and 500 MB per file.
- Chunk size is 8 MiB.
- Never buffer a complete video in browser application code or server memory.
- Every operation requires the authenticated owner; foreign IDs return 404.
- Media remains on local disk for this phase and expires after 24 hours.

---

### Task 1: Persistent resumable upload state

**Files:**
- Modify: `backend/persistence/models.py`
- Create: `backend/persistence/migrations/versions/0002_resumable_uploads.py`
- Modify: `backend/storage/upload_repository.py`
- Test: `tests/test_resumable_upload_repository.py`

**Interfaces:**
- Produces: `UploadRepository.reserve(...)`, `get_owned(upload_id, owner_id, include_incomplete=True)`, `advance_offset(upload_id, owner_id, expected_offset, received_size)`, and `abort(upload_id, owner_id)`.

- [ ] Write tests proving offsets advance conditionally, ownership is enforced, and retries return the committed offset.
- [ ] Run the focused tests and observe the expected missing-interface failures.
- [ ] Add `expected_size`, `received_size`, and `upload_completed_at` columns and migration `0002`.
- [ ] Implement repository transitions with conditional SQL updates.
- [ ] Run focused tests and render both migrations as offline PostgreSQL SQL.
- [ ] Commit the persistence task.

### Task 2: Disk-backed resumable upload service

**Files:**
- Create: `backend/storage/resumable_upload.py`
- Modify: `backend/storage/file_store.py`
- Test: `tests/test_resumable_upload_service.py`

**Interfaces:**
- Consumes: repository interfaces from Task 1.
- Produces: `ResumableUploadService.start`, `append`, `status`, `complete`, and `abort`.

- [ ] Write tests for sequential append, repeated-chunk idempotency, offset conflict, size overflow, atomic completion, and partial deletion.
- [ ] Run focused tests and observe expected failures.
- [ ] Implement 1 MiB bounded reads into an 8 MiB maximum chunk and atomic `.part` rename.
- [ ] Reuse `FileStore` validation/checksum/finalization without inserting a second row.
- [ ] Run focused and existing upload tests.
- [ ] Commit the service task.

### Task 3: Authenticated chunk API

**Files:**
- Modify: `backend/api/routes_upload.py`
- Modify: `backend/main.py`
- Test: `tests/test_resumable_upload_api.py`

**Interfaces:**
- Produces: `POST /api/uploads/start`, `PUT /api/uploads/{id}/chunk?offset=N`, `GET /api/uploads/{id}`, `POST /api/uploads/{id}/complete`, and `DELETE /api/uploads/{id}`.

- [ ] Write API contract tests for authentication, ownership, offset conflict, 500 MB limit, and structured errors.
- [ ] Run tests and observe missing-route failures.
- [ ] Add request models and endpoints that delegate to the service.
- [ ] Return `409` with `committed_offset` for recoverable offset mismatches and `404` for foreign IDs.
- [ ] Run API and full backend tests.
- [ ] Commit the API task.

### Task 4: Browser chunking, retry, and module reveal

**Files:**
- Modify: `frontend/js/upload.js`
- Modify: `frontend/index.html`
- Create: `tests/test_resumable_upload_frontend.py`

**Interfaces:**
- Consumes: Task 3 endpoints.
- Produces: `uploadFileResumable(file, onProgress)` and per-file retry controls.

- [ ] Write source contract tests requiring 8 MiB slices, server-confirmed progress, finalization state, visible error text, retry, and `onUploadComplete` after success.
- [ ] Run tests and observe failures.
- [ ] Implement start/status/chunk/complete requests with up to three network retries per chunk.
- [ ] Replace direct upload for videos and files over 8 MiB; keep small image compatibility.
- [ ] Show `finalizing`, detailed failure, and retry states; reveal modes after the first finalized file.
- [ ] Bump the upload script cache key and run frontend contract tests.
- [ ] Commit the browser task.

### Task 5: Retention, production integration, and deployment

**Files:**
- Modify: `backend/core/job_manager.py` or janitor integration point
- Modify: `tests/test_export_retention.py`

**Interfaces:**
- Consumes: incomplete upload states and 24-hour expiry.
- Produces: cleanup of expired `.part` files and database rows/states.

- [ ] Add a failing cleanup test for expired partial uploads.
- [ ] Implement partial-file cleanup without touching active uploads.
- [ ] Run all Python and frontend tests, compileall, migration SQL rendering, and dependency checks.
- [ ] Deploy candidate, apply migration `0002`, and restart only the web process.
- [ ] Test a small image, small video, and a generated file larger than 100 MB through `https://hidevideo.pro`; verify checksum, bounded RAM, module reveal, CUDA, and readiness.
- [ ] Commit, push `codex/deploy-supabase-gpu`, and report residual risks.
