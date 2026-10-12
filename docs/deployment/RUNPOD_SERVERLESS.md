# RunPod Serverless GPU deployment

This deployment keeps Contabo as the durable control plane and private storage
boundary. Contabo creates the job in PostgreSQL and stores media in private R2;
RunPod receives a job ID, worker class, bridge URL and a short-lived credential
scoped to that job. Contabo signs and validates that credential with HMAC. The
worker uses it to fetch metadata/video/MP3 and return the base, variations and
ZIP through `/api/internal/runpod/jobs/{job_id}`. Contabo owns persistence and
storage; the serverless executor does not connect directly to PostgreSQL or R2.
No media bytes or global provider secrets are sent in the dispatch request.

HV2/HV7 cloud jobs are routed as `gpu-video`; model-backed legacy modules use
`model-lab`. The `cpu-video` persistent runner is a separate operational path,
not the serverless bridge handler. Do not apply its database/R2 secret setup to
the RunPod endpoint.

## 1. Build the worker

Use an approved immutable revision of `DairoJunior/hidevideo`, and set the RunPod
Dockerfile field to `Dockerfile.runpod` (not the web `Dockerfile`). The image
entrypoint is `python -m backend.runpod.handler`; it does not expose a web port.

The endpoint must be configured with **min workers: 0**, **max workers: 1**,
and scale-to-zero enabled. Keep the first rollout at one worker so duplicate
dispatches and cost are easy to observe. Set a conservative execution timeout
that exceeds the expected video canary duration. Queue wait, cold start and
execution must also fit within the per-job credential validity. Do not expose
the worker on a public web port.

Build the web and executor images from the same approved source revision:

```sh
docker build --pull -f Dockerfile -t hidevideo-worker:<approved-sha> .
docker build --pull -f Dockerfile.runpod -t <private-registry>/hidevideo-runpod:<approved-sha> .
```

Publish the executor image only after verification, then select its immutable
digest on the endpoint. Confirm the actual Torch CUDA runtime, NVIDIA driver
and FFmpeg/NVENC operation on the target device; an image tag or encoder listing
alone is not a successful GPU canary. Do not assume the base image's CUDA version
is the installed Torch wheel's CUDA runtime.

The image installs the authorized AntelopeV2 detector and recognizer at
`/opt/hidevideo-bundled-models/insightface/antelopev2` during the build, outside
the mountable `/data` tree. `HIDEVIDEO_FACE_VALIDATOR_ROOT` points the optional
validator to that immutable root even when a network volume is mounted. The installer
verifies the official archive and each extracted ONNX file by exact SHA-256 and
size and aborts the build on any mismatch. The validator uses ONNX Runtime
locally and never fetches a model while handling a job.

## 2. Endpoint secrets and variables

The RunPod worker receives its bridge URL and credential in each job input.
Configure only executor paths/device settings as needed:
`HIDEVIDEO_WORKER_WORKSPACE=/data/work`,
`ADVERSARIAL_VIDEO_MODEL_DIR=/data/model_weights`, and
`HIDEVIDEO_DEVICE_INDEX=0`. Ensure these paths are writable/readable by UID 10001
and that any provisioned model volume is mounted at the configured root.
For an explicitly provisioned offline runtime, set `MODEL_OFFLINE_REQUIRED=1`
and `MODEL_MANIFEST_PATH=/app/packaging/model_manifest.json`.

Do not place `DATABASE_URL`, `MIGRATION_DATABASE_URL`, R2 credentials,
`RUNPOD_API_KEY`, or the global `RUNPOD_BRIDGE_SIGNING_SECRET` on the serverless
endpoint. `RUNPOD_BRIDGE_URL` and `RUNPOD_BRIDGE_SIGNING_SECRET` are configured
only on Contabo; the worker forwards the per-job credential, not a signing key.
Never put the per-job credential in browser responses, logs or tickets.

On Contabo, add these to the web service environment (or its protected `.env`):

