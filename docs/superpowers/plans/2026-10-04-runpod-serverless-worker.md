# RunPod Serverless GPU Worker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Connect Contabo's durable job queue to a one-worker RunPod Serverless GPU endpoint while preserving CPU fallback and lease recovery.

**Architecture:** Contabo creates jobs and dispatches a non-blocking RunPod request. A RunPod handler claims one compatible PostgreSQL job, downloads input from private R2, runs the existing `WorkerRunner`, uploads the result to R2, and returns only sanitized status. Missing or failed RunPod configuration leaves the current local/CPU path unchanged.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy/PostgreSQL, boto3/R2, RunPod Serverless handler, Docker/NVIDIA CUDA, pytest.

**Spec:** `docs/superpowers/specs/2026-10-04-runpod-serverless-worker-design.md`

## Global Constraints

- Never place passwords, private keys, RunPod API keys, or Cloudflare tokens in Git or chat.
- PostgreSQL and R2 remain private server-side resources.
- Start with one RunPod worker maximum and explicit endpoint spend limits.
- Keep CPU/local execution as the fallback when RunPod is unavailable.
- A job must be claimed by exactly one worker and recover after lease expiry.

## Review Focus

- Missing RunPod configuration: process jobs through the existing path without crashing startup.
- Duplicate dispatches: a second request must not claim or complete an already-processing job.
- RunPod API timeout/5xx: keep the job pending and avoid logging the API key.
- Malformed handler input: return a stable error without touching the queue.
- Worker crash after claim: lease expiry must make the job eligible for retry.

### Task 1: Job-ID-aware worker runner

**Files:**
- Modify: `backend/workers/runner.py`
- Modify: `backend/storage/job_repository.py`
- Test: `tests/test_runpod_worker_runner.py`

**Interfaces:**
- Produce `PostgresJobRepository.claim_job(job_id, worker_id, lease_seconds, allowed_modules, worker_class) -> Job | None`.
- Produce `WorkerRunner.run_job(job_id: str) -> bool` and keep `run_once() -> bool` behavior unchanged.

- [ ] Write a failing test that creates a pending job and proves `run_job` claims only that ID.
- [ ] Run `pytest tests/test_runpod_worker_runner.py -q`; expect failure because `claim_job` and `run_job` do not exist.
- [ ] Implement the atomic `UPDATE ... WHERE state='pending'` claim and refactor the existing processing body into the shared `run_job` path.
- [ ] Add tests for wrong ID, already-processing ID, and successful completion using fake store/pipeline dependencies.
- [ ] Run the focused test file and the existing worker tests; expect all pass.
- [ ] Commit: `git add backend/workers/runner.py backend/storage/job_repository.py tests/test_runpod_worker_runner.py && git commit -m "feat: support targeted GPU worker jobs"`.

### Task 2: RunPod handler contract

**Files:**
- Create: `backend/runpod/__init__.py`
- Create: `backend/runpod/handler.py`
- Test: `tests/test_runpod_handler.py`

**Interfaces:**
- Produce `handle(event: dict) -> dict` accepting `{"input": {"job_id": str, "worker_class": "model-lab"}}`.
- Produce `start_serverless()` that calls `runpod.serverless.start({"handler": handle})` only when invoked as `__main__`.

- [ ] Write failing tests for valid input, missing input, invalid UUID, and unsupported worker class.
- [ ] Run `pytest tests/test_runpod_handler.py -q`; expect failure because the module is absent.
- [ ] Implement validation, sanitized status responses, environment readiness checks, and one targeted `WorkerRunner.run_job` invocation.
- [ ] Ensure the module can be imported without starting the RunPod loop; add `runpod` as an optional runtime dependency only in the worker image.
- [ ] Run the focused handler tests; expect all pass.
- [ ] Commit: `git add backend/runpod tests/test_runpod_handler.py && git commit -m "feat: add RunPod serverless handler"`.

### Task 3: Server-side RunPod dispatcher

**Files:**
- Create: `backend/runpod/dispatcher.py`
- Modify: `backend/environment_policy.py`
- Modify: `.env.example`
- Test: `tests/test_runpod_dispatcher.py`

**Interfaces:**
- Produce `RunPodDispatcher.submit(job_id: str, worker_class: str = "model-lab") -> DispatchResult`.
- Read `RUNPOD_ENDPOINT_ID`, `RUNPOD_API_KEY`, `RUNPOD_DISPATCH_TIMEOUT_SECONDS`, and `RUNPOD_DISPATCH_RETRIES` from environment.

