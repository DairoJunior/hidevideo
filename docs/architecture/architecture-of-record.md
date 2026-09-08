# HideVideo — Architecture of Record

**Version:** 2.0
**Date:** 29 August 2026
**Supersedes:** `HideVideo_Arquitetura_Completa_2026-08-14.md` (v1.0), which
describes the pre-rebuild system and is marked as historical.
**Audience:** Tech lead, platform engineering, infrastructure, security, MLOps.
**Classification:** Internal — contains no credentials or operational secrets.

> **Read this first.** The system described here is **built and not deployed.**
> Every tier's configuration exists and is under test; no Fly app has been
> created, no Cloudflare Worker published, no Runpod app deployed, and there is no
> account for any of the three. Where this document says "the control plane
> runs on Fly", it means that is what `fly.toml` describes and what the code
> expects — not that anything is running there. The only environment this
> system has ever run in is the local compose stack, measured in
> `docs/validation-2026-08-29.md`.
>
> This is written in English, as the rest of the rebuild's documentation is.
> v1.0 is in Portuguese and stays that way; it is a record of a different
> system.

---

## 0. What this document is, and the five it defers to

This is the map: what the parts are, what each is responsible for, why the
boundaries are where they are, and what is true today as against intended. It
is deliberately not the place where any contract is *defined*, because a
contract defined twice is a contract that will disagree with itself. Five
documents own their subjects and this one points at them:

| Document | Owns |
|---|---|
| [`queue-contract.md`](queue-contract.md) | The enqueue and callback payloads, the three state machines, the invariants, the object-key layout. Frozen; changes in the same commit as the code. |
| [`phase0-queue-and-dispatch.html`](phase0-queue-and-dispatch.html) | The drawings — where the queue lives, who may write job state, the six deployments, the transport ladder, the reconciler's timeouts, the deploy gate. |
| [`../deployment.md`](../deployment.md) | The seam between the three tiers: every value that lives in two places, what breaks when they disagree, and the bring-up order. |
| [`../local-development.md`](../local-development.md) and [`../local-worker.md`](../local-worker.md) | Running the whole thing on one machine, and what deliberately cannot run there. |
| [`../validation-2026-08-29.md`](../validation-2026-08-29.md) | What has actually been executed, and — at the same length — what that does not establish. |

Per-tier runbooks live beside their configuration: `deploy/fly/README.md`,
`deploy/runpod/README.md`, `deploy/cloudflare/README.md`.

---

## 1. The system in one page

HideVideo processes video and images through seven adversarial-protection
modules. A person signs in, uploads media, chooses a module and its parameters,
watches a progress bar, and downloads a result.

Four tiers, three languages, one database:

```
    browser
       │
       ▼
    Cloudflare Worker ─────────────── static SPA (Next.js export) at /
    (hidevideo.pro)                   /api/* and /ws/* forwarded
       │
       ├──────────────▶ Go control plane (Fly, hidevideo-api)
       │                admits work · writes every row · streams progress
       │                        │                  ▲
       │                        │ enqueue          │ verdict (shared secret)
       │                        ▼                  │
       │                Runpod task queues ──────────┘
       │                six deployments, three pools, scale to zero
       │                Python: engine/ · holds no database credential
       │
       └──────────────▶ FastAPI monolith (whatever the cutover has not moved)

    Supabase Postgres — the durable ledger, TLS verify-full
    Cloudflare R2     — the shared media store, presigned to the browser
```

The Go control plane **dispatches work and never performs it**. The Python
workers **perform work and hold no database credential**. Everything else in
this document follows from those two sentences.

---

## 2. The three constraints that shape everything

**Workers hold no database credential.** The fleet scales to zero and back; a
burst of containers each opening a connection would exhaust the database's pool
and take the control plane down with it. So a worker is handed everything it
needs in its task payload, and the enforcement is not code review — the worker
images carry no credential, so a worker that tries to look something up cannot.
The practical rule, which this project has had to learn twice, both times about
a reference-face embedding: when a worker needs to know something, put it in the
payload; never have the worker fetch it.

**The control plane is the single writer of work state.** Jobs, uploads and
media tasks move only through guarded statements in `go/internal/{jobs,uploads,
mediatasks}`, each conditioned on the state it expects to find. A verdict that
arrives twice is a no-op the second time and says so in its response, which is
what makes a platform retry safe. `tests/test_engine_boundary.py` enforces the
other half: `engine/` imports no database driver and no web framework.

**The cutover is not finished.** This is a strangler, and the FastAPI monolith
in `backend/` is still live and still serving real routes. Nothing has been
decommissioned. A statement about "the API" is ambiguous in this system until
you say which one, which is why §5 exists.

