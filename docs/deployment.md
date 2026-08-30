# Deploying HideVideo

Three tiers, three platforms, three runbooks — and this file is the seam between
them. It holds the order they have to be brought up in, the values that have to
agree across them, and how to tell whether a deployment worked. It deliberately
does not repeat what each tier's own runbook says:

- **`deploy/fly/README.md`** — the Go control plane. The DSN, the secrets table,
  the readiness gate, migrations.
- **`deploy/beam/README.md`** — the six workers. Secrets, volumes, weights,
  retries, cost per second.
- **`deploy/cloudflare/README.md`** — the public edge. The route list, why a
  Worker, what stays Python.

`docs/deployment-guide.html` is this file drawn: the same order as a numbered
walkthrough, the credential topology as a figure, and the matched values as
paired chips with the failure under each. Open it in a browser when bringing the
system up for the first time; read this one when you need the authority.

For the mechanisms rather than the procedure — where the queue lives, who may
write job state, what the browser reaches directly — read
`docs/architecture/phase0-queue-and-dispatch.html` in a browser.

**Nothing here has been run.** No account, no app, no deployment exists for this
repository yet. Every command comes from the platforms' own documentation and,
where noted, from the SDKs and CLIs installed locally — not from a terminal that
executed it against production. The one exception is `.github/workflows/ci.yml`,
which runs on every push and is green.

## The system, once deployed

| Tier | Where | Holds | Does not have |
| --- | --- | --- | --- |
| SPA | Cloudflare Worker, asset layer | nothing | any credential; it is static files |
| Edge | the same Worker, `run_worker_first` | nothing | any route it does not name — see its runbook |
| Control plane | Fly, one machine, `gru` | the database and bucket credentials, the worker token | a durable disk; uploads never touch it |
| Workers | Beam, six deployments, scale-to-zero | the bucket credentials and the callback token | **any database credential at all** |
| Database | Supabase, `sa-east-1` | the ledger | — |
| Bucket | Cloudflare R2 | every byte of media | — |

Two properties of that table are the design rather than an accident. The workers
hold no database credential, so a scale-to-zero pool cannot stampede Supabase's
connection budget and a compromised worker cannot write job state. And the
control plane has no disk, because uploads go browser-to-bucket and downloads
are a redirect — which is what lets it be one small always-on machine.

The FastAPI monolith is still deployed and still answers what the edge sends it:
the legacy pages, the chunked-upload routes only they use, the Hubla webhook, and
desktop pairing while its flag is `0`. It is not in the table because the
rebuild's target state does not include it, and because nothing in this
repository records where it runs — see "What is not automated".

## The order, and why it is that order

Each tier needs the one before it to exist. Doing it in a different order does
not fail loudly; it produces a system that looks deployed and does not work.

**1. Create the accounts, and the Fly app without deploying it.**

```sh
fly apps create hidevideo-api        # must match `app` in fly.toml
```

This is first because of a dependency that looks circular and is not: the
workers need `HIDEVIDEO_API_BASE_URL` — the Fly hostname — and the control plane
needs the six Beam invoke URLs. The hostname is decided by `fly apps create`,
long before anything is deployed to it, so the loop opens here.

**2. Bring up the data tier.** The Supabase project and the R2 bucket, plus the
bucket's CORS (`deploy/r2-cors-production.json`). Everything above them reads or
writes them, and both are the only tiers with state worth protecting.

**3. Migrate to head, before any binary that expects the new schema.** Both
stacks fail closed on a revision they do not accept, and the gate asks for "at
least" — so migrate first, always, and keep migrations additive. The rules are
in `deploy/fly/README.md` under "Migrations are additive"; the reason they are
rules is in the same file's rollback section.

**4. Deploy the workers.** `deploy/beam/deploy.sh`, from the repository root.
Before the control plane, because the control plane is the thing that dispatches:
a new binary in front of the previous worker build is a window where jobs run
against code nobody meant to ship. The script prints the `fly secrets` line for
the six URLs it produced.

**5. Deploy the control plane.** With the worker URLs in hand, `flyctl deploy
./go --config ../fly.toml`. It refuses to boot if a `HIDEVIDEO_BEAM_URL_*` is
set without `HIDEVIDEO_BEAM_TOKEN`, and it refuses to serve on a schema it does
not accept — both deliberate, both louder than the alternative.

**6. Publish the edge, last.** The SPA it serves calls the API that step 5 just
moved. Publishing it first puts a build in front of users that talks to an API
which has not caught up.

## The values that must agree across tiers

This is the part no single runbook can hold, because each one sees only its own
side. Every row is two or more places that must carry the same value, and what
breaks when they do not.

