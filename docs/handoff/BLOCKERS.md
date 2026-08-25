# Code-level blockers found by the deployment research critic

Not documentation gaps. Each of these means some part of the deployment could
never have worked, and each was verified against either the shipped vendor SDK
or this repository's own source.

## Status

Every item below was re-checked against the tree afterwards, and each carries
the result inline. Two of the eleven turned out to be already addressed: they
were written from one file each and did not account for what `fly.toml` does,
which is a reminder that a blocker found by reading a file is a claim about the
file, not yet about the deployment.

All thirteen are now closed. The last three were decisions rather than repairs
and were taken by the owner: relax the revision gate to "at least", keep
`/internal/*` off the public hostname, and make the allowed origin explicit.

| # | What it was | Status |
|---|---|---|
| 1 | `on_start` closure cannot resolve | **fixed** — `2c0da52` |
| 2 | cpu deployments collide onto one name | **fixed** — `2c0da52` |
| 3 | no `secrets=` or `env=` anywhere | **fixed** — `2c0da52` |
| 4 | boto3 in no image | **fixed** — `2c0da52` |
| 5 | GPU pools oversubscribe the plan | **fixed** — `2c0da52` |
| 6 | Supabase root CA not in the Go image | **already addressed** — see the item |
| 7 | Fly build context recipe fails | **already addressed** — see the item |
| 8 | two Origin checks break behind an edge | **fixed** — `0e473c7` |
| 9 | `/internal/*` is not proxied | **fixed** — the edge exists and withholds it |
| 10 | revision gate is exact equality | **fixed** — `0e473c7`, by decision |
| 11 | `HIDEVIDEO_MODEL_RELEASE` set nowhere | **fixed** — `2c0da52` |
| 12 | `torch` and `PIL` missing from images that import them | **fixed** — `2c0da52` |
| 13 | nothing points at the mounted model volume | **fixed** — `2c0da52` |

Items 12 and 13 are new, found while fixing the others and written up at the
end of this file. Both are the same class as 1 and 11 — a worker that cannot
start — and neither was in the original eleven.

`tests/test_beam_deployment.py` is what keeps 1 through 5 and 11 through 13
fixed. It reads `engine/beam_app.py` with `ast` rather than importing it, which
is the only way to check any of this in CI, and each of its checks was verified
by reintroducing the blocker it covers.

## 1. Beam readiness gates cannot resolve — every gated pool crash-loops

**FIXED** in `2c0da52`. Three module-level `on_start_cpu` / `on_start_cuda` /
`on_start_whisper` functions now delegate to `_prepare_pool`, and
`tests/test_beam_deployment.py` asserts every `on_start=` argument is a bare
name that resolves to a module-level function — a call expression there fails
the test. The cwd edge is written into the comment on those functions and into
`fly.toml`'s deploy invocation.

`engine/beam_app.py` passes `on_start=_on_start("cpu")`, where `_on_start`
returns a nested function named `_start`. Beam's SDK serializes the hook as
`<module>:<func.__name__>` — verified in beta9 `sdk/src/beta9/abstractions/base/runner.py`:

    module_file = os.path.relpath(module.__file__, start=os.getcwd()).replace("/", ".")
    setattr(self, attr, f"{module_name}:{func.__name__}")

So it serializes `engine.beam_app:_start`, and `_start` is not a module-level
attribute — confirmed by AST: module-level functions are `_validate_upload`,
`_progress_sink`, `_output_path`, `_stage_face_reference`, `_run_job`,
`_on_start`, `process_cpu`, `validate_upload`, `media_task_cpu`,
`media_task_cuda`, `process_cuda`, `process_whisper`. No `_start`.

FIX: three module-level `on_start_cpu` / `on_start_cuda` / `on_start_whisper`
functions delegating to a shared helper. Add a test that asserts every
`on_start=` argument names a module-level function, so the closure cannot come
back.

SECOND EDGE: the serialized module path is derived from the deploy-time working
directory, so the guide must pin the cwd of `beam deploy`.

