# Running HideVideo locally

    make dev

That is the whole thing. It takes a while the first time — three images are
built and the SPA is exported — and when it finishes it prints five URLs and the
administrator password. Nothing else needs to be exported, copied out of a file,
or remembered in the right order.

This page is the rest of the story: what that command actually does, what each
container is for, what genuinely does not work on a laptop and why, and how to
get back to an empty machine.

## Why one command, when there was already a compose file

`compose.local.yml` brings up four containers, and that was the whole product
when it was written. It is not any more. The Go control plane in `go/` now serves
the user-facing surfaces, an nginx edge decides which of the two tiers answers a
given path, the browser needs the object store on an address it can resolve, and
with no Beam account nothing ever claims a job unless `scripts/local_worker.py`
is running.

Assembling that by hand is the sequence in `deploy/local-edge/README.md`: export
one variable and build the SPA, build the Go image, `docker run` it with fifteen
`-e` flags copied out of `.env.local`, start a second compose file for the edge,
and export a shared secret that lives in no file at all. Four steps, and the
reason this page exists is that **each of them fails quietly**:

- A SPA built without `HIDEVIDEO_BUCKET_ORIGIN` works, and its result previews
  are blocked by its own Content-Security-Policy. The only symptom is a console
  message, because the policy is generated at build time and the network request
  is never made.
- A control plane started with a different `HIDEVIDEO_INTERNAL_API_TOKEN` than
  the worker boots happily and answers 401 to every callback, so jobs simply
  never finish.
- A stack started before Alembic has run answers 503 to everything, because both
  tiers refuse to serve traffic on a schema revision they disagree with and
  neither of them ever applies a migration. It looks exactly like the app being
  broken.

None of those look like what they are, which is why they belong in a script
rather than in a runbook.

## What `make dev` does

`scripts/dev.py up`, in this order, for these reasons:

1. **Generates `.env.local` if it is missing**, by calling
   `scripts/bootstrap_local.py` — the one place that generates secrets, sets the
   file to mode 600 and writes it atomically. If the file exists but is
   incomplete, `make dev` refuses and tells you to run that script yourself: it
   deliberately drops keys it does not own (a production DSN pasted into
   `.env.local` must not survive a re-run, which `tests/test_local_bootstrap.py`
   pins), so running it over your file would take your `TOTP_ENCRYPTION_KEY`
   away to save you a command.
2. **Appends `HIDEVIDEO_INTERNAL_API_TOKEN`** to that file if it is not there.
   This is the secret the Go control plane and the worker authenticate every
   `/internal/*` callback with, and the manual sequence told you to export it in
   a shell — which is why it was the easiest thing in the stack to get wrong.
   `bootstrap_local.py` will strip it on its next run; the next `make dev` writes
   a new one, which is harmless, because nothing outside this stack has ever
   seen it.
3. **Builds the SPA** with `HIDEVIDEO_BUCKET_ORIGIN=http://127.0.0.1:9000`. That
   variable ends up inside the strict CSP that `webapp/scripts/emit-headers.mjs`
   generates — in `webapp/out/_headers` for Cloudflare Pages and in
   `deploy/local-edge/spa-headers.inc` for the local edge — and it has to name
   the same origin the control plane signs bucket URLs against.
   `tests/test_dev_compose_contract.py` asserts those two agree.
4. **Brings the stack up and waits until it is genuinely ready**, which is not
   the same as started. It polls `/health/ready` on both tiers, the SPA shell
   through the edge, both edge ports, the object store, and the worker's
   container state, and if something never comes up it names the check that
   failed and its last reason — because "it did not come up" sends people to the
   logs of the wrong container.
5. **Prints the URLs and the administrator credentials, and nothing else.**
   Everything it says while working goes to stderr, so the last block is the only
   thing on stdout.

## Where everything is

| URL | What it is |
| --- | --- |
| <http://127.0.0.1:8081> | **The product.** The SPA at the root, `/api` and `/ws` proxied to the Go control plane. This is the shape production is served in. |
| <http://127.0.0.1:8080> | The legacy `frontend/` UI against the same API, so the two can be used side by side while the rewrite proceeds. |
| <http://127.0.0.1:8000> | The FastAPI monolith, directly. For comparing one request against both tiers. |
| <http://127.0.0.1:8090> | The Go control plane, directly. This is where `/internal/*` lives; the edge deliberately does not route it. |
| <http://127.0.0.1:9000> | The object store, as the browser sees it. |