| The value | Set in | And in | When they disagree |
| --- | --- | --- | --- |
| `HIDEVIDEO_INTERNAL_API_TOKEN` | Fly secret | Beam secret | Every worker callback is a 401. Jobs run to completion and report nothing; the reconciler re-dispatches them; the bill is real and the results never arrive. Invisible from the worker's side, which sees an HTTP error and no reason. |
| `AUTH_SECRET_KEY` | Fly secret | the Python monolith's environment | Sessions stop being interchangeable, so a user signed in on one stack is signed out by the other. A *fresh* value logs out everybody, everywhere. |
| `TOTP_ENCRYPTION_KEY` | Fly secret | the Python monolith's environment | Every account with 2FA enrolled is locked out — the key opens `users.totp_secret_encrypted` and nothing else can. |
| The Fly hostname | `fly apps create` | Beam's `HIDEVIDEO_API_BASE_URL` | Callbacks go to the public hostname, where `/internal/*` is deliberately unrouted, and Cloudflare's 404 page answers them. Use `https://hidevideo-api.fly.dev`, never `https://hidevideo.pro`. |
| The six deployment names | `deploy/beam/deployments.py` | the `HIDEVIDEO_BEAM_URL_*` secrets on Fly | The name is baked into the invoke URL. One wrong URL is one module whose jobs sit in `pending` while every other module works. |
| Beam workspace token | Beam account | Fly's `HIDEVIDEO_BEAM_TOKEN` | Every dispatch is a 401. The app refuses to boot if a URL is set and the token is not, so the common half of this is caught at startup. |
| R2 endpoint, bucket, key, secret | Fly secrets | Beam secrets | Whichever side is wrong cannot read or write media. A missing `R2_*` on Fly does *not* refuse to boot: `/api/multipart/*` is simply not registered and `/health/ready` reports `direct_r2_upload: false`. |
| The R2 S3 endpoint origin | Fly's `R2_ENDPOINT_URL` | the SPA build's `HIDEVIDEO_BUCKET_ORIGIN` | The browser PUTs upload parts to a presigned URL on that origin and reads previews from it. If the built CSP does not name it, both are blocked in the browser while every server-side check passes. |
| The public hostname | `wrangler.toml`'s route | Fly's `ADVERSARIAL_VIDEO_ALLOWED_ORIGINS` | Every admin mutation and every WebSocket upgrade is refused: the Worker reaches the app with `fetch()`, so `Host` is the Fly name while `Origin` stays public, and the comparison has to be against a configured origin. |
| The active model release | the admin panel (`model_releases`) | Beam's `HIDEVIDEO_MODEL_RELEASE` | Every gated pool reports `active_release_mismatch` and refuses to serve. Promote first, then update the secret and redeploy the three gated pools. |
| The Alembic revision | the database | the binary's `ExpectedRevision` | The app serves 503 on everything while `/health/live` stays green. The gate accepts "at least", so migrate-then-deploy is safe and deploy-then-migrate is a window. |
| Cloudflare's IP ranges, plus Fly's private range | `cloudflare.com/ips` and the platform | Fly's `HIDEVIDEO_TRUSTED_PROXIES` (set, in `fly.toml`) | Missing the private range, nothing is believed and every caller shares Cloudflare's address; missing Cloudflare's, the forwarded walk stops at the edge. Set wrong, the app refuses to start — deliberately, because the failure it prevents is silent. **It is configuration, not a boundary, while `*.fly.dev` answers the internet** — see "What it is worth while this hostname is public" in the Fly runbook. |

## A routine deploy, afterwards

`.github/workflows/deploy.yml`, dispatched by hand. It is `workflow_dispatch`
and not `push: [main]` because its first job runs Alembic against production.

```
migrate ──▶ workers ──▶ deploy ──▶ edge
(Alembic)   (Beam)      (Fly)      (Worker)
```

Two inputs:

- **`workers`** — `skip` (default), `all`, or a space-separated list of targets.
  Skipped by default because worker images change only when `engine/` or an
  image pin does, and a rollout that does not touch them should not spend six
  image builds establishing that.
- **`skip_migrations`** — for a rollout carrying no schema change, where you have
  already confirmed the database is where the new build expects it.

Each job asserts something the one before it does not. `deploy` gates on
`needs.workers.result != 'failure'` rather than on success, because a skipped
dependency would otherwise skip the rollout with it. The Fly job then checks the
public hostname answers `ready: true` **and** `direct_r2_upload: true`, then that
`/api/config-schema` answers 403 at the direct Fly hostname (the edge-auth
middleware is active). The edge job checks that the same path answers 401
through Cloudflare (the proxy ran) and that `/internal/workers/...` answers 404
(the asset layer did, and the callbacks did not become public).