---

## 3. Tiers

### 3.1 Edge — a Cloudflare Worker

`deploy/cloudflare/`. One Worker, `hidevideo-edge`, bound to `hidevideo.pro` as
a custom domain. Cloudflare's asset layer serves the SPA's static export from
`webapp/out` at `/`; the Worker itself runs only for the prefixes
`run_worker_first` names — `/api/*` and `/ws/*` — and forwards them to an
origin, handing the response back untouched.

Two absences are the design:

- **`/internal/*` is not routed.** The eight worker callbacks are missing from
  `run_worker_first` and from the Worker's own prefix list, twice, because those
  two lists have to agree and one mistake should not be enough to publish a
  state-changing route. `tests/test_cloudflare_edge.py` checks both.
- **The Worker does not make `Host` match `Origin`.** `fetch()` derives the
  outbound Host from the URL and a Worker cannot override it. So the origin
  sees `Host: hidevideo-api.fly.dev` while the browser's `Origin` is still
  `https://hidevideo.pro` — which is why the Go side compares `Origin` against
  `ADVERSARIAL_VIDEO_ALLOWED_ORIGINS` rather than against `Host`. Before that
  variable was read, this shape refused every admin mutation and every WebSocket
  upgrade.

This replaces the outbound-only Cloudflare Tunnel of v1.0. TLS, DDoS, WAF and
rate limiting are Cloudflare's; the origin serves public HTTPS itself.

### 3.2 Control plane — Go, on Fly

`go/`, twenty-two packages under `internal/`, one binary
(`cmd/hidevideo-api`). `fly.toml` describes a single `shared-cpu-1x` machine
with 512 MB in `gru`, listening on 8080 behind Fly's proxy with `force_https`.

Two decisions in that file are load-bearing:

- **Scale-to-zero is off.** `internal/reconciler` runs on a 60-second ticker
  *inside this process*, and it is the only thing that notices a callback that
  never arrived. Fly's autostop decides idleness from inbound traffic and does
  not look inside the container, so under autostop the safety net would run only
  while somebody happened to be holding a request open — precisely not the case
  it exists for. An always-on machine in `gru` is about $5/month, which is the
  whole argument.
- **512 MB, not 256.** The binary is small and nothing touches disk, but
  resident cost scales with open streams: a goroutine, a broker subscription and
  write buffers per SSE or WebSocket client, plus a pgx pool of 8. An OOM kill
  here takes the reconciler down with the API.

The process refuses to serve traffic on a schema revision it disagrees with —
see §6.

### 3.3 Workers — Python, on Runpod

`engine/`, entered through `engine/runpod_handler.py`. Six `@task_queue` deployments
across three Runpod apps, because the SDK gives every decorated function its own
stub and its own invoke URL:

| Deployment | App | Handler | Does |
|---|---|---|---|
| `hidevideo-process-cpu` | `hidevideo-cpu` | `process_cpu` | The pipeline for modules needing no GPU |
| `hidevideo-validate-upload` | `hidevideo-cpu` | `validate_upload` | The probe every completed upload waits on |
| `hidevideo-media-cpu` | `hidevideo-cpu` | `media_task_cpu` | Compress and rescale — ffmpeg, no weights |
| `hidevideo-media-cuda` | `hidevideo-cuda` | `media_task_cuda` | The reference-face embedding |
| `hidevideo-process-cuda` | `hidevideo-cuda` | `process_cuda` | The pipeline for GPU modules |
| `hidevideo-process-whisper` | `hidevideo-whisper` | `process_whisper` | The transcription module |

`deploy/runpod/deployments.py` is the only place the join between a handler, its
deployment name, its app and the `HIDEVIDEO_WORKER_URL_*` the dispatcher reads it
from is written down. Getting that wrong does not fail loudly: the dispatcher
has no URL for that target, jobs of one module sit in `pending`, every other
module works, and the only sign is a log line nobody is reading.
`tests/test_beam_deploy_config.py` holds it against both sides.

Each queue has its own image, so the CPU pool never pulls CUDA or two gigabytes
of weights, and `QueueDepthAutoscaler(min_containers=0)` gives scale-to-zero. An
`on_start` gate syncs and warms only that pool's slice of the model manifest
before the container claims anything, and reports what it verified through
`POST /internal/workers/{id}/models` — never by opening the database.