Sign in with the `ADMIN_USERNAME` and `ADMIN_PASSWORD` from `.env.local`, which
`make dev` prints. That account is created by the **FastAPI** app on startup
(`ensure_initial_admin`); the Go control plane authenticates against the row it
writes and cannot create one itself, so a stack whose Python container never
started has no account that can sign in anywhere.

## The containers, and what each is for

Defined in `compose.dev.yml`, which is YAML rather than JSON — unlike the other
three compose files — precisely so the ordering can be explained where it is
declared.

- **`local-db`** — Postgres. Unpublished: nothing on the host needs it, and a
  `psql` session gets there with
  `docker compose -f compose.dev.yml exec local-db psql -U hidevideo_local`.
- **`local-object-store`** — MinIO, standing in for Cloudflare R2. Also
  unpublished, which is why `hv-bucket` exists.
- **`local-object-init`** — creates the one bucket both tiers are pinned to
  (`hidevideo-local`) and exits. Everything that stores an object waits for it to
  have *completed*, not merely started.
- **`hv-migrate`** — `alembic upgrade head`, and then it exits. This is the
  ordering that makes or breaks the stack: both tiers gate readiness on the
  revision and neither applies migrations, so everything that serves traffic
  waits on `service_completed_successfully` here.
- **`local-web`** — the FastAPI monolith. Still owns the chunked upload path,
  billing, the desktop pairing form and the legacy pages.
- **`hv-go-api`** — the Go control plane: sign-in and 2FA, job admission,
  progress, downloads, the operator panel. The name is load-bearing;
  `deploy/local-edge/nginx.conf` resolves `hv-go-api:8080` in an `upstream`
  block, an upstream name is resolved once at startup, and nginx exits if it
  cannot be resolved.
- **`local-worker`** — `scripts/local_worker.py`, the reason the stack can
  finish anything at all. See below, and `docs/local-worker.md`.
- **`hv-edge`** — nginx, standing in for Cloudflare, serving the two ports above
  and deciding which tier answers which path.
- **`hv-bucket`** — nginx, forwarding loopback `:9000` to MinIO with the `Host`
  header passed through unchanged, because SigV4 signs the host and the bucket
  recomputes the signature over the one it receives.

## What does not work locally, and why

This is the section to read before concluding something is broken. Every one of
these is now a deliberate refusal rather than a gap; the last entry records the
one that was a gap, and what closed it.

**Beam, and therefore dispatch.** The control plane dispatches work; it never
performs it, and dispatch needs Beam credentials no local machine has. So it logs
*"no worker platform configured"* and builds no dispatcher, and every admitted
job would sit `pending` forever. `local-worker` is what closes that: it reads the
queue tables directly — which a real worker must never do — and reports verdicts
over the same `/internal/*` callbacks Beam would, so the guarded state
transitions and the retry semantics are exercised rather than bypassed. A
CPU-only machine runs the pipeline slowly; `engine/core/device.py` falls back
CUDA → Apple MPS → CPU on its own.

**Direct browser-to-bucket upload.** `HIDEVIDEO_DIRECT_R2_UPLOAD` must be `0`
here: `engine/environment_policy.py` and its Go port both refuse to start
otherwise. So `/health/ready` reports `direct_r2_upload: false`, the SPA
correctly chooses the chunked transport, and uploads go through the FastAPI app
on `/api/uploads/*` — which the edge routes to Python on the SPA origin for
exactly this reason. That is the right behaviour to leave alone; weakening the
isolation guard to make a test easier would defeat the thing it exists for.
`deploy/local-edge/README.md` shows how to exercise the direct path properly, by
running a *second*, non-local control plane against the same database and
bucket.

**Desktop pairing.** Same guard, same reasoning: `HIDEVIDEO_DESKTOP_PAIRING` is
`0`, so the Go routes are not registered at all and the edge sends
`/api/desktop/*` to Python, whose server-rendered form is self-contained. The
authorize *screen* belongs to the SPA and does render; the token exchange behind
it does not run here.

**Billing.** The Hubla webhook route is only mounted when the `HUBLA_*`
environment is complete, and it is a webhook — the vendor has to be able to reach
it, which loopback is not. Nothing about billing is exercised by this stack.

**Compress, rescale and reference-face — the gap this section used to describe,
now closed.** These are media tasks, and `go/cmd/hidevideo-api/main.go` used to
build the media-task store *only* when it had a Beam dispatcher to hand tasks
to. With no Beam credentials the routes were not registered, so on the SPA
origin `POST /api/compress/{id}`, `POST /api/reference-face`,
`GET /api/media-tasks/{id}` and `POST /api/export/{job}/rescale` answered
**404** — and `local-worker`'s `media` kind sat idle, because no row was ever
written for it to claim.