- [ ] Write failing tests for disabled configuration, successful `/run` request, timeout retry, and secret-redacted logs.
- [ ] Run `pytest tests/test_runpod_dispatcher.py -q`; expect failure because the dispatcher is absent.
- [ ] Implement a small `requests` client with bounded timeout/retry, no secret in exception text, and no media payload in the request.
- [ ] Add environment policy validation that accepts empty RunPod settings but rejects a partial configuration in production mode.
- [ ] Run dispatcher and environment-policy tests; expect all pass.
- [ ] Commit: `git add backend/runpod/dispatcher.py backend/environment_policy.py .env.example tests/test_runpod_dispatcher.py && git commit -m "feat: dispatch GPU jobs to RunPod"`.

### Task 4: Dispatch from job creation without blocking HTTP

**Files:**
- Modify: `backend/api/routes_process.py`
- Test: `tests/test_process_runpod_dispatch.py`

**Interfaces:**
- Consume `RunPodDispatcher.submit` from Task 3.
- Produce an asynchronous dispatch after a persisted cloud GPU job, with the HTTP response still returning the existing job contract.

- [ ] Write a failing test proving cloud GPU submission schedules dispatch and returns `job_id` without waiting for GPU completion.
- [ ] Run `pytest tests/test_process_runpod_dispatch.py -q`; expect failure because no dispatcher hook exists.
- [ ] Implement a bounded background task with sanitized warning logs; leave the job pending on dispatch failure.
- [ ] Add a disabled-config test proving existing local/CPU behavior is unchanged.
- [ ] Run route tests and the existing process API suite; expect all pass.
- [ ] Commit: `git add backend/api/routes_process.py tests/test_process_runpod_dispatch.py && git commit -m "feat: trigger RunPod jobs from process API"`.

### Task 5: GPU worker image and RunPod build contract

**Files:**
- Create: `Dockerfile.runpod`
- Create: `deploy/runpod-entrypoint.sh`
- Modify: `requirements.txt` or add `requirements-runpod.txt`
- Test: `tests/test_runpod_image_contract.py`

**Interfaces:**
- Image command runs `python -m backend.runpod.handler`.
- Runtime provides CUDA, Python 3.12, the pinned application dependencies, `runpod`, and no web port.

- [ ] Write failing contract tests asserting the Dockerfile uses an NVIDIA CUDA base, copies backend/packaging, installs the handler dependency, and sets the handler command.
- [ ] Run `pytest tests/test_runpod_image_contract.py -q`; expect failure because `Dockerfile.runpod` is absent.
- [ ] Implement the smallest worker image that keeps models/cache under `/data`, runs non-root, and accepts secrets only from environment variables.
- [ ] Build the image locally with `docker build -f Dockerfile.runpod .` when a CUDA-capable builder is available; otherwise run syntax and contract checks and record the limitation.
- [ ] Commit: `git add Dockerfile.runpod deploy/runpod-entrypoint.sh requirements-runpod.txt tests/test_runpod_image_contract.py && git commit -m "build: add RunPod GPU worker image"`.

### Task 6: Deployment documentation and canary verification

**Files:**
- Modify: `docs/superpowers/plans/2026-10-04-contabo-runpod-deployment.md`
- Create: `docs/deployment/RUNPOD_SERVERLESS.md`
- Test: `tests/test_runpod_documentation.py`

- [ ] Write failing documentation checks for required env names, max-workers=1, scale-to-zero, and rollback instructions.
- [ ] Run `pytest tests/test_runpod_documentation.py -q`; expect failure because the deployment guide is absent.
- [ ] Document GitHub/custom-image connection, endpoint settings, secret injection, Contabo env changes, canary test, cost measurement, and rollback.
- [ ] Run the full focused suite and `pytest -q`; expect pass.
- [ ] Commit: `git add docs/deployment/RUNPOD_SERVERLESS.md docs/superpowers/plans/2026-10-04-contabo-runpod-deployment.md tests/test_runpod_documentation.py && git commit -m "docs: document Contabo and RunPod deployment"`.

## Handoff

After the tests pass, publish the versioned worker image, configure the RunPod endpoint with min workers 0/max workers 1, add server-side secrets on Contabo, and run one disposable GPU canary before routing production GPU jobs.
