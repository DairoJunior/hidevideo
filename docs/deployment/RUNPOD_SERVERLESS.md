# RunPod Serverless GPU deployment

This deployment keeps Contabo as the durable control plane and private storage
boundary. Contabo creates the job in PostgreSQL and stores media in private R2;
RunPod receives only a job ID and worker class, then claims that job and writes
the result back to R2. No media bytes or provider secrets are sent in the
dispatch request.

## 1. Build the worker

Use the repository `DairoJunior/hidevideo`, branch `main`, and set the RunPod
Dockerfile field to `Dockerfile.runpod` (not the web `Dockerfile`). The image
entrypoint is `python -m backend.runpod.handler`; it does not expose a web port.

The endpoint must be configured with **min workers: 0**, **max workers: 1**,
and scale-to-zero enabled. Keep the first rollout at one worker so duplicate
dispatches and cost are easy to observe. Set a conservative execution timeout
that exceeds the expected video canary duration.

## 2. Endpoint secrets and variables

Add these as RunPod endpoint secrets or environment variables. Never commit
their values:

`DATABASE_URL`, `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`,
`R2_SECRET_ACCESS_KEY`, `HIDEVIDEO_WORKER_ID=runpod-serverless-01`, and
`HIDEVIDEO_WORKER_WORKSPACE=/data/work`.

On Contabo, add these to the web service environment (or its protected `.env`):

```text
RUNPOD_ENDPOINT_ID=<the endpoint id>
RUNPOD_API_KEY=<the RunPod API key>
RUNPOD_DISPATCH_TIMEOUT_SECONDS=10
RUNPOD_DISPATCH_RETRIES=2
HIDEVIDEO_DISTRIBUTED_WORKERS=1
```

Restart only the web service after changing the environment. A pair of empty
RunPod values disables dispatch safely; a partial pair is rejected at startup.

## 3. Canary

1. Confirm the Contabo health endpoints and Cloudflare connector are healthy.
2. Upload a short disposable video and submit one GPU-capable module with the
   cloud route.
3. Confirm the API returns a `job_id` immediately, the RunPod request has one
   active worker, and the job transitions from pending to processing to done.
4. Confirm the output is downloadable from the app and that RunPod scales back
   to zero. Check the RunPod usage page and record duration/cost.
5. If the canary fails, inspect the sanitized Contabo logs and RunPod worker
   logs; do not paste API keys into tickets or chat.

## 4. Rollback

For an immediate rollback, clear both `RUNPOD_ENDPOINT_ID` and
`RUNPOD_API_KEY` on Contabo and restart the web service. Jobs remain durable and
pending; the existing CPU/local worker path can process them. If the web service
must remain online while investigating, set the endpoint to zero workers and
disable new cloud submissions at the application policy layer. Re-enable the
endpoint only after a fresh canary succeeds.

## 5. Cost and operations

Keep max workers at 1 until measured latency and cost are acceptable. The
scale-to-zero setting means idle time is not billed as an active GPU worker;
request time, image/model startup, and storage/network charges still need to be
tracked. Rotate the RunPod API key if it is ever exposed and update only the
protected Contabo/RunPod secret stores.