Callback delivery is its own ladder, in `engine/callbacks.py`: five cheap HTTP
retries over about fifteen seconds, enough to cross a Fly rollout, and only when
those are exhausted does it raise `CallbackDeliveryError` — the one and only type
named in each queue's `retry_for`, because re-running a whole task is the only
way left to find out whether the work landed. A 401 or a 404 raises
`CallbackRefused` and stops immediately at both levels; retrying turns a clear
misconfiguration into a slow one.

### 3.4 The FastAPI monolith, still live

`backend/`, about 7,900 lines of Python outside the migrations. It is not a
legacy shim: it still owns the chunked upload path, billing ingress, desktop
pairing's server-rendered form, and the legacy HTML pages in `frontend/`. It is
also the only process that seeds the first administrator, so a deployment whose
Python tier never started has no account that can sign in anywhere.

Both tiers share the session format, the password hash format and the TOTP
format byte-for-byte (§9.1), which is what lets them serve the same users at the
same time during the cutover.

### 3.5 Data — Supabase Postgres and Cloudflare R2

**Postgres** is the durable ledger and the only source of truth for work state.
Reached over TLS with `PGSSLMODE=verify-full` against the Supabase root CA,
which `fly.toml` mounts through a `[[files]]` stanza rather than baking into the
image. Twenty-three tables in the `hidevideo` schema; the migration chain is
Alembic, owned by Python, and Go never applies one.

**R2** is the shared media store and the only place full files live. The browser
reads results and previews through short-lived presigned URLs; with direct
upload on, it also writes parts straight to the bucket. Object keys are laid out
in `queue-contract.md`. Worker disk is scratch, per task, and discarded.

Neither tier holds a complete file in memory at any point — the constraint v1.0
set and this design keeps.

### 3.6 Desktop client

