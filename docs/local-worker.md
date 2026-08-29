# The local worker

A worker for a machine with no Beam account, so the local stack can finish a
job.

## Why it has to exist

The Go control plane dispatches work; it never performs it. Dispatch needs Beam
credentials, and no local machine has any, so `main.go` logs *"no worker
platform configured"* and never builds a dispatcher. Everything the control
plane admits then stops at its first hop:

| What the user did | What the control plane wrote | What was supposed to happen next |
|---|---|---|
| Finished an upload | `uploads.multipart_state = uploaded_unverified` | A worker probes the bytes and posts a verdict |
| Pressed process | `jobs.state = pending` | A worker claims it and runs the pipeline |
| Asked to compress or rescale | `media_tasks.state = pending` | A worker re-encodes and posts a result |

None of the three ever happens, and the reconciler that would normally notice
is itself only started when a dispatcher exists — correctly, since there is
nothing to re-dispatch to, but it means nothing local sweeps either. So an
upload never becomes `available`, which means it can never even become a job,
which means the local stack cannot complete a single unit of work. It is not
slow; it is silent. Nobody can see their own change work.

`scripts/local_worker.py` is the missing dispatcher and the missing worker at
once. It covers all three kinds, because covering only jobs would leave uploads
stuck before they could become jobs.

### Which of the three the local stack can actually hand it

Two of them. Measured against a running `make dev` stack rather than read off
the table above, which describes the contract and not what a local machine can
reach:

| Kind | Reachable locally | Why |
|---|---|---|
| Jobs | **Yes** | `POST /api/process` admits `pending` and dispatches only if a dispatcher exists. |
| Media tasks | **Yes**, since the registration stopped being gated on Beam | The three routes are registered wherever there is a database; a task with nowhere to be pushed is admitted `pending`. |
| Upload validation | **No** | Nothing on a local stack writes `uploaded_unverified`. |

The third one is worth spelling out, because the worker covers it and the code
is exercised only by its tests. `uploaded_unverified` is written by
`POST /api/multipart/{id}/complete`, and the multipart routes are served only
when `HIDEVIDEO_DIRECT_R2_UPLOAD` is on — which
`engine/environment_policy.py` refuses in a local environment, since it would
mean a browser holding presigned credentials for a bucket. So the SPA reads
`direct_r2_upload: false` from `/health/ready`, chooses the chunked transport,
and that path validates inside the FastAPI request and publishes the upload
`available` in one step. Locally an upload is never in a state a worker could
be given.

That is the isolation policy working, not a gap to close: turning the flag on
to exercise the branch would be turning off the thing the policy is for. What
it means in practice is that `claim_validation` and `run_validation` are
covered by `tests/test_local_worker.py` and by nothing else until there is a
deployment, and a change to either should be read with that in mind.

## Running it

It needs the compose network, because `compose.local.yml` publishes no database
port and its contract test asserts that the web container is the only published
port. So the worker runs as a container on that network rather than on the host,
and `compose.local-worker.yml` is a **merge overlay** on the local stack — it
declares one service and nothing else, and is always used as a second `-f`:

```sh
python scripts/hidevideo_local.py start          # the stack, migrated
export HIDEVIDEO_INTERNAL_API_TOKEN=any-string   # the same one hv-go-api has
# ...and the Go control plane, per deploy/local-edge/README.md

docker compose --env-file .env.local \
  -f compose.local.yml -f compose.local-worker.yml \
  up -d --build local-worker

docker compose --env-file .env.local \
  -f compose.local.yml -f compose.local-worker.yml logs -f local-worker
```

Used on its own it will not start: `local-db` and `local-object-init` are
`depends_on` targets defined in the other file.

Two variables carry the whole contract and both are easy to get wrong:

- **`HIDEVIDEO_API_BASE_URL`** must name the *Go* control plane
  (`http://hv-go-api:8080` by default, which is the container name
  `deploy/local-edge/README.md` requires). The FastAPI app on `:8000` serves no
  `/internal/*` route at all, so pointing this at it makes every verdict a 404
  and every piece of work silently unfinished.
- **`HIDEVIDEO_INTERNAL_API_TOKEN`** must be byte-identical to the one
  `hv-go-api` was started with. `requireInternalToken` fails closed, so a
  mismatch is a 401 per callback and again nothing finishes. It is in no file
  on purpose; export it once and use the same shell for both containers.

The compose file is JSON rather than YAML for the same reason the other two
compose files are: every compose file in this repository can be read with
`json.loads`, and `tests/test_local_compose_contract.py` depends on that for
`compose.local.yml`. The cost is that it cannot carry comments, which is why its
reasoning is here.

### Seeing whether it works, without waiting for a real job

```sh
docker compose --env-file .env.local -f compose.local.yml -f compose.local-worker.yml \
  run --rm local-worker python scripts/local_worker.py --once
```

`--once` takes at most one piece of work and exits, which is the fastest way to
tell "no work" apart from "work that failed". `--kinds uploads` narrows it
further; two processes with disjoint `--kinds` is how a long job is kept from
delaying validations, since one process does one thing at a time on purpose.

