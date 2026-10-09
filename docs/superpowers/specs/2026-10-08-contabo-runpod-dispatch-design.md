# Contabo + RunPod Dispatch Design

## Goal

Make the Contabo web application dispatch cloud-routed jobs to the existing RunPod Serverless endpoint, while preserving the PostgreSQL-backed job record, signed bridge transfer, and CPU fallback path.

## Current problem

The Contabo deployment has `RUNPOD_ENDPOINT_ID`, `RUNPOD_API_KEY`, and bridge settings in its private `.env`, and the RunPod endpoint reports healthy workers. The web container does not receive those variables, and the current process route only queues cloud jobs; no request is sent to RunPod. A job can therefore remain pending until it expires.

## Design

1. Add a small `RunPodDispatcher` integration to the process route. When the resolved route is `cloud`, create the PostgreSQL job first, submit a signed request containing the job ID and capability-scoped worker class, and return the RunPod request ID. If dispatch is disabled or fails, mark the job failed with a stable operational error and return HTTP 503; never silently execute a cloud request locally.
2. Keep the Contabo bridge as the data path. The RunPod handler authenticates with the HMAC claim, downloads the source from the bridge, executes the existing pipeline, uploads the output to the bridge, and lets the Contabo API persist terminal state and result metadata. No database or R2 credentials are injected into RunPod for the bridge mode.
3. Make the worker class explicit: `gpu-video` for HV2/HV7, `model-lab` for model modules. The dispatcher derives the class from the module instead of trusting a client-provided value.
4. Pass only non-secret configuration names through Docker Compose; values remain in `/opt/hidevideo/.env` on the VDS. RunPod endpoint secrets remain in its private configuration.
5. Preserve current CPU/local execution behavior and existing queue semantics. Add retry/backoff only inside the dispatcher request; a failed submission is terminal for that job so the user receives a visible retryable error rather than duplicate processing.

## Acceptance criteria

- A cloud-routed HV2/HV7 request submits exactly one RunPod request with `gpu-video`.
- A cloud-routed model module submits `model-lab`.
- Missing or invalid dispatcher configuration fails closed with a stable error and does not start local processing.
- The bridge claim contains only job ID, worker class, expiry, and HMAC; no secret values are logged or returned.
- The web Compose service receives the `RUNPOD_*` variables without committing their values.
- Existing CPU/local tests remain green.
- A production canary reaches a RunPod worker and returns a completed result with worker/encoder metadata.