`desktop/` and `packaging/`, a PyInstaller macOS build that runs the pipeline on
the user's own hardware. It pairs through a browser flow (`go/internal/
desktopauth`) so the client never sees a password or a 2FA code, and holds an
Ed25519 key plus a refresh token. It is the one surface with software in the
field that cannot be upgraded first, which is why its port is the most
conservative in the rebuild and is pinned by golden vectors generated from the
Python implementation.

---

## 4. Repository shape

| Directory | Language | Ships as |
|---|---|---|
| `webapp/` | TypeScript, Next.js | Static export, served by Cloudflare's asset layer |
| `deploy/cloudflare/` | JavaScript | The Worker |
| `go/` | Go | One binary on Fly |
| `engine/` | Python | The Runpod worker images; imports no database driver and no web framework |
| `backend/` | Python | The FastAPI monolith, and the desktop build's server half |
| `frontend/` | HTML/JS | The legacy pages the monolith still serves |
| `desktop/`, `packaging/` | Python | The macOS client |
| `scripts/` | Python | Local development, seeding, acceptance, CI tooling |
| `deploy/` | config | Per-tier deployment configuration and runbooks |
| `docs/` | Markdown, HTML | This, and the five documents in §0 |

`engine/` is the boundary that matters. It is the code both the Runpod workers and
the desktop client run, and `tests/test_engine_boundary.py` pins its two
deliberate lazy exceptions by path so a third arrives as a failing test rather
than as a job that fails for a reason nobody can read.

---

## 5. Which stack answers which route

The cutover is a path split at the edge. This is the state today.

**Go serves:** `/api/auth/*` (including 2FA and user administration),
`/api/multipart/*`, `/api/process`, `/api/status/{id}`, `/api/results/{id}`,
`/api/progress/{id}/events`, `/ws/progress/{id}`, `/api/stream/{id}`,
`/api/export/{job}` and `/api/export/{job}/rescale`, `/api/compress/{id}`,
`/api/reference-face`, `/api/media-tasks/{id}`, `/api/video/original/{id}`,
`/api/runtime/*`, `/api/config-schema`, `/api/admin/*`, `/health/*`, and the
eight `/internal/*` worker callbacks.

**Python still serves:** the chunked upload (`/api/uploads/*`, `/api/upload`,
`/api/upload-image`, `/api/upload-reference-face`), `/api/desktop/*`, the Hubla
webhook, and the legacy pages.

`GET /api/export/{job}?resolution=WxH` is Go's: it serves a rescale that has
already been done and never starts one, because a GET that starts a container
is one a prefetch, a link preview or a retry can bill the account for. Starting
one is the separate `POST /api/export/{job}/rescale`. The **local** edge is the
exception and diverges here deliberately — `deploy/local-edge/nginx.conf` sends
a non-original `?resolution=` to Python through a `map $arg_resolution`, because
the legacy page on port 8080 reads a body where the SPA reads a task id and
polls. Production has no such rule; the Worker forwards the whole of `/api/*` to
Go apart from the two paths it names.

Two of those are Python only because a flag says so, not because the code is
missing. `fly.toml` sets `HIDEVIDEO_DESKTOP_PAIRING=0`, so the Go build does not
register the desktop routes; and `HIDEVIDEO_BILLING_SHADOW=1`, so the Go
webhook handler derives what it would have written and writes nothing. Sending
real traffic to either would drop an entitlement change on the floor, which is
why the Worker names them explicitly rather than letting them fall through the
`/api/` catch-all.

**Several routes are conditional on what the process was given**, and this is
the most confusing property of the system for anyone reading a 404. Go registers
a route group only when its dependencies exist:

| Group | Registered when |
|---|---|
| `/api/multipart/*` | `HIDEVIDEO_DIRECT_R2_UPLOAD` is on **and** a bucket is configured |
| `/api/desktop/*` | `HIDEVIDEO_DESKTOP_PAIRING` is on |
| `/api/billing/hubla/webhook` | The `HUBLA_*` environment is complete |
| `/api/compress`, `/api/reference-face`, `/api/media-tasks`, the rescale POST | A database is configured — **not** a Runpod dispatcher |

That last row was the other way round until recently, and it meant those four
routes did not exist on any stack without Runpod credentials — so on every local
machine the compress button answered 404, and the local worker's media branch
was unreachable code. A task is a row before it is a dispatch: the store is
built wherever there is a database, and a task with nowhere to be pushed is
admitted `pending`, which is exactly the shape `POST /api/process` has always
had.

---

## 6. Data model

Twenty-three tables, twelve migrations, head **0011**. Grouped by what they are
for:

| Group | Tables |
|---|---|
| Identity | `users`, `sessions`, `login_attempts`, `user_module_permissions` |
| Media | `uploads` |
| Work | `jobs`, `job_events`, `job_results`, `media_tasks` |
| Models | `model_releases`, `model_artifacts`, `model_update_events`, `worker_model_inventory` |
| Billing | `subscriptions`, `billing_plans`, `billing_events`, `billing_overrides`, `billing_checkout_links`, `usage_periods`, `usage_ledger` |
| Desktop | `desktop_authorizations`, `desktop_sessions` |
| Schema | `schema_imports` |

**The revision gate.** `config.ExpectedRevision` is the revision a build is
written against — `0011` today — and both tiers return 503 from `/health/ready`
while the schema disagrees. Neither tier ever applies a migration; the
`hv-migrate` job does, before anything that gates on it starts.

The comparison is **"at least this revision"**, not equality, and that was a
decision rather than an oversight. Exact equality meant a schema move made every
running binary of the previous revision report unready and 503 all traffic — in
both directions, so a deadlock on rollback and a forced lockstep deploy. What
relaxing it gives up is the guarantee that a build never meets a schema it does
not know, so it holds only while **migrations are additive**. That condition is
written into `deploy/fly/README.md` rather than living in a commit message.

---

## 7. The work pipeline

### 7.1 Upload

Two transports, and which one is available is a flag, not a preference.

**Direct to R2** (`HIDEVIDEO_DIRECT_R2_UPLOAD=1`, production): the browser asks
the control plane to open a multipart upload, receives presigned part URLs (16
MiB parts, 30-minute TTL), PUTs the parts straight to the bucket, and asks the
control plane to complete it. The API carries control and metadata only. The
row lands in `uploaded_unverified` — bytes exist and nothing has looked at them.

**Chunked through the API** (the flag off, and the only path available locally
because the isolation policy refuses the flag there): the browser sends 8 MiB
chunks to the FastAPI monolith, which assembles the file, validates it inside
the request and publishes it to the bucket as `available` in one step.

The SPA chooses by reading `direct_r2_upload` from `/health/ready` rather than
by configuration of its own.

### 7.2 Validation

An `uploaded_unverified` upload is not usable. A `validate_upload` task probes
the bytes — `engine/core/media_inspection.inspect_object`, the same call the
pipeline will later trust — and posts either a verdict with the byte size,
checksum and media facts, or a rejection. **A rejection deletes the object**
before the verdict is posted, because the bytes failed validation and nothing
may read them; the control plane closes the row assuming that has happened.

`POST /api/process` refuses an upload that is not `available`. Python did not
check this, because with an in-process pipeline the job merely failed;
dispatching one now means paying for a container to open a file that was
rejected or never inspected.

### 7.3 A job

`POST /api/process` validates the parameters against `go/internal/jobconfig` —
the port of the pydantic model, bounds included — resolves the execution route,
checks the caller's module grant, records the pool, and admits the job as
`pending` under two quotas: two active jobs per user, one hundred pending
globally. Dispatch then happens **only if a dispatcher exists**; without one the
row stays `pending` for a lease worker to claim, which is what makes local
development work with no Runpod account.

The worker downloads the input, runs `engine/pipeline/orchestrator.run_pipeline`
with an HTTP progress sink, uploads the result under
`results/{owner}/{job}/attempt-{n}/output.{ext}`, and posts a completion
carrying the object key, byte size, checksum and result payload. The first
progress callback is what moves the row from `queued` to `processing` —
deliberately, so a broken progress path cannot hide behind a job that looks
picked up.

HV5's content screening can refuse media outright. The schema has carried a
`blocked` state since migration 0009 and the API returns it, but **no callback
can reach it** — see §16.

### 7.4 Media tasks

Three surfaces that used to do compute inside a request and now do not:
compress, the export rescale, and the reference-face embedding. Each opens a
`media_tasks` row, dedupes on a key derived from what it is being asked to do
(so asking twice while one is running does not pay for a second container),
answers 202 with a task id, and the client polls. The verdict comes back through
`/internal/media-tasks/{id}/{complete,fail}`.

### 7.5 The reconciler

`go/internal/reconciler`, on a 60-second ticker inside the API process, behind
an advisory lock so two machines do not sweep at once. It is the only thing that
notices a callback that never arrived. Four sweeps, each with its own grace
period, all deliberately generous because sweeping too eagerly restarts a job
that was working and wastes the GPU time it had already spent:

| Sweep | Grace | The failure it catches |
|---|---|---|
| `pending` | 120 s | Admitted but never handed to the platform |
| `queued` | 300 s | Accepted by the platform, no container ever reported |
| `processing` | 1800 s | A worker went quiet mid-job |
| Validation | 300 s | The object is assembled and no verdict came back |
| Media tasks | 300 s | Same as queued, but attempts are counted |

Media tasks count attempts and validations do not, and that asymmetry is
deliberate: a validation that keeps timing out costs a probe, while a media task
can be a ten-minute re-encode and an unbounded retry on a file ffmpeg cannot
read would bill the account forever.

The validation grace was **zero** until this commit, because its variable was
read from a map it had never been written into — so every upload awaiting a
verdict, including one whose worker was still probing it, was re-dispatched on
every pass. It is the shape of defect this architecture produces most often: a
value that is wrong in a way nothing raises about.

### 7.6 Watching a job

Three transports, tried in order, because what works depends on what sits
between the browser and the API: **SSE** (`/api/progress/{id}/events`, plain
HTTP, survives proxies that will not carry an Upgrade, reconnects on its own),
then **WebSocket** (`/ws/progress/{id}`, better where an intermediary buffers
event streams), then **polling** `/api/status/{id}`, which always works and
costs a request a second.

The demotion rule is the subtle part: **a transport is abandoned only if it
never delivered a frame.** Once one has worked, a later drop is a network event,
not evidence the transport is unavailable — and `EventSource` reports a server
closing a finished stream as an error, so demoting on any error would move every
completed job down the ladder for no reason.

Terminal states are `completed`, `failed` and `blocked`. All three
implementations — Python's loop, `jobs.Snapshot.Terminal`, and the SPA's
`isTerminal` — are compared against each other by
`tests/test_terminal_states.py`, because they disagreed once and the symptom was
a refused job leaving the screen at whatever percentage it stopped at, with
nothing erroring anywhere.

---

## 8. Modules and pools

| Module | Pool | What it does |
|---|---|---|
| `hide_video_1` | cuda | Adversarial perturbation against detection and classification |
| `hide_video_2` | cpu | LSB steganography, no model |
| `hide_video_3` | cuda | OCR and audio attack over the adversarial engine |
| `hide_video_4` | whisper | Adversarial ASR attack against automatic transcription |
| `hide_video_5` | cuda | Combined defence with content screening |
| `hide_image_1` | cpu | Adversarial perturbation on images |
| `hide_image_2` | cpu | Combined attacks: OCR, face, NSFW, hash |

A module's pool is decided by what it needs, not by what it is. The table is
duplicated in three places on purpose — `POOL_MODULES` in `engine/runpod_handler.py`,
`poolByModule` in `go/internal/httpapi/process.go`, and `POOL_BY_MODULE` in
migration 0010 — because a migration must keep producing the same SQL forever,
and importing a value that later changes would silently rewrite history. Tests
read the worker's copy with `ast` and compare.

The form each module presents is **described by the server**, not written into
the SPA: `go/internal/configschema` builds it from the same `jobconfig` table
that validates the request, so a control the route would reject cannot be
offered and a default cannot be shown as one thing and applied as another. The
wording depends on who is asking (§9.4).

---

## 9. Security

### 9.1 Authentication

The application owns authentication; Supabase is a managed Postgres, not an
identity provider.

Passwords are PBKDF2-SHA256 in the format Python already wrote — Go verifies
existing hashes rather than requiring a migration. The session token is a
stateless HS256 token with a twelve-hour lifetime, and the `sessions` table is
the server-side half that makes logout mean something and makes a desktop
session revocable. TOTP secrets are Fernet-encrypted at rest under
`TOTP_ENCRYPTION_KEY`. `login_attempts` backs lockout.

Every one of those formats is pinned by golden vectors generated from the Python
implementation. A divergence logs every user out and locks anyone with 2FA out
of their account, so this is the one area where parity is enforced by test
rather than by care.

Both tiers must hold the **same** `AUTH_SECRET_KEY`: behind one edge a cookie
minted by Go is presented to Python on the next request, and a second key would
log the user out every other click.

### 9.2 Authorisation

Two roles, `admin` and `user`, plus per-user module grants in
`user_module_permissions`. The SPA hides modules a user was not granted and
`POST /api/process` checks the grant again, because nothing stops a request
being made directly. Admin surfaces are gated at the route.

### 9.3 The worker boundary

`/internal/*` is authenticated by `HIDEVIDEO_INTERNAL_API_TOKEN`, a shared
secret, and fails closed. It is deliberately **not routed at the edge**, so in
production those eight routes are reachable only on the Fly hostname directly.
That hostname still answers from the internet, so the token is currently the
only thing in front of them — see §16.

A mismatched token is the most expensive misconfiguration in the system and the
quietest: every job runs to completion, bills for its GPU, and reports nothing,
while the worker sees an HTTP error with no reason in it.

### 9.4 Label masking

Real model and technique names are hidden from non-admin users, on the server,
before anything is serialised — `go/internal/labels`, a port of
`backend/auth/labels.py`, applied to results, progress stages and error reasons.
Doing it in the browser would be decoration, not a control.

The control is worth nothing if the same names sit in the JavaScript, so
`webapp/scripts/check-bundle.mjs` refuses to ship a bundle containing them, and
reads its forbidden list out of `labels.py` itself rather than copying it.

One gap is recorded rather than asserted away: wire identifiers *are* real names
— the parameter `target_model`, the value `yolo` — and a non-admin client
receives them, because they are the protocol and that client has to send them
back. The old UI shipped exactly the same strings.

### 9.5 Origin and client address

State-changing requests are checked against `ADVERSARIAL_VIDEO_ALLOWED_ORIGINS`
rather than against `Host`, for the reason in §3.1.

`HIDEVIDEO_TRUSTED_PROXIES` is two halves doing different jobs: the private
ranges are the direct peer, because Fly Proxy is what the app accepts
connections from and `clientIP` reads no header from an untrusted peer; the
Cloudflare ranges are the hop after the client, which the `X-Forwarded-For` walk
steps over. A list of nothing but Cloudflare ranges would parse, load, look
configured and change nothing.

It is configuration, not a defence, while `*.fly.dev` answers the internet: a
request through any Cloudflare zone arrives from a trusted range, so someone
routing through their own Worker can present any client address. Set is still
strictly better than unset — real users get keyed on themselves — and the
runbook says so plainly.

### 9.6 Local isolation

`engine/environment_policy.py` and its Go port refuse to start a process whose
`HIDEVIDEO_ENVIRONMENT` is `local` and whose database, bucket or public origin
is not. They also forbid three flags locally — `HIDEVIDEO_DIRECT_R2_UPLOAD`,
`HIDEVIDEO_DESKTOP_PAIRING`, `HIDEVIDEO_DISTRIBUTED_WORKERS` — because the
features they gate cannot honestly work on a laptop and turning them on to make
a test easier defeats the thing the policy exists for.

The consequence is worth stating in an architecture document, because it bounds
what local testing can ever prove: the direct-upload path and desktop pairing
cannot be exercised locally at all, and neither can upload validation as a unit
of work, since nothing local writes `uploaded_unverified`.

---

## 10. Deployment topology

| Tier | Where | Configuration |
|---|---|---|
| SPA | Cloudflare assets | `webapp/`, built with `HIDEVIDEO_BUCKET_ORIGIN` set |
| Edge | Cloudflare Worker `hidevideo-edge` | `deploy/cloudflare/wrangler.toml` |
| Control plane | Fly app `hidevideo-api`, region `gru` | `fly.toml` |
| Workers | Runpod apps `hidevideo-{cpu,cuda,whisper}` | `deploy/runpod/` |
| Database | Supabase Postgres | `DATABASE_URL`, `PGSSLMODE=verify-full` |
| Object store | Cloudflare R2 | `OBJECT_STORAGE_BACKEND=r2` |

**The bring-up order has a dependency that looks circular and is not.** The
workers need the Fly hostname to call back to; the control plane needs the six
Runpod invoke URLs to dispatch to. `fly apps create` decides the hostname long
before anything is deployed to it — so the first step of a first deploy is to
create an app and *not* deploy it. `docs/deployment.md` has the seven steps and
the thirteen cross-tier values that must agree.

**Two settings are deliberately empty or off** and both are decisions rather
than omissions: `PYTHON_ORIGIN` in the edge config, because nothing in this
repository records where the monolith runs in production, so `/api/desktop/` and
the webhook answer 503 rather than falling through to a Go build that does not
serve them; and `HIDEVIDEO_BILLING_SHADOW=1`, until the shadow diff has been run
against real traffic.

**The SPA's Content-Security-Policy is baked at build time**, not served. A
build without `HIDEVIDEO_BUCKET_ORIGIN` produces an app whose own policy blocks
its result previews and its direct-upload PUTs, with a console message and
nothing else. The value is derived from `CLOUDFLARE_ACCOUNT_ID` rather than
added as a seventh repository secret, because R2's S3 endpoint is built from
that same id.

---

## 11. Continuous integration

`.github/workflows/ci.yml` on every push, five jobs: `tests` (the Python suite,
installed from a second pinned manifest because pytest is deliberately not a
runtime dependency), `go-tests`, `webapp-verify` (typecheck, static export, the
bundle secret gate, and then the 50-case Playwright suite in a real Chromium),
`dependency-audit` and `container-build`.

The browser step is the only check in the workflow that renders anything, and it
is there because of a specific failure: a missing `mime.types` at the edge once
served the bundle as `octet-stream`, the browser refused to execute it, no
screen rendered, and every status-code check stayed green.

`.github/workflows/deploy.yml` has four jobs in a fixed order — `migrate`,
`workers`, `deploy`, `edge`. Migrations run before the Go rollout because the
readiness gate is "at least this revision"; workers deploy before the control
plane because the control plane is the thing that dispatches and should not be
newer than what it dispatches to. The `workers` job is skipped by default, and
`deploy` guards on `needs.workers.result != 'failure'` rather than on success,
because a skipped dependency would otherwise skip the rollout too.

`.github/workflows/claude-tiered-review.yml` routes review work by tier and is
advisory.

---

## 12. Local development

`make dev` brings up the whole thing: Postgres, MinIO, Alembic to head, the
FastAPI monolith, the Go control plane, a worker, and two nginx containers
standing in for the Cloudflare edge and for the bucket's public origin. It waits
until every tier is genuinely ready rather than merely started, because "compose
returned" and "you can sign in" are minutes apart on a first run.

`scripts/local_worker.py` is what makes the stack able to finish anything: with
no Runpod credentials the control plane builds no dispatcher, so everything it
admits stops at its first hop. The worker reads the queue tables directly —
which a real worker must never do, and which is fenced behind the isolation
policy inside the class that holds the connection string — and reports verdicts
over the same `/internal/*` callbacks Runpod would, so the guarded transitions and
the retry semantics are exercised rather than bypassed.

`scripts/local_acceptance.py` drives a job per module through the edge against a
running stack. `docs/validation-2026-08-29.md` is the record of that run.

---

## 13. Failure behaviour and observability

**Structured logs, and nothing else yet.** The Go process logs JSON to stdout
through `log/slog`. There is no metrics endpoint, no tracing, and no dashboard;
v1.0's observability and SLO section describes a system that was monitored
differently and none of it was carried across. This is the largest genuinely
unaddressed area in the rebuild.

**What the system does when a part is missing**, which is the useful half of
this section today:

| Missing | Behaviour |
|---|---|
| Worker platform | Jobs and media tasks are admitted and stay `pending`; the reconciler is not started, because there is nothing to re-dispatch to |
| A callback | The reconciler's sweep re-dispatches after the grace period in §7.5 |
| The database | `/health/ready` reports 503 with a reason, and the edge sees it |
| A schema the build does not know | 503 from both tiers, deliberately, rather than serving against a schema they disagree with |
| The bucket | Downloads stay with Python; a job that cannot store its result fails with a readable reason |
| Model weights | The module fails as a job with the reason visible in the UI, not as a worker that refuses to start and explains nothing |

That last row is a deliberate choice for local development and a deliberate
*non*-choice in production, where the `on_start` gate does refuse to claim work
with the wrong weights.

---

## 14. Capacity and limits

The targets are v1.0's and have not moved: thirty concurrent users, video up to
120 seconds and 300 MB, up to 20 files per batch in the UI, 24-hour retention of
uploads and results.

What the code enforces today:

| Limit | Value | Variable |
|---|---|---|
| Video size | 300 MB | `HIDEVIDEO_MAX_VIDEO_SIZE_MB` |
| Image size | 20 MB | `ADVERSARIAL_VIDEO_MAX_IMAGE_MB` |
| Active jobs per user | 2 | `HIDEVIDEO_MAX_ACTIVE_JOBS_PER_USER` |
| Pending jobs, globally | 100 | `HIDEVIDEO_MAX_PENDING_JOBS_GLOBAL` |
| Incomplete uploads per user | 3 | `HIDEVIDEO_MAX_INCOMPLETE_UPLOADS_PER_USER` |
| Stored bytes per user | 5000 MB | `ADVERSARIAL_VIDEO_MAX_STORAGE_MB` |
| Upload retention | 24 h | (not settable) |
| Multipart part size | 16 MiB | `HIDEVIDEO_MULTIPART_PART_BYTES` |
| Presigned URL lifetime | 1800 s | `HIDEVIDEO_MULTIPART_URL_TTL_SEC` |

**None of these numbers has been tested at scale.** The 30-user burst test
exists as `scripts/load_test_30_users.py` against the old stack and has not been
adapted or run against this one. Cost per job, GPU-seconds per module and cold
start are all unmeasured, because they can only be measured on Runpod.

---

## 15. What is still Python, and the decommission that has not started

Nothing has been decommissioned. The FastAPI web tier, the Cloudflare Tunnel and
`deploy/systemd/*` are all still live. The legacy chunked upload stays while the
legacy pages do, and `frontend/` was never moved behind an admin flag — the
Worker has no `legacy` route.

The SPA ships a service-worker tombstone that dismantles the old one, which is
what makes leaving the legacy pages in place safe for a user who has visited
before.

"The workers are the only Python" is not yet true and cannot be until the
decommission. What a test can enforce today is the *direction* of dependency,
not the size of the other side, and `tests/test_engine_boundary.py` does that.

---

## 16. Known gaps and open decisions

**A `blocked` verdict has nowhere to go.** HV5 can refuse media outright — a
terminal decision with no output. The schema has had the state since 0009 and
the API returns it, but the worker callback surface is progress, complete and
fail. `engine/runpod_handler.py` does not notice at all and reports
`pipeline_output_missing:/tmp/...`, which tells the user nothing about why their
upload was refused. The fix is a `POST /internal/jobs/{id}/blocked` and a
`Block` on `jobs.Store` guarded the way `Fail` is.

**The Fly hostname answers from the internet.** The eight `/internal/*`
callbacks are off the public hostname and off the WAF's path, but not
unreachable. Closing it needs Fly private networking or a Worker-injected secret
header; `deploy/cloudflare/README.md` lays out both. This is a decision, not
work.

**The schema cannot say "required".** `hv4_target_text` is conditionally
required and the form has no way to express that, so the SPA cannot stop the
submit and the user gets a 422. The hint now says the field is required; a
`Required` field on the schema and client enforcement is the real fix.

**The DB-less worker runtime lives in `engine/runpod_handler.py`**, which imports the
Runpod SDK at module scope, so nothing without a Runpod install can import it —
including `scripts/local_worker.py`, which therefore carries a second copy of
the job and validation glue. Payload-shape tests stop the two drifting silently.
Moving that runtime into an SDK-free engine module would let both callers share
it.

**`run_pipeline` returns two output keys**, `output_video` or `output_image`,
and all three runners reconstruct the same thing from it.

**No metrics, no tracing, no SLOs.** §13.

**Nothing has been deployed.** Every item above that needs a deployment to
resolve — cost, cold start, the billing shadow diff, desktop pairing behind a
non-local control plane, the burst test — is blocked on accounts and credentials
rather than on code.

---

## 17. Change control for this document

This is a record, not a plan. The plan and its progress log are
`docs/plans/rebuild-spa-go-runpod.md`; where the two disagree the tree wins and
this file is wrong.

Change it in the same commit as the thing it describes, and prefer deleting a
paragraph to qualifying it — a document of record earns its authority by being
correct, and the fastest way to lose that is a section that describes something
the code stopped doing. The five documents in §0 own their subjects; if a fact
belongs to one of them, put it there and link to it from here.