## 2. Three cpu deployments collide onto one name

**FIXED** in `2c0da52`. All six queues carry a distinct `name=`, and the test
asserts both that every queue has one and that no two share it. Worth recording
what the SDK actually does, since the item did not say: without `name=` and
without `--name`, `deploy()` stops with "You must specify an app name" rather
than silently merging — and the two cuda queues had the same problem, not just
the three cpu ones.

`process_cpu`, `validate_upload` and `media_task_cpu` all declare
`app="hidevideo-cpu"`. Needs a distinct `name=` per queue or they land on one
deployment.

## 3. No `secrets=` or `env=` on any decorator

**FIXED** in `2c0da52`. `_WORKER_SECRETS` names all seven variables and every
queue takes the whole list; `_MODEL_ENV` carries the two the gated pools need.
The test derives what must be declared rather than restating it: every indexed
`os.environ[...]` read in the module, plus the R2 names `get_r2_settings()`
itself lists, have to appear in `_WORKER_SECRETS`, and every name there has to
appear in `.env.example`.

Workers read `HIDEVIDEO_API_BASE_URL`, `HIDEVIDEO_INTERNAL_API_TOKEN` and the
`R2_*` credentials from the environment (`ObjectStore.from_environment()`,
`MediaTaskCallback`, `HttpCallbackProgressSink`). Nothing puts them there.

## 4. boto3 is missing from all three images

**FIXED** in `2c0da52`. All three images install boto3 and imageio-ffmpeg. One
correction to the mechanism: `engine/storage/object_store.py` imports boto3
inside `_build_client`, not at module level, so its absence surfaced as every
task failing rather than as a container that would not start — which is the
slower way to find out, not the faster one. The whisper image had no ffmpeg of
any kind either, which `engine/audio/asr_attack.py` shells out to before whisper
sees a waveform.

`engine/storage/object_store.py` builds an S3 client; the three `Image(...)`
python_packages lists do not include boto3.

## 5. GPU max_containers oversubscribes the plan's concurrency cap

**FIXED** in `2c0da52`. 3 + 1 + 1 = 5, with the pipeline pool taking the
largest share because its tasks are the only ones measured in minutes. The test
sums `max_containers` across every queue that declares a `gpu=` and fails over
the cap.

`process_cuda` max 4 + `media_task_cuda` max 2 + `process_whisper` max 2 = 8
GPU containers against a documented 5-GPU cap on the entry plan.

## 6. The Supabase root CA is not in the Go image

**ALREADY ADDRESSED** — this one is stale, and it was written by reading
`go/Dockerfile` alone. The certificate does not need to be in the image, because
Fly installs files into a machine independently of the build:

```toml
[[files]]
  guest_path = "/etc/ssl/supabase/prod-ca-2021.crt"
  local_path = "../deploy/fly/prod-ca-2021.crt"
```

That stanza is in `fly.toml`, the `[env]` block there sets
`PGSSLROOTCERT = "/etc/ssl/supabase/prod-ca-2021.crt"` and
`PGSSLMODE = "verify-full"`, and `deploy/fly/prod-ca-2021.crt` is committed and
is the genuine *Supabase Root 2021 CA*, valid to 2031-04-26. `deploy/fly/
README.md` also documents the `secret_name` variant for a deploy that would
rather not depend on the checkout. No change was needed, and one attempted
alternative — accepting the certificate as PEM text in an environment variable —
was reverted: it added a second way to replace the database's trust roots to
close a gap that was not open.

`go/Dockerfile` is distroless and COPYs no certificate; the config layer
requires a non-empty `PGSSLROOTCERT` for `sslmode=verify-full`. As shipped, the
binary cannot reach Postgres.

## 7. The Fly build context recipe fails on this repo

**ALREADY ADDRESSED** — stale in the same way, and it reached the right
conclusion. `fly.toml` opens with that exact invocation, `fly deploy ./go
--config ../fly.toml --remote-only`, and explains why `[build]` names neither a
dockerfile nor an ignorefile: there is no spelling correct from both
directories. `.github/workflows/deploy.yml` uses the same line, which is part of
why it exists.

