# Code-level blockers found by the deployment research critic

Not documentation gaps. Each of these means some part of the deployment could
never have worked, and each was verified against either the shipped vendor SDK
or this repository's own source.

## 1. Beam readiness gates cannot resolve — every gated pool crash-loops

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

`process_cpu`, `validate_upload` and `media_task_cpu` all declare
`app="hidevideo-cpu"`. Needs a distinct `name=` per queue or they land on one
deployment.

## 3. No `secrets=` or `env=` on any decorator

Workers read `HIDEVIDEO_API_BASE_URL`, `HIDEVIDEO_INTERNAL_API_TOKEN` and the
`R2_*` credentials from the environment (`ObjectStore.from_environment()`,
`MediaTaskCallback`, `HttpCallbackProgressSink`). Nothing puts them there.

## 4. boto3 is missing from all three images

`engine/storage/object_store.py` builds an S3 client; the three `Image(...)`
python_packages lists do not include boto3.

## 5. GPU max_containers oversubscribes the plan's concurrency cap

`process_cuda` max 4 + `media_task_cuda` max 2 + `process_whisper` max 2 = 8
GPU containers against a documented 5-GPU cap on the entry plan.

## 6. The Supabase root CA is not in the Go image

`go/Dockerfile` is distroless and COPYs no certificate; the config layer
requires a non-empty `PGSSLROOTCERT` for `sslmode=verify-full`. As shipped, the
binary cannot reach Postgres.

## 7. The Fly build context recipe fails on this repo

There is no root `go.mod`; `go/Dockerfile` does `COPY go.mod go.sum ./`,
`COPY cmd/`, `COPY internal/` — all context-relative. `[build] dockerfile =
"go/Dockerfile"` with a repo-root context fails on the first COPY. `[build]` has
no context key (verified against Fly's current reference), so the fix is the
positional argument: `fly deploy ./go --config ../fly.toml`.

## 8. Two Origin checks break behind an edge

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

`config.ExpectedRevision` is compared with `==`. Migrating to 0012 makes every
running 0011 binary unready and 503 all traffic; deploying an 0012 binary before
the migration does the same in reverse. And migrations cannot run as a Fly
release command, because Alembic lives in the Python image and the Go image is
distroless with no Python.

This is the single most likely way a first deploy never goes green: the operator
sees a running machine, a passing `/health/live`, and every API call returning
503, and starts debugging Cloudflare and the cookie — the wrong two layers.

DECISION NEEDED: keep exact equality and document a lockstep window, or relax to
"at least", which allows expand/contract. Relaxing changes a safety property, so
it is the owner's call — but the guide must state which one is true.

## 11. `HIDEVIDEO_MODEL_RELEASE` is set nowhere, so every pipeline pool fails closed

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
