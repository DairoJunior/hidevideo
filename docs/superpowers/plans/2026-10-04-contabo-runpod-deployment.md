# Contabo + RunPod Serverless rollout plan

## Completed implementation

- Contabo remains the authenticated web/API and PostgreSQL/R2 control plane.
- RunPod receives targeted job IDs through the server-side dispatcher.
- The handler uses the existing lease-aware worker runner and returns only
  sanitized status.
- A missing RunPod configuration leaves the existing CPU/local path available.

## Rollout

1. Build and publish `Dockerfile.runpod` from the protected `main` branch.
2. Configure the endpoint with min workers 0, max workers 1, scale-to-zero, and
   only the documented database/R2 secrets.
3. Add the two RunPod settings to protected Contabo environment variables and
   restart the web service.
4. Run the disposable canary described in `docs/deployment/RUNPOD_SERVERLESS.md`.
5. Measure duration and cost before increasing concurrency.

## Rollback

Clear both RunPod settings on Contabo and restart the web service. The durable
queue remains intact and the existing CPU/local worker path can drain pending
jobs while the endpoint is disabled.