`scripts/local_worker.py` is not in the image — the `Dockerfile` copies only
`backend/`, `engine/`, `frontend/` and the model manifest — so the compose file
bind-mounts `./scripts` read-only. A change to the worker therefore needs only a
restart. A change to `engine/` needs a rebuild, exactly as it does for
`local-web`, which deliberately does not mount `engine/` either: a host mount on
one container and not the other would let the web tier and the worker run
different pipeline code from the same checkout, which is a worse bug than a
rebuild is a nuisance.

## The one thing here that does not resemble production

A Beam worker holds **no database credentials**. That is the constraint the whole
queue contract is built on (`docs/architecture/queue-contract.md`): the fleet
scales to zero and back, and a burst of containers each opening a connection
would exhaust the pool and take the control plane down with it. The enforcement
is not a code review — the worker images carry no credentials, so a worker that
tries to look something up cannot.

This worker needs to *find* work, and finding work means reading
`hidevideo.jobs`, `hidevideo.uploads` and `hidevideo.media_tasks`. So it holds
the credential a real worker must not, and that is the single respect in which
the local stack stops resembling the deployed one.

Discovering work without one was the preferred design and is not currently
possible. Every `/internal/*` route in `go/internal/httpapi` is a *verdict*
endpoint — six of them, all accepting a report about work whose id the caller
already knows. Everything that hands out work is session-authenticated user API,
which a worker has no session for. There is no endpoint a worker can ask *what
should I do next*.

### The endpoint that would make it credential-free

A long poll, whose payloads already exist:

```
POST /internal/work/next          Authorization: Bearer <internal token>
{"worker_id": "...", "pools": ["cpu"], "kinds": ["job","validation","media"],
 "wait_seconds": 30}

200 {"kind": "job",        "lease_seconds": 300, "work": <dispatch.Job>}
200 {"kind": "validation", "lease_seconds": 300, "work": <dispatch.ValidationTask>}
200 {"kind": "media",      "lease_seconds": 300, "work": <dispatch.MediaTask>}
204 nothing to do; poll again
```

`dispatch.Job`, `dispatch.ValidationTask` and `dispatch.MediaTask` in
`go/internal/dispatch/dispatch.go` are already exactly what a worker needs,
because they are what Beam is posted. Serving one of them over a pull endpoint
instead of pushing it is the whole change. The claim behind it would move the
same rows to the same states the same guarded statements already move them to —
`jobs.Store.MarkDispatched`, `mediatasks.Store.MarkDispatched`,
`uploads.Store.TouchValidation` — so the control plane stays the single writer,
and `scripts/local_worker.py` loses `DATABASE_URL` entirely along with its
environment gate.

It would be worth having beyond the local stack: a pull queue is also how a
self-hosted GPU box, or a cheaper provider than Beam, could join the fleet
without either being given a database credential.

### Until then: the gate

`require_local_environment` refuses to start outside
`HIDEVIDEO_ENVIRONMENT=local`, and the refusal is raised by
`WorkQueue.__init__` — the only thing in the file that holds a connection
string. Not merely by `main`: a gate in `main` is a gate an importer walks
around, and a worker that can be accidentally deployed is worse than one that is
loudly local-only. The gate then delegates to `engine/environment_policy.py`
rather than repeating its checks, so a local worker pointed at a production
database or bucket dies before its first read, and "local" cannot come to mean
two different things in two files.

## No GPU required

Nothing in the worker selects a device. `engine/core/device.py` does, and its
chain is CUDA, then Apple MPS behind a smoke test, then CPU, so a CPU-only
machine gets a slower run rather than a failure. What "slower" means differs
enormously by module, and it is worth knowing before assuming the worker has
hung:

| Module | Pool | On a CPU-only machine |
|---|---|---|
| `hide_video_2` | cpu | Fine. Metadata and visual-noise work, no model, no GPU expected even on Beam. |
| `hide_image_1`, `hide_image_2` | cpu | Fine. One frame through the adversarial engine; seconds to a minute. |
| `compress`, `rescale` (media tasks) | cpu | Fine. ffmpeg, and the image ships ffmpeg. |
| `hide_video_1`, `hide_video_3` | cuda | Works, slowly. Every frame through YOLO and CLIP with gradient steps; expect minutes per second of video. Use a short clip. |
| `hide_video_5` | cuda | Works, slowly, and streams rather than holding frames, so it is the kinder of the CUDA modules on a small machine. |
| `hide_video_4` | whisper | Works, slowly. Whisper on CPU is the slowest thing here. |
| `reference_face` (media task) | cuda | Works. One forward pass over one photo. |

Upload validation needs no GPU and no weights at all — it is a probe, which is
why `validate_upload` has no model volume on Beam either.

