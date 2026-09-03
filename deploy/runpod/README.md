# Runpod — worker tier

Runpod Serverless runs six queue endpoints from three private GHCR images. R2
is the source of truth for media and model artifacts; Runpod network volumes
are disposable model caches.

## One-time setup

1. Add billing in the [Runpod console](https://www.runpod.io/console/user/billing).
2. In [Container Registry Auth](https://www.runpod.io/console/user/settings),
   add credentials that can pull private packages from `ghcr.io/dairojunior`.
   A fine-grained GitHub token needs read access to Packages only.
3. Create three 20 GB network volumes in `US-GA-2`:
   `hidevideo-models-cpu`, `hidevideo-models-cuda`, and
   `hidevideo-models-whisper`. Mount the matching volume at `/runpod-volume`.
4. Create six templates and six Serverless endpoints using the limits in
   `deployments.py`. The templates reuse three image profiles but carry a
   different target value. Select compatible GPU fallbacks in the listed order.
   Minimum workers must remain zero.
5. Put these runtime variables on every template: `R2_ENDPOINT_URL`,
   `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`,
   `HIDEVIDEO_API_BASE_URL`, `HIDEVIDEO_INTERNAL_API_TOKEN`, and
   `HIDEVIDEO_MODEL_RELEASE`. Never add a database credential.
   Each endpoint's template must also set `HIDEVIDEO_WORKER_TARGET` to its
   manifest target (`cpu`, `cuda`, `whisper`, `validate`, `media-cpu`, or
   `media-cuda`). Templates shared by endpoints with different targets must be
   cloned, because this value controls request routing inside the container.
6. Create a Runpod API key that can update templates and endpoints.

The endpoint URL stored in Fly is `https://api.runpod.ai/v2/<endpoint-id>/run`.
Use the same Runpod API key as `HIDEVIDEO_WORKER_API_TOKEN`, or create a
separate invocation key when the account supports narrower permissions.

## GitHub production secrets

- `RUNPOD_DEPLOY_API_KEY`: key used only by the deployment workflow.
- `RUNPOD_DEPLOYMENT_IDS`: JSON keyed by the six targets, for example:

```json
{
  "cpu":{"template_id":"...","endpoint_id":"..."},
  "cuda":{"template_id":"...","endpoint_id":"..."},
  "whisper":{"template_id":"...","endpoint_id":"..."},
  "validate":{"template_id":"...","endpoint_id":"..."},
  "media-cpu":{"template_id":"...","endpoint_id":"..."},
  "media-cuda":{"template_id":"...","endpoint_id":"..."}
}
```

Keep the GHCR pull token in Runpod, not GitHub Actions. Keep runtime R2 and
callback secrets in Runpod, not `RUNPOD_DEPLOYMENT_IDS`.

## Deploy

Production deployment happens only from a signed annotated `deploy-*` tag on a
commit already in `master`:

```sh
git switch master
git pull --ff-only origin master
git tag -s deploy-2026-09-02.1 -m "Deploy 2026-09-02.1"
git push origin deploy-2026-09-02.1
```

The workflow verifies the signature through GitHub, runs migrations, publishes
immutable SHA-tagged images, updates Runpod, deploys Fly, then checks readiness.
To inspect the deployment payload without changing Runpod:

```sh
RUNPOD_DEPLOYMENT_IDS='...' python deploy/runpod/deploy.py --sha <git-sha>
```

## Smoke test and rollback

Submit a small valid upload through the public application. In Runpod, verify
the request moves from queue to running and that the callback completes the job.
Confirm Fly `/health/ready` reports `ready: true` and worker model readiness.

For rollback, create a new signed deploy tag at the previous good commit. This
re-runs the complete ordered rollout and gives an auditable release event; do
not edit endpoint images by hand except to contain an incident.

Runpod references: [Serverless endpoints](https://docs.runpod.io/serverless/endpoints),
[send requests](https://docs.runpod.io/serverless/endpoints/send-requests),
[network volumes](https://docs.runpod.io/storage/network-volumes), and
[private registries](https://docs.runpod.io/serverless/workers/deploy/private-registries).