```text
RUNPOD_ENDPOINT_ID=<the endpoint id>
RUNPOD_API_KEY=<the RunPod API key>
RUNPOD_BRIDGE_URL=https://<the Contabo application origin>
RUNPOD_BRIDGE_SIGNING_SECRET=<a strong private HMAC signing key>
RUNPOD_DISPATCH_TIMEOUT_SECONDS=10
RUNPOD_DISPATCH_RETRIES=2
HIDEVIDEO_DISTRIBUTED_WORKERS=1
```

Configure both bridge values whenever dispatch is enabled. The API key/endpoint
alone is not sufficient for this handler. Restart the web service after changing
its environment; restart/update the endpoint after an executor image change.
Empty dispatch configuration disables submission; do not rely on a partial
configuration being accepted or on an executor having global credentials.

## 3. Migration and model capability gate

Run Alembic on the control plane with the **web image**, not `Dockerfile.runpod`
(the executor image does not include `alembic.ini`). Back up the database and
drain active jobs first. With protected runtime/migration connection settings
and the CA already configured, run `alembic current`, `alembic upgrade 0012`,
then `alembic current`. The expected revision is `0012`; apply it before the new
web and persistent workers publish or consume capability inventory. Restart
matching code afterward. `alembic heads` checks repository history only, not
the deployed database.

Base HV2/HV7 is model-free. Advanced OCR, face and face-ensemble processors remain
**fail-closed until a licensed, verified release is published on the serverless
executor** and its release-bound verification/readiness is integrated and
confirmed. The catalog, frontend selection, another worker's readiness, or
arbitrary files on `/data` do not establish RunPod processor readiness. Do not enable these
options on a serverless-only deployment before that gate is satisfied. A local
presence check is not active-release integrity verification. Optional validators
do not block base jobs. The independent AntelopeV2 validator is installed by the
image, is requested separately by administrators, and records an explicit
`completed`, `skipped`, or `failed` result without changing job completion.

## 4. Canary

1. Confirm the Contabo health endpoints and Cloudflare connector are healthy.
2. Verify `/health/ready` reports revision `0012`. Upload a short disposable
   video plus an owned completed MP3 and submit base HV7 with the cloud route;
   advanced OCR/face options stay off until the executor gate above is satisfied.
3. Confirm the API returns a `job_id` immediately, the RunPod request has one
   active worker, and the job transitions from pending to processing to done.
4. Confirm `gpu-video`, a downloadable/reproducible base and visual variation/ZIP,
   AAC 5.1/LFE, and actual encoder diagnostics. Confirm the signed bridge transfer
   completes without providing database/R2/global HMAC secrets to RunPod.
5. Confirm scale-to-zero and repeat after a cold start. Record duration/cost and
   verify credential validity covers the complete canary.
6. If the canary fails, inspect the sanitized Contabo logs and RunPod worker
   logs; do not paste API keys into tickets or chat.

## 5. Rollback

For an immediate rollback, clear both `RUNPOD_ENDPOINT_ID` and
`RUNPOD_API_KEY` on Contabo and restart the web service. Jobs remain durable and
pending; only an explicitly available compatible CPU/local worker with the
required artifacts/readiness can process them. This is not an automatic promise
of fallback for every module. If the web service
must remain online while investigating, set the endpoint to zero workers and
disable new cloud submissions at the application policy layer. Re-enable the
endpoint only after a fresh canary succeeds. Preserve prior image digests and
coordinate any schema rollback with the expected application revision; do not
automatically downgrade `0012` while new workers are running.

## 6. Cost and operations

Keep max workers at 1 until measured latency and cost are acceptable. The
scale-to-zero setting is not a guarantee of zero overall cost: request time,
image/model startup, and storage/network charges still need to be tracked.
Rotate exposed provider/signing keys only in their protected Contabo stores;
changing the signing key invalidates outstanding per-job credentials, so plan
for in-flight work. No canary guarantees an external platform outcome.
