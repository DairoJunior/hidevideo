# Contabo + RunPod Dispatch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Connect Contabo cloud routing to the existing RunPod GPU endpoint through the signed bridge.

**Architecture:** The Contabo API owns jobs and storage. It submits a signed RunPod request for cloud routes; the handler transfers media through the bridge and writes completion back to the Contabo job record. CPU/local execution remains unchanged.

**Tech Stack:** FastAPI, SQLAlchemy/PostgreSQL, requests, RunPod Serverless, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-10-08-contabo-runpod-dispatch-design.md`

## Global Constraints

- Never place passwords, private keys, RunPod API keys, or Cloudflare tokens in Git or chat.
- A cloud request must never silently fall back to local execution.
- The dispatcher must derive the worker class from the selected module.
- Keep the bridge token HMAC-scoped to one job and one worker class.

## Review Focus

- Missing RunPod settings: request fails closed without starting a local pipeline.
- RunPod HTTP timeout or malformed response: job is marked failed once and exposes a retryable error.
- Worker-class mapping: HV2/HV7 use `gpu-video`; model modules use `model-lab`.
- Compose propagation: secret values remain private while the web container receives the names.
- Existing local execution: local/CPU tests and route selection remain unchanged.

### Task 1: Dispatcher and bridge contracts

**Files:**
- Create: `backend/runpod/bridge.py`
- Create: `backend/runpod/dispatcher.py`
- Test: `tests/test_runpod_dispatcher.py`

- [ ] Write failing tests for claim verification, worker-class mapping, disabled/misconfigured dispatch, successful submission, timeout failure, and malformed response.
- [ ] Run `venv/bin/pytest -q tests/test_runpod_dispatcher.py` and confirm the expected failures.
- [ ] Implement the minimal dispatcher with bounded retries, stable error codes, HMAC claim generation, and no secret logging.
- [ ] Re-run the focused tests, then the full Python suite.

### Task 2: Process-route integration

**Files:**
- Modify: `backend/api/routes_process.py`
- Modify: `backend/config.py` only if a new bounded setting is needed
- Test: `tests/test_runpod_process_integration.py`

- [ ] Write failing tests that exercise cloud HV2/HV7/model routing and assert one dispatcher submission with the correct worker class.
- [ ] Implement dispatch after job creation and before local executor submission; mark failed and return HTTP 503 on dispatch failure.
- [ ] Preserve local behavior and existing response shape, adding only a RunPod request ID/reason when cloud dispatch succeeds.
- [ ] Run focused and full suites.

### Task 3: Production worker image and Compose contract

**Files:**
- Create: `Dockerfile.runpod`
- Create: `requirements-runpod.txt`
- Create: `deploy/runpod-entrypoint.sh`
- Modify: `docker-compose.yml`
- Test: `tests/test_runpod_container_contract.py`

- [ ] Add a CUDA runtime image that installs FFmpeg, Python dependencies, the backend, and the bridge handler.
- [ ] Add Compose environment pass-through for `RUNPOD_ENDPOINT_ID`, `RUNPOD_API_KEY`, `RUNPOD_BRIDGE_URL`, and `RUNPOD_BRIDGE_SIGNING_SECRET`, with empty defaults so local Compose remains valid.
- [ ] Add tests asserting the image/entrypoint and Compose names without any secret values.
- [ ] Run Docker config validation and focused tests.

### Task 4: Contabo deployment and canary

**Files:**
- Server-only `/opt/hidevideo/.env` and Compose state; no secret values committed.

- [ ] Copy the reviewed revision to a release directory on the VDS and preserve the current image as rollback.
- [ ] Render `docker compose config` with secret values redacted and verify no PostgreSQL host port is published.
- [ ] Build/restart only the web service, verify `/health/live` and `/health/ready`, and confirm the container sees the dispatcher endpoint ID without printing the API key.
- [ ] Submit one authorized HV2 or HV7 canary through the public application and verify RunPod request, bridge completion, result metadata, and download.
- [ ] If the canary fails, stop the new web container and restore the prior image; do not alter billing or endpoint scaling.
