# HideVideo owner action checklist

Date: 30 August 2026  
Source: `docs/project-plan-review-2026-08-30.html`

This is the work that still needs the repository owner's accounts, credentials,
decisions, or production approval. It starts after the two edge-auth P1 fixes
have passed review. Do the sections in order; do not treat a
successful deploy as production validation.

Guided provider setup: [`docs/provider-runbooks.html`](provider-runbooks.html),
with focused HTML pages for [Supabase](runbook-supabase.html),
[Cloudflare/R2](runbook-cloudflare.html), and [Runpod](runbook-runpod.html).

## Release scope already decided

- The first release includes all seven processing modules through the new SPA,
  Go control plane, Cloudflare edge, R2, Supabase, and Runpod.
- Desktop pairing is excluded. Keep `HIDEVIDEO_DESKTOP_PAIRING=0`.
- Hubla billing cutover is excluded. Keep `HIDEVIDEO_BILLING_SHADOW=1` and
  `PYTHON_ORIGIN` empty.
- `/internal/*` remains protected only by `HIDEVIDEO_INTERNAL_API_TOKEN` on the
  public Fly hostname. Moving it to private networking is a later design task.

## 1. Land the repository work

- [ ] Review the committed edge-auth changes and push the rebuild branch.
- [ ] Confirm CI passes, including the 51-case Playwright suite.
- [ ] Merge or otherwise resolve PR #15 into `master`. Do not leave the
  deployment and architecture rebuild only on a branch that is more than 100
  commits ahead of `master`. Keep feature work on `main` separate.
- [ ] Clear the routine dependency-update pull requests.
- [ ] Treat the Python 3.12 → 3.14 and `websockets` 15 → 17 updates as major
  upgrades. Run the local acceptance suite for each before merging it.

Local acceptance command:

```sh
make dev
python3 scripts/local_acceptance.py
```

Expected result: seven of seven modules pass, exports download successfully,
progress reaches a terminal state, and a non-admin response contains no model
labels.

## 2. Prepare accounts and credentials

- [ ] Install and authenticate `flyctl`, `wrangler`, `gh`, and the
  Supabase tooling you intend to use.
- [ ] Create or select a Supabase project in `sa-east-1` using the
  [Supabase HTML runbook](runbook-supabase.html).
- [ ] Create the production R2 bucket and API credentials using the
  [Cloudflare HTML runbook](runbook-cloudflare.html).
- [ ] Create or select a Runpod account, billing, and API key using the
  [Runpod HTML runbook](runbook-runpod.html).
- [ ] Create the Fly app without deploying it:

```sh
fly apps create hidevideo-api
```

- [ ] Confirm the Cloudflare zone for `hidevideo.pro` is active.
- [ ] Enable Cloudflare WebSockets for the zone.

Never paste secret values into this document, an issue, CI output, or a commit.
Store them in the provider secret stores and your password manager.

## 3. Build the secret inventory

Create the following values before deploying. Values shown as “same value” must
match exactly across providers.

| Value | Where it must be set | Source or rule |
| --- | --- | --- |
| `DATABASE_URL` | Fly; GitHub as `MIGRATION_DATABASE_URL` | Supabase session pooler, port 5432, SSL enabled |
| `AUTH_SECRET_KEY` | Fly | Copy the existing deployment value; a new value logs everyone out |
| `TOTP_ENCRYPTION_KEY` | Fly | Copy the existing deployment value; a wrong value locks out 2FA users |
| `HIDEVIDEO_INTERNAL_API_TOKEN` | Fly and Runpod | Generate a new long random value; exactly the same on both |
| `EDGE_AUTH_TOKEN` | Cloudflare Worker | Generate a new long random value |
| `HIDEVIDEO_EDGE_AUTH_TOKEN` | Fly | Exactly the same value as `EDGE_AUTH_TOKEN` |
| `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | Fly and Runpod | Same bucket credentials on both tiers |
| `HIDEVIDEO_API_BASE_URL` | Runpod | `https://hidevideo-api.fly.dev`, not the Cloudflare hostname |
| `RUNPOD_DEPLOY_API_KEY` | GitHub | Runpod API key used by the deployment workflow |
| `RUNPOD_DEPLOYMENT_IDS` | GitHub | Template and endpoint ID JSON described in the Runpod runbook |
| `HIDEVIDEO_WORKER_API_TOKEN` | Fly | Runpod key used only to invoke endpoints |
| Six `HIDEVIDEO_WORKER_URL_*` values | Fly | `https://api.runpod.ai/v2/<endpoint-id>/run` URLs |
| `FLY_API_TOKEN` | GitHub production environment | Fly deployment token |
| `CLOUDFLARE_API_TOKEN` | GitHub production environment | Workers Scripts and Workers Routes edit access |
| `CLOUDFLARE_ACCOUNT_ID` | GitHub production environment | Account that owns the Worker and R2 bucket |