The CUDA and whisper modules do need their weights present. The worker does
**not** run the model-readiness gate `engine/beam_app.py` runs in `on_start`,
because that gate syncs artifacts from the bucket and the local bucket does not
hold them — locally they come from `scripts/seed_local_models.py` onto
`.local-data/model_weights`, which the worker mounts. The consequence is
deliberate: a module whose weights are missing fails as a job, with the reason
visible in the UI, rather than as a worker that refuses to start and explains
nothing to the person watching the browser.

## How the claim behaves

Verdicts go over the callbacks and never into the database, even though the
process is holding a connection and could write the row itself in one statement.
That would be faster and it would be wrong: a local worker that wrote job state
directly would exercise none of the guarded transitions, none of the
`applied: false` retry semantics and none of the payload decoding in
`go/internal/httpapi/internal_*.go`, so a callback bug would only ever be found
by a paying user. `tests/test_local_worker.py` compares every payload against the
json tags of the struct the Go handler decodes into, because
`DisallowUnknownFields` makes an extra key a 400 and a lost verdict, and a
missing key a zero value silently written to the row.

- **Jobs** are claimed `pending -> queued`, guarded on `state = 'pending'`,
  which is byte-for-byte what a real dispatch does. Promoting to `processing` is
  left to the first progress callback, so a broken progress callback shows up as
  a job that never leaves `queued` rather than being hidden. The second worker
  to reach a row gets zero rows affected and looks elsewhere.
- **Media tasks** are claimed the same way, and `attempts` is bumped by the same
  statement, so the schema's cap of 10 is the natural ceiling on re-claims.
- **Uploads** cannot be claimed exclusively: the schema has no in-flight state
  for a validation — an upload is `uploaded_unverified` until a verdict moves
  it — and inventing a `validating` state is a migration, which belongs to the
  control plane and not to a local aid. So the claim is the same optimistic
  compare-and-set on `updated_at` that `TouchValidation` performs. Two workers
  starting together are separated by it; one starting later duplicates the
  inspection, which is wasteful and harmless, because the inspection is
  deterministic and the control plane treats the second verdict as the no-op it
  already treats a Beam retry as. The pull endpoint above would fix this
  properly, with a lease.

Because no reconciler runs locally, the worker does one sweep of its own at
startup: work whose `external_task_id` starts `local-worker:` and which has been
untouched for longer than `--recover-after` (an hour by default) goes back to
`pending`. Scoped that way it can never reach a job a real dispatcher handed to
Beam, and it runs once rather than on a timer because a CPU-only pipeline stage
can legitimately be silent for a long time and a sweep running alongside the
work it is judging would eventually snatch a job from a worker that was fine.
Killing the worker mid-pipeline is therefore recoverable, but not instantly: the
job it was running is claimed until the sweep, or until you set it back by hand.

## Known gaps, in the order they are worth fixing

1. **`/internal/work/next`.** Described above. It removes the database
   credential from this worker, and with it the environment gate and every
   caveat in this document about the claim.

2. **A `blocked` verdict has nowhere to go.** HV5's content screening can refuse
   media outright: a terminal decision with no output. The schema has had the
   `blocked` job state since migration 0009, but no callback can reach it — the
   worker surface is progress, complete and fail. `engine/beam_app.py` does not
   notice at all and reports `pipeline_output_missing:/tmp/...`, which tells the
   user nothing about why their upload was refused. The local worker at least
   reports the reason code through `/fail`, so the message reads
   `content_policy_blocked`. The fix is a `POST /internal/jobs/{id}/blocked`
   taking `{"worker_id", "reason_code"}` and a `Block` on `jobs.Store` guarded
   the way `Fail` is, plus the same detection in `beam_app.py`.

3. **The DB-less runtime should not live in `engine/beam_app.py`.** That module
   imports the `beam` SDK at module scope, so nothing without a Beam install can
   import it — including this worker, which is why `run_job`, `run_validation`
   and the callback clients in `scripts/local_worker.py` are a second copy of
   code that already exists. The payload-shape tests stop the two copies
   drifting silently, but the real fix is to move `_run_job`,
   `_validate_upload`, `_output_path`, `_stage_face_reference`,
   `HttpCallbackProgressSink` and `UploadValidationCallback` into an engine
   module that imports no SDK, leaving `beam_app.py` as decorators over calls
   into it. The local worker would then shrink to work discovery.

4. **`run_pipeline` should return one output key.** It returns `output_video`
   or `output_image`, and all three runners — this one, `beam_app.py`'s
   `_output_path`, `runner.py`'s `_run_job_pipeline` — reconstruct the same
   thing from it. Normalising it in the orchestrator lets all three drop that
   code.

5. **The worker's home.** `scripts/local_worker.py` is where a local-only aid
   belongs today, next to `hidevideo_local.py` and `bootstrap_local.py`, and it
   keeps a database-reading process out of `engine/`, where nothing else has a
   connection string. Once gap 1 lands it stops being local-only — a
   credential-free pull worker is a *deployment* artifact, and it should move to
   `engine/pull_worker.py` and into the image, with `scripts/` keeping at most a
   thin launcher.