The change this section asked for is made: the store is built wherever there is
a database, the routes are registered wherever there is a store, and a task with
nowhere to be pushed is admitted `pending` and answered 202 — the same shape
`POST /api/process` has always had. So the compress button now returns a task
id, `local-worker` claims it within a couple of seconds, ffmpeg runs, and the
verdict comes back through `/internal/media-tasks/{id}/complete`, which was
gated on the same store and so had not been registered either. Exercised
against a running stack, not inferred. The legacy UI on `:8080` is unchanged —
the edge still keeps `?resolution=` exports and the synchronous compress route
on Python, because that page reads a body rather than polling.

**Model weights.** `MODEL_OFFLINE_REQUIRED=1`, so nothing reaches for the network
mid-pipeline. Weights come from `.local-data/model_weights`, seeded by
`scripts/seed_local_models.py` from a directory you already trust. A module whose
weights are missing fails as a job, with the reason visible in the UI — which is
the feedback loop working, not a broken stack.

Where that trusted directory comes from is the step that is easy to miss, and
the failure it produces reads like a bug in the module rather than a missing
file. `packaging/stage_offline_resources.py --download-missing` builds it: all
sixteen manifest entries carry a `url`, it verifies each SHA-256, and it lays
them out exactly as `seed_local_models.py --source` expects. Seed *before* the
first run of a module, not after it fails — `hide_video_5` needs the two
`open_nsfw` artifacts and refuses with `content_screening_unavailable` without
them, which is the screening gate failing closed and is the right behaviour for
a module whose whole subject is content screening.

## Day to day

    make status              # what compose thinks is running, and what answers
    make logs               # follow everything
    make logs SERVICE=hv-go-api
    make down               # stop, keep the data
    make spa                # rebuild only the SPA, then reload the edge's policy

A change under `backend/` or `engine/` needs the container restarted, not
rebuilt: both directories are bind-mounted read-only into the Python containers,
and `uvicorn` runs without `--reload` here exactly as it does in production, so
`docker compose -f compose.dev.yml restart local-web local-worker` is enough. A
change under `go/` needs `make dev` again, which rebuilds the image — and the Go
tests run inside that build, so a broken commit cannot produce a running
container. A change under `webapp/` needs `make spa`, which also tells nginx to
re-read the regenerated policy: `spa-headers.inc` carries that build's inline
script hashes and nginx reads it once, at startup, so a rebuild without a reload
serves the previous build's policy and blocks the new bundle.

`make dev` is safe to re-run at any time. It is the same command whether the
stack is up, down, or half-built.

## Getting back to a clean slate

    make down     # stops the containers, keeps the database and the objects
    make reset    # also destroys the volumes — asks you to type 'destroy' first

`make reset` deletes the dev stack's Postgres data, its object store and every
uploaded video. It cannot touch the isolated stack: `compose.dev.yml` names its
volumes `hidevideo_dev_*` and `compose.local.yml` names its own
`hidevideo_local_*`, and the contract tests assert both, because one stack's
teardown silently deleting the other's database is a bad afternoon.

For an actually empty machine, also `rm .env.local` (new secrets and a new admin
password next time) and `rm -rf .local-data` (re-seed the weights).

## The tests

    make test

Three suites, the same three CI runs: `pytest` for Python, `go test ./...` in
`go/`, and `npm run verify` in `webapp/` — typecheck, build, and the bundle scan
that refuses an export containing a real model or technique name. Note that
verify performs a real `next build`, so `make test` sets
`HIDEVIDEO_BUCKET_ORIGIN` for it: without that, running the tests would rewrite
the export and the edge's policy with a bucket-less one and silently cost a
running stack its result previews.

`tests/test_dev_compose_contract.py` is the one that guards this page. It pins
the published ports, the migration ordering, and — by running the real
`engine/environment_policy.py` over each service's interpolated environment — the
isolation rules, so a stack that would be refused at boot fails in a second
rather than after a five-minute image build.

## The other compose files

- **`compose.local.yml`** — the *isolated* stack, and the reason this is a
  separate file rather than an edit. Its contract test asserts the web container
  is its only published port, which is the property that keeps it honest; an
  edge, a bucket forwarder and a debugging port on the control plane would all
  have to be deleted from it. Driven by `scripts/hidevideo_local.py`.
- **`compose.local-worker.yml`** — the worker as a merge overlay on that stack,
  for using it without the edge. `docs/local-worker.md` covers it.
- **`compose.next-local.yml`** — the old `frontend-next` app, which the SPA in
  `webapp/` replaced.