Required GitHub `production` environment secrets:

- [ ] `MIGRATION_DATABASE_URL`
- [ ] `RUNPOD_DEPLOY_API_KEY`
- [ ] `FLY_API_TOKEN`
- [ ] `CLOUDFLARE_API_TOKEN`
- [ ] `CLOUDFLARE_ACCOUNT_ID`

Important ordering rule: set the Cloudflare `EDGE_AUTH_TOKEN` before setting
Fly's `HIDEVIDEO_EDGE_AUTH_TOKEN`. Reversing the order makes every public API
request return 403 until the Worker secret is present.

## 4. Provision the stateful services

- [ ] Apply `deploy/r2-cors-production.json` to the R2 bucket.
- [ ] Verify the R2 token has object read/write access only to the intended
  bucket.
- [ ] Back up the database before the first migration.
- [ ] Record the backup identifier and restoration procedure.
- [ ] Apply Alembic migrations through revision `0011` before deploying code.
- [ ] Confirm the database revision and keep migrations additive; do not plan a
  schema rollback as the application rollback mechanism.

Follow the detailed DSN and migration rules in `deploy/fly/README.md`.

## 5. Deploy staging in the required order

Deploy from one immutable commit and record its full SHA.

1. [ ] Migrate Supabase.
2. [ ] Create the three GHCR images, templates, network volumes, and six
   Runpod endpoints using `deploy/runpod/README.md`.
3. [ ] Save the six Runpod `/run` endpoint URLs.
4. [ ] Put the matching callback, R2, model-release, and API-base values into
   the Runpod templates.
5. [ ] Set the Cloudflare Worker secret first:

   ```sh
   wrangler secret put EDGE_AUTH_TOKEN --config deploy/cloudflare/wrangler.toml
   ```

6. [ ] Import all Fly secrets in one operation, including the six Runpod endpoint URLs and
   the matching edge token. Use the template in `deploy/fly/README.md`.
7. [ ] Deploy workers and the Go control plane from a signed tag on `master`:

   ```sh
   git tag -s deploy-YYYY-MM-DD.N -m "Production deploy"
   git push origin deploy-YYYY-MM-DD.N
   ```

8. [ ] Build and publish the edge last, following
   `deploy/cloudflare/README.md`.
9. [ ] Record the Supabase region and plan, R2 location, Fly region and machine,
   all six Runpod endpoint versions, Worker deployment ID, model release, and
   commit SHA.

The tag-triggered `.github/workflows/deploy.yml` always migrates, publishes all
three immutable worker images, updates all six endpoints, and then deploys Fly.
It rejects unsigned tags and commits that are not already in `master`.

## 6. Run deployment smoke checks

```sh
# Fly is ready and direct API access is refused.
curl -s https://hidevideo-api.fly.dev/health/ready
curl -s -o /dev/null -w '%{http_code}\n' \
  https://hidevideo-api.fly.dev/api/config-schema

# The public edge serves the SPA and API but not worker callbacks.
curl -sI https://hidevideo.pro/ | head -1
curl -s -o /dev/null -w '%{http_code}\n' \
  https://hidevideo.pro/api/config-schema
curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  https://hidevideo.pro/internal/workers/probe/models
```

Expected results:

- [ ] Fly readiness contains `"ready":true`.
- [ ] Fly readiness contains `"direct_r2_upload":true`.
- [ ] Fly readiness contains `"desktop_pairing":false`.
- [ ] Direct Fly `/api/config-schema` returns 403.
- [ ] Public `/` returns 200.
- [ ] Public `/api/config-schema` returns 401 while signed out.
- [ ] Public `/internal/workers/...` returns 404.
- [ ] Fly logs list all six dispatch targets: `cpu`, `cuda`, `whisper`,
  `validate`, `media-cpu`, and `media-cuda`.

Stop here and repair any mismatch. Do not continue acceptance testing against a
partially configured deployment.

## 7. Run staging acceptance

Use small, known media first, then representative and maximum-size samples.
Record input hashes so the results can be reproduced.

- [ ] Process one successful job for each of the seven modules.
- [ ] Exercise direct multipart upload to R2, including completion and cleanup.
- [ ] Confirm upload validation workers accept valid media and reject invalid or
  mismatched media.
- [ ] Confirm SSE progress moves and recovers after reconnecting.
- [ ] Confirm WebSocket progress moves and recovers after reconnecting.
- [ ] Exercise compress, rescale, and reference-face media tasks.
- [ ] Follow a presigned export redirect and download the expected bytes.
- [ ] Confirm a non-admin sees masked model labels.
- [ ] Confirm an admin sees the expected model information.
- [ ] Confirm a callback with no token is denied.
- [ ] Confirm a callback with a wrong token is denied.
- [ ] Confirm direct access through the Fly hostname to `/api/*` remains 403.
- [ ] Confirm desktop pairing and Hubla paths remain intentionally unavailable
  for this release.

## 8. Prove resilience, capacity, and cost

- [ ] Kill a worker during a job and confirm reconciliation re-dispatches it.
- [ ] Send duplicate progress and completion callbacks and confirm they are
  idempotent.
- [ ] Measure cold-start time for each Runpod pool.
- [ ] Run `scripts/load_test_30_users.py` against staging after adapting its
  target and credentials safely.
- [ ] Test large uploads and long media near the supported limits.
- [ ] Record GPU-seconds, CPU-seconds, retries, result size, and estimated cost
  per module.
- [ ] Confirm Supabase connection use stays inside the selected plan's budget.
- [ ] Confirm R2 request and storage costs are acceptable for the tested media.

Define launch thresholds before reading the results. At minimum, write down the
maximum acceptable failure rate, queue wait, cold start, end-to-end latency, and
cost per job.

## 9. Write the staging validation record

Create a new dated file under `docs/` based on
`docs/validation-2026-08-29.md`. It must include:

- [ ] Immutable commit SHA and deployment IDs.
- [ ] Provider regions, plans, machine types, and worker hardware.
- [ ] Database revision and model release.
- [ ] Input media hashes and sizes.
- [ ] Results for all seven modules and every acceptance item above.
- [ ] Cold starts, throughput, retries, and per-module cost.
- [ ] Failures, fixes, reruns, and unresolved risks.
- [ ] Explicit exclusions: desktop pairing and Hubla billing.
- [ ] A launch recommendation: go, no-go, or go with named conditions.

## 10. Launch and decommission only after evidence

- [ ] Obtain approval for the validation record.
- [ ] Capture rollback targets for Fly, Runpod, and Cloudflare before launch.
- [ ] Monitor authentication failures, callback denials, stuck jobs, dispatch
  retries, export failures, and provider spend during rollout.
- [ ] Keep the legacy system available until telemetry shows no remaining
  callers for the routes being retired.
- [ ] Decommission only after the observation window is complete and rollback
  is no longer required.

## Completion definition

This checklist is complete only when the staging validation record exists and
supports a launch decision. Creating provider resources or seeing a green
deployment workflow is not, by itself, completion.

Detailed references:

- `docs/deployment.md`
- `docs/deployment-guide.html`
- `deploy/fly/README.md`
- `deploy/runpod/README.md`
- `deploy/cloudflare/README.md`
- `docs/project-plan-review-2026-08-30.html`
