# RunPod Serverless GPU Worker Design

**Status:** Proposed
**Date:** 2026-10-04

## Goal

Keep the Contabo deployment as the public control plane (web UI, authentication,
PostgreSQL and Cloudflare Tunnel) while routing GPU-capable jobs to one RunPod
Serverless worker that scales to zero when idle. CPU/local execution remains the
fallback when the RunPod integration is unavailable.

## Constraints

- RunPod receives no database or object-store credentials through the browser.
- The worker uses the existing PostgreSQL job leases and private R2 objects.
- A job is claimed by exactly one worker and remains recoverable if the endpoint
  fails before claiming or after a lease expires.
- The first deployment uses one worker maximum and an explicit spend limit.
- Secrets (`RUNPOD_API_KEY`, database URL, R2 keys) stay in server-side env files.

## Proposed flow

1. `/api/process` creates a pending job in PostgreSQL as it does today.
2. When the selected route is `cloud` and a RunPod endpoint is configured, the
   Contabo dispatcher submits a non-blocking RunPod `/run` request with the job
   UUID and worker class `model-lab`.
3. The RunPod handler receives that request, validates the input contract, and
   invokes the existing `WorkerRunner` for that specific job. The runner keeps
   the current lease, R2 download/upload, heartbeat, completion and cleanup
   behavior.
4. If dispatch fails, the job remains pending and a bounded dispatcher retry can
   submit it again. If a worker dies after claiming, the existing lease expiry
   path requeues it.
5. The handler returns a small status payload; media never passes through the
   RunPod HTTP response.

## Code shape

- `backend/workers/runner.py`: expose a single-job entry point that accepts an
  optional job ID while preserving the current polling worker behavior.
- `backend/runpod/handler.py`: RunPod Serverless bootstrap plus input validation,
  environment checks, one-job execution, and sanitized result status.
- `backend/runpod/dispatcher.py`: server-side RunPod API client with timeout,
  bounded retries, endpoint/API-key validation and no secret logging.
- `backend/api/routes_process.py`: enqueue a dispatch after a cloud job is
  persisted; never block the request on GPU execution.
- `docker-compose.yml` / `.env.example`: server-only RunPod configuration names
  and worker image entrypoint documentation; no secret values.
- `Dockerfile.runpod`: CUDA-compatible worker image with the handler entrypoint,
  application code, model manifest and runtime dependencies.

## RunPod endpoint settings

- Source: the versioned custom Docker image (or GitHub build after the image
  contract passes locally), never a random Hub template.
- Minimum workers: `0`; maximum workers: `1` initially.
- One GPU per worker; choose the lowest-cost GPU with enough VRAM for the
  model-lab manifest after the smoke test.
- Request timeout must exceed the maximum expected video job duration.
- Model/cache data uses a persistent RunPod volume when available to reduce cold
  start downloads; the worker workspace remains ephemeral.

## Failure and fallback behavior

- Missing RunPod configuration leaves the current CPU/local path unchanged.
- RunPod HTTP errors are logged as sanitized codes and do not expose API keys.
- A dispatch timeout does not mark a job failed; the job stays pending for retry.
- Lease expiry requeues a job through the existing PostgreSQL recovery path.
- The public Cloudflare route is never changed by worker failures.

## Verification

- Unit tests for handler input validation and dispatcher redaction/retry.
- Runner tests proving the job-ID path claims only the requested pending job and
  cannot complete a job owned by another worker.
- Local smoke container with a fake RunPod client and a representative media job.
- One real RunPod canary job, then a scale-to-zero observation and a second job
  to measure cold-start, GPU time and total cost.