There is no root `go.mod`; `go/Dockerfile` does `COPY go.mod go.sum ./`,
`COPY cmd/`, `COPY internal/` — all context-relative. `[build] dockerfile =
"go/Dockerfile"` with a repo-root context fails on the first COPY. `[build]` has
no context key (verified against Fly's current reference), so the fix is the
positional argument: `fly deploy ./go --config ../fly.toml`.

## 8. Two Origin checks break behind an edge

**FIXED** in `0e473c7` — and the failure is worth stating more carefully than
the item does, because the correction changes what to look for.
Cloudflare forwards the *original* Host to the origin — that is what "not
possible to set the Host header to specify a host outside of your zone" means —
so for a browser reaching the public hostname, `r.Host` is that hostname, the
`Origin` matches it, and both checks pass. What is actually wrong is that their
correctness rests on an invariant nothing in this repository enforces: any edge
that fetches the origin by its `*.fly.dev` name instead of passing the request
through — a Pages Function doing `fetch(flyURL, request)`, for one — makes
`r.Host` the Fly hostname while `Origin` stays the public one, and then every
admin mutation 403s and every WebSocket upgrade is refused.

The fix is the explicit allowed-origin setting the item asked for, and the
configuration it hardens against is no longer hypothetical: `deploy/cloudflare/`
now exists and is a Worker, which fetches the origin by its `*.fly.dev` name
because `fetch()` derives Host from the URL and Origin Rules' DNS-record override
is Enterprise-only. Without the setting this edge would have refused every admin
mutation and every socket upgrade on its first request.

`ADVERSARIAL_VIDEO_ALLOWED_ORIGINS` carries it — the variable the Python stack
already uses for the same question, which `config.go` already validated in local
isolation mode without anything reading it in production, and which
`deploy/fly/README.md` had already nominated. Entries are normalised at load to
the `scheme://host` form a browser sends and `httpapi.originAllowed` is the one
comparison both call sites make. Unset, the old host-to-host comparison still
applies, so it is a hardening step rather than a flag day.

One asymmetry survives on purpose: a request with no Origin is refused for an
admin mutation and allowed for a socket upgrade, which is gorilla's default. Only
a browser can be made to issue a request its user did not intend, and a browser
always sends Origin on a handshake.

- `go/internal/httpapi/progress_stream.go` keeps gorilla's default
  `CheckOrigin`, which compares Origin to Host.
- `go/internal/httpapi/admin.go` does `parsed.Host == r.Host` for every admin
  mutation, and refuses a missing Origin.

Behind Cloudflare the Host is the public hostname and the origin server is
`*.fly.dev`. Cloudflare CANNOT fix this at the edge — verified:
"it is not possible to set the Host header to specify a host outside of your
zone", and `resolveOverride` is ignored across zones. So it must be fixed in Go,
with an explicit allowed-origin setting.

## 9. `/internal/*` is not proxied, so callbacks vanish

**FIXED**. The recommendation was taken: the callbacks stay off the public
hostname. `deploy/cloudflare/` is a Worker whose
`run_worker_first` names `/api/*` and `/ws/*` and nothing else, so a request for
one of the eight callbacks through the public hostname is answered by the asset
layer and never reaches Fly. The workers post to the Fly hostname instead, which
`engine/beam_app.py`'s `_WORKER_SECRETS` comment already documented.

The route list is written twice — `run_worker_first`, and `GO_PATHS`/
`PYTHON_PATHS` in `worker.js`, which refuses anything else — because a mistake in
one of them should not be enough to publish a state-changing route.
`tests/test_cloudflare_edge.py` checks that the two agree, that neither grew an
`/internal` entry, and that every route the Go server registers outside
`/internal/` and `/health/` is one the edge admits. The deploy workflow's last
step asserts the same thing against the live hostname.

What this does **not** do, and `deploy/cloudflare/README.md` says so plainly: the
Fly hostname still answers from the internet, so those eight routes are off the
public hostname and off the WAF's path but not unreachable, and
`HIDEVIDEO_INTERNAL_API_TOKEN` is the only thing protecting them. Closing that
needs Fly private networking or a Worker-injected secret header, and both are
decisions rather than settings. It is the next thing to decide about the edge.

Eight routes sit outside `/api` and `/ws`:
`/internal/jobs/{id}/progress|complete|fail`,
`/internal/uploads/{id}/validated|rejected`,
`/internal/media-tasks/{id}/complete|fail`,
`/internal/workers/{worker_id}/models`, plus the two `/health/*`.

A proxy rule covering only `/api/*` and `/ws/*` sends every worker callback to
the static asset layer. Progress is best-effort so it fails silently; the
completion and validation callbacks are the ones that move state, so jobs finish
on the GPU and stay `processing` until the reconciler expires them.

Either keep the callbacks off the public hostname entirely (workers post to the
Fly hostname directly) or proxy `/internal/*` too. The first is better: those
routes should never be publicly reachable.

## 10. The revision gate is exact equality, which makes rollback a deadlock

**FIXED** in `0e473c7`, by decision: relaxed to "at least this revision".

`config.ExpectedRevision` is compared with `==`. Migrating to 0012 makes every
running 0011 binary unready and 503 all traffic; deploying an 0012 binary before
the migration does the same in reverse. And migrations cannot run as a Fly
release command, because Alembic lives in the Python image and the Go image is
distroless with no Python.

Both stacks now compare "at least", numerically, falling back to exact equality
for a pair of revisions that cannot be ordered — which also keeps a missing
`alembic_version` row out of service rather than reading it as revision zero. The
condition that makes it safe is that migrations are additive, and it is written
where an operator meets it: a "Migrations are additive" section in
`deploy/fly/README.md` with the expand/contract steps, and the rollback section
above it, which is now a list of three annoyances instead of an outage.

This is the single most likely way a first deploy never goes green: the operator
sees a running machine, a passing `/health/live`, and every API call returning
503, and starts debugging Cloudflare and the cookie — the wrong two layers.

DECISION NEEDED: keep exact equality and document a lockstep window, or relax to
"at least", which allows expand/contract. Relaxing changes a safety property, so
it is the owner's call — but the guide must state which one is true.

## 11. `HIDEVIDEO_MODEL_RELEASE` is set nowhere, so every pipeline pool fails closed

**FIXED** in `2c0da52`, together with item 1 as the item said it had to be.
The read is indexed now, so an unset variable stops the container by name
instead of arriving at the gate as `active_release_mismatch`. It must not
default to the manifest's own release either, which is the tempting repair: the
comparison exists because the release and the image are set independently, so a
default read off the manifest compares it to itself and can never fail. The
variable is documented in `.env.example` and the test requires that.

Found by a verification agent in the `local-dev` group that was interrupted
before returning its verdict; verified independently afterwards.

`engine/beam_app.py:367` reads it with an empty default:

    release = os.environ.get("HIDEVIDEO_MODEL_RELEASE", "")

and the variable appears nowhere else in the repository — not in `.env.example`,
not in any compose file, not in any runbook. `engine/models/worker_readiness.py:96`
then does:

    if not active or active["release"] != manifest.release:
        return WorkerReadiness("blocked", manifest.release, errors=("active_release_mismatch",))

against `packaging/model_manifest.json`'s release. So the readiness gate blocks,
`_on_start` raises `model_readiness_blocked:...`, and the container never claims a
task. The gate is attached to `process_cpu`, `process_cuda` and `process_whisper`,
so every job dispatched by `POST /api/process` sits `queued` until the reconciler
re-dispatches it into the same wall. Only `validate_upload` and `media_task_cpu`,
which carry no `on_start`, would run.

This compounds blocker 1: fixing the closure serialization is not enough on its
own, because the gate the closure runs would still fail. Both have to be fixed
together, and the variable has to be documented as a required worker secret.

## 12. Two images could not import the module they exist to run

Found while fixing 1 through 5, and the same class of failure: a container that
never claims a task. **FIXED** in `2c0da52`.

Importing `engine.beam_app` reaches `torch` at module level —

    engine.beam_app -> engine.pipeline.orchestrator
                    -> engine.pipeline.classifier
                    -> engine.models.yolo_wrapper -> import torch

— and `PIL` through `engine.core.media_inspection -> engine.core.image_safety`.
Beam imports the module in every container to find the handler, so this is not
a runtime path that some pools avoid. The cpu image declared no torch and the
whisper image no pillow, so containers of both failed before doing anything.

The comment this file's predecessor carried, that "the whole point of splitting
these three queues is that the cpu pool never pulls in CUDA", was therefore only
half true, and the half that was false is the one that mattered:
`HttpCallbackProgressSink` subclasses `ProgressSink` from that same orchestrator,
so the import cannot be deferred into the handlers without moving `ProgressSink`
into a module of its own. What the split can buy is avoiding the *CUDA build* of
torch, not avoiding torch, so the cpu image now installs it from PyTorch's cpu
index and the two GPU images keep the PyPI one — a cpu-only wheel on a pool that
asks for an RTX 4090 does not fail, it runs on the CPU of a container being
billed for a GPU, which is a mistake that shows up on an invoice rather than in
a log. There is a test for that too, because it is a mistake this repair made
once before it was caught.

FOLLOW-UP, not a blocker: moving `ProgressSink` out of the orchestrator would let
`validate_upload` and `media_task_cpu` run an image with no torch at all, which
matters because validation sits on the critical path of every upload. Left
undone deliberately — it is an engine refactor, not a deployment fix.

## 13. Nothing pointed at the mounted model volume

**FIXED** in `2c0da52`. The three pools mounted a `Volume` at
`/data/model_weights` and no environment variable named it, so the two halves of
the model cache went to two other places, neither of them the volume:

- `prepare_worker_models` writes under `ADVERSARIAL_VIDEO_MODEL_DIR`, defaulting
  to `/var/lib/hidevideo/models` (`engine/models/worker_readiness.py:90`).
- every loader resolves through `engine/core/model_paths.py`, which without that
  variable falls back to `~/.cache/{whisper,clip,torch,yolo}`.

So the readiness gate would have downloaded every artifact on every cold start,
into a directory the pipeline then does not read. And `MODEL_OFFLINE_REQUIRED`
was unset, which turns `assert_offline_artifact` from a raise into a returned
missing path and lets the loaders fetch weights from a public provider at run
time — the exact thing the manifest and the gate exist to prevent.

One constant now feeds both the `Volume(mount_path=...)` and the environment
variable, so they cannot drift; the test asserts they agree and that the offline
switch is on.

---

## How these were found, and what it says about the rest

Blockers 1 and 11 are both in `engine/beam_app.py`, both are showstoppers, and
neither is visible from any test in the repository — the Beam decorators only run
at import time, and `tests/test_beam_app.py` skips entirely when `beam-client` is
not installed, which is the case in CI.

That is the actual lesson: the worker deployment has no test that would fail if it
could not start. A test asserting every `on_start=` argument is a module-level
function, and one asserting every environment variable the workers read is either
documented in `.env.example` or has a safe default, would have caught both.

Both of those tests now exist, in `tests/test_beam_deployment.py`, along with
the ones for items 2 through 5, 12 and 13. Two things that file had to get right:

It reads the source with `ast` and imports nothing. That is not a stylistic
choice — importing `engine.beam_app` is what CI cannot do, so a test that
imports it is a test that skips exactly where these invariants live.

And the check that would have caught item 12 is not a list of packages to
compare against. It computes, from the source, the third-party packages reached
while the module is being imported — following this repository's own modules,
counting module-level and class-level imports and not function-level ones — and
requires every image to install all of them. A hand-written list would have had
`torch` in it only if someone already knew, which is the knowledge that was
missing.

Each check was verified by reintroducing the blocker it covers and confirming
which test fails; thirteen mutations, thirteen caught.