The repository secrets it needs: `MIGRATION_DATABASE_URL`, `BEAM_TOKEN`,
`FLY_API_TOKEN`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`. All five live
in the `production` environment, so a fork cannot reach them.

## Verifying a deployment

In this order, because each answer makes the next one meaningful.

```sh
# 1. The control plane is serving, not merely running.
curl -s https://hidevideo-api.fly.dev/health/ready
#    ready:true            — the schema is accepted
#    direct_r2_upload:true — the R2 secrets landed and /api/multipart/* is mounted
#    desktop_pairing:false — expected while HIDEVIDEO_DESKTOP_PAIRING=0
curl -s -o /dev/null -w '%{http_code}\n' \
  https://hidevideo-api.fly.dev/api/config-schema                # 403

# 2. It knows where the workers are. There is no health field for this — an
#    unreachable pool is a job that stays pending, not an unready app.
fly logs --app hidevideo-api | grep "dispatching to the task queue"
#    six targets: cpu, cuda, whisper, validate, media-cpu, media-cuda

# 3. The edge serves both halves, and withholds the third.
curl -sI https://hidevideo.pro/ | head -1                      # 200, the SPA
curl -s -o /dev/null -w '%{http_code}\n' https://hidevideo.pro/api/config-schema   # 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  https://hidevideo.pro/internal/workers/probe/models          # 404

# 4. A worker can actually start. The first cold start of a gated pool syncs
#    the release from R2 before it claims anything.
curl -X POST https://hidevideo-process-cuda-<id>.app.beam.cloud/warmup \
  -H "Authorization: Bearer $BEAM_TOKEN"
beam ls hidevideo-models-cuda
```

Then the thing none of those cover: **process one job per module from the SPA**,
sign-in to download, watching the progress bar move. HV1/HV3/HV5 exercise the
cuda pool, HV2 and both image modules the cpu pool, HV4 whisper — and a
non-admin's output must carry only masked labels. That end-to-end run is the
acceptance test for a deployment, and it has never been performed against real
Beam.

## Rolling back

**The control plane.** `fly releases` then `fly deploy --image <previous>`, or
`fly releases rollback`. Safe across a migration only because the readiness gate
asks for "at least" — an older binary keeps serving against a newer additive
schema. That is the whole reason the gate was relaxed.

**The workers.** Older versions stay invokable at their own `-vN` URLs until
stopped, so the fastest rollback is to point one `HIDEVIDEO_BEAM_URL_*` at a
pinned version — a stopgap with a note attached, because the next deploy of that
pool will not take effect while it is pinned. The clean version is to redeploy
`engine/` from the previous commit.

**The edge.** `wrangler deployments list` and `wrangler rollback`. The SPA and
the proxy roll back together because they are one Worker.

**The schema.** Do not. Migrations are additive by rule, so a rollback of code
does not need a rollback of schema; `deploy/fly/README.md` has the
expand/contract procedure for the cases where a column really must go.

## What is not automated, and what is still a decision

- **Every secret.** Nothing in this repository writes one. The three runbooks
  say where each value comes from; the table above says which ones have to
  match.
- **`PYTHON_ORIGIN` is empty** in `wrangler.toml`, because nothing here records
  where the FastAPI monolith runs in production. Until it is set,
  `/api/desktop/*` and the Hubla webhook answer 503 rather than reaching it.
- **The Fly hostname answers the internet.** So `/internal/*` is off the public
  hostname and off the WAF's path, but not unreachable: the shared secret is the
  only thing in front of it. Fly private networking or a Worker-injected header
  closes it. Both are decisions, not repairs.
- **Billing and pairing are switched off**, not missing. `HIDEVIDEO_BILLING_SHADOW=1`
  and `HIDEVIDEO_DESKTOP_PAIRING=0` in `fly.toml`. Billing's cutover is: diff the
  shadow rows against Python, set the flag to `0`, then add the edge route —
  never the other order, because a webhook reaching a shadow-mode handler is a
  200 with no subscription behind it.
- **Model weights.** The gated pools sync them from R2 on first cold start, or
  `beam cp` puts them on the volume ahead of time. Nothing in CI does either.

## Cost, in one place

| | Idle | Under load |
| --- | --- | --- |
| Supabase | $25/mo | $25/mo |
| Fly (one machine) | $2–5/mo | $2–5/mo |
| R2 | $1–2/mo | storage + zero egress |
| Cloudflare Worker | free tier | free tier |
| Beam | **$0** — `min_containers=0` everywhere | ~$0.05 per three-minute GPU job |

So roughly **$28–35/month idle**, and $80–130 in a heavy month, nearly all of it
Beam GPU-seconds. The lever that matters is not the per-second rate but
`keep_warm_seconds` and whether CPU-only modules stay off the GPU pools — both
already set that way in `engine/beam_app.py`, and both easy to undo by accident.
