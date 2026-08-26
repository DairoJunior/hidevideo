# Beam — the worker tier

The runbook for the six deployments `engine/beam_app.py` declares. Read that
file for *why* each queue is shaped the way it is; this one is what to type, in
what order, and what to do when it does not work.

Nothing here has been run. There is no Beam workspace attached to this
repository, so every command below comes from Beam's own documentation and from
the open-source engine the platform is built on (`beam-cloud/beta9`), by way of
`docs/handoff/deploy-research/04-target-beam-*.md`, which recorded them with
sources on 2026-08-25. Two things have been checked mechanically:
`tests/test_beam_deployment.py`, which holds the queues against the images and
the plan's limits, and `tests/test_beam_deploy_config.py`, which holds
`deployments.py` against both the worker and the Go dispatcher.

Two claims in it are stronger than the rest, because they were read out of the
`beam-client` package installed on this machine rather than out of prose: what
`retry_for` matches, and what `beam deploy` does with the file you point it at.
Both are cited where they are used.

## What these six are

Beam gives every decorated function its own deployment, its own invoke URL and
its own queue. `app=` groups them in the dashboard and separates nothing.

| Deployment | Handler | Profile | Ceiling | The control plane reads its URL from |
| --- | --- | --- | --- | --- |
| `hidevideo-process-cpu` | `process_cpu` | cpu | 8 | `HIDEVIDEO_BEAM_URL_CPU` |
| `hidevideo-validate-upload` | `validate_upload` | cpu | 8 | `HIDEVIDEO_BEAM_URL_VALIDATE` |
| `hidevideo-media-cpu` | `media_task_cpu` | cpu | 8 | `HIDEVIDEO_BEAM_URL_MEDIA_CPU` |
| `hidevideo-media-cuda` | `media_task_cuda` | RTX 4090 | 1 | `HIDEVIDEO_BEAM_URL_MEDIA_CUDA` |
| `hidevideo-process-cuda` | `process_cuda` | RTX 4090 | 3 | `HIDEVIDEO_BEAM_URL_CUDA` |
| `hidevideo-process-whisper` | `process_whisper` | RTX 4090 | 1 | `HIDEVIDEO_BEAM_URL_WHISPER` |

Three of them are not pipeline runs. `validate_upload` probes every completed
upload, `media_task_cpu` is compress and rescale, `media_task_cuda` is the
reference-face embedding — and only the last of those three is a model, which is
why it is the only one of the three behind the readiness gate.

The workers hold **no database credential**. They read and write the bucket and
they report state to `/internal/*` on the Fly app with a shared secret. That is
the whole of their access, and it is why `HIDEVIDEO_API_BASE_URL` must name the
Fly hostname directly: `/internal/*` is deliberately not routed at the public
edge, so a worker pointed at `hidevideo.pro` gets the 404 page from Cloudflare's
asset layer and every callback is lost.

## First deploy, from zero

### 1. Install the CLI and point it at the workspace

```sh
pip install beam-client              # or: uv tool install beam-client
beam config create default --token "$BEAM_TOKEN"
beam --version
```

The token comes from <https://platform.beam.cloud/settings/api-keys> and is
workspace-scoped: one token deploys and invokes all six. It lands in
`~/.beam/config.ini`.

The same token is what the Go app sends as `HIDEVIDEO_BEAM_TOKEN`. There is no
per-deployment credential to mint, so treat this one as production-grade: it can
deploy code as well as enqueue work.

### 2. Create the secrets

Seven, once per workspace, before the first deploy. `secrets=` on the decorator
is the only channel that puts a value into a container — an `env=` value is
written in the source, and a build-time `.with_envs()` does not survive into the
runtime container at all.

```sh
beam secret create R2_ENDPOINT_URL            "https://<account-id>.r2.cloudflarestorage.com"
beam secret create R2_BUCKET                  "hidevideo-media"
beam secret create R2_ACCESS_KEY_ID           "<r2 token id>"
beam secret create R2_SECRET_ACCESS_KEY       "<r2 token secret>"
beam secret create HIDEVIDEO_API_BASE_URL     "https://hidevideo-api.fly.dev"
beam secret create HIDEVIDEO_INTERNAL_API_TOKEN "<the same value Fly holds>"
beam secret create HIDEVIDEO_MODEL_RELEASE    "<the active release from packaging/model_manifest.json>"
```

Two of these are worth being exact about.

**`HIDEVIDEO_INTERNAL_API_TOKEN` must be byte-identical to the Fly secret of the
same name.** It is the only thing standing in front of the eight `/internal/*`
callbacks, which move job state. A mismatch is not subtle — every callback comes
back 401 and every job runs to completion and then reports nothing — but it is
also not visible from the worker side, which sees an HTTP error and no reason.

**`HIDEVIDEO_MODEL_RELEASE` is not a secret and is here anyway.** It is the
release the gated pools check their weights against, and it deliberately has no
default: reading it from `packaging/model_manifest.json` would compare the
manifest with itself, which is not a check. It is a secret because that is the
only channel Beam offers for a value an operator sets rather than a value the
source declares.

`deploy.sh` refuses to run if any of the seven is missing. That check is there
because a queue with no secrets deploys perfectly well and then fails every task
on its first line, and finding that out costs six image builds.

### 3. Deploy

```sh
deploy/beam/deploy.sh --print      # what it would do, no network
deploy/beam/deploy.sh              # all six
deploy/beam/deploy.sh cuda whisper # or a subset, by target
```

Run it from anywhere; it changes to the repository root itself, and that is not
tidiness. Beam serialises an `on_start=` hook as `<module>:<function name>`,
where the module half is `os.path.relpath(module.__file__, start=os.getcwd())` —
so a deploy run from `deploy/beam/` bakes in a module path that does not resolve
inside the container, and every gated pool crash-loops on its first cold start
rather than at deploy time.

From CI it is the same script: the `Deploy` workflow takes a `workers` input —
`skip` (the default), `all`, or a space-separated list of targets — and runs the
worker rollout after the migration and *before* the Fly rollout, because the Go
app is the thing that dispatches and should not be newer than what it dispatches
to. It is skipped by default because worker images change only when `engine/` or
an image pin changes, and a rollout that does not touch them should not spend six
image builds establishing that.

The volumes are created by the deploy that declares them; there is nothing to
create by hand. Beam volumes are shared across the whole workspace, which is why
there are three (`hidevideo-models-cpu`, `hidevideo-models-cuda`,
`hidevideo-models-whisper`) rather than one — the cpu pools have no business
syncing 1.5 GB of CUDA weights they will never load.

### 4. Wire the URLs into the control plane

`deploy.sh` prints the command. One `fly secrets set` with all of them, not six:
every invocation of that command restarts the machine.

```sh
fly secrets set --app hidevideo-api \
  HIDEVIDEO_BEAM_URL_CPU=https://hidevideo-process-cpu-<id>.app.beam.cloud \
  ... \
  HIDEVIDEO_BEAM_TOKEN=<the workspace token>
```

**Store the root URL, never the versioned one.** A deployment answers at both
`https://<name>-<id>-v3.app.beam.cloud` and `https://<name>-<id>.app.beam.cloud`;
the second always resolves to the latest version. Pin the first and the next
deploy will land, report success, and change nothing about what the control
plane actually invokes. `deploy.sh` strips the `-vN` label for exactly this
reason.

There is no health field that reports which targets are reachable — an
unconfigured pool is a job that stays `pending`, not an unready app — so the
confirmation is the boot line:

```sh
fly logs --app hidevideo-api | grep "dispatching to the task queue"
```

It lists the targets it can reach. Six is right. Fewer means a secret did not
land, and the missing one is whichever target is absent.

### 5. Warm one pool, and watch the weights land

The first cold start of a gated pool is the long one: `on_start` syncs the
release from R2 onto the volume before the container claims anything. Ask for it
deliberately rather than discovering it with a user's job:

```sh
curl -X POST https://hidevideo-process-cuda-<id>.app.beam.cloud/warmup \
  -H "Authorization: Bearer $BEAM_TOKEN"
```

Then check the volume has what it should:

```sh
beam ls hidevideo-models-cuda
```

Weights can also be pushed straight up — `beam cp ./weights beam://hidevideo-models-cuda/`
— which turns the first cold start into a checksum pass. Either way the gate
verifies size and SHA-256 against the manifest before it lets the container
serve, so a partial upload fails closed rather than producing wrong output.

One propagation caveat from Beam's own docs: a file written to a volume can take
**up to 60 seconds** to become visible to other containers. A second pool warmed
immediately after the first may still sync it itself. That costs time, not
correctness.

## The weights, and the release that has to match

Three environment values decide where weights come from, and all three are set
in `engine/beam_app.py` rather than by hand:

- `ADVERSARIAL_VIDEO_MODEL_DIR=/data/model_weights` — the mount. Without it the
  sync writes to `/var/lib/hidevideo/models` and the loaders read from
  `~/.cache/...`: two container-local directories, neither of them the volume,
  so every cold start re-downloads everything into a place the pipeline does not
  read.
- `MODEL_OFFLINE_REQUIRED=1` — the refusal. Without it a missing artifact is not
  an error; the loaders quietly fetch from a public provider at run time, which
  is the thing the manifest exists to prevent.
- `HIDEVIDEO_MODEL_RELEASE` — the pairing. The gate compares it with what the
  control plane reports as the active release, and refuses to serve on a
  mismatch.

Promoting a release is therefore two steps in one order: promote it in the admin
panel, then `beam secret modify HIDEVIDEO_MODEL_RELEASE <new>` and redeploy the
three gated pools so containers pick up the new value. Doing it the other way
round makes every gated pool report `active_release_mismatch` until the panel
catches up.

## What `retries=3` covers, and what the reconciler covers

Every queue declares `retries=3`, and on its own that does not mean what it
looks like. Beam's runner asks for a retry only when the raised exception's type
appears in `retry_for` — an exact match, `type(e) is err` in
`beta9/runner/taskqueue.py::retry_on_errors`, not `isinstance` — so with `retry_for` unset it covers container-level death alone:
an OOM kill, a SIGKILL, a heartbeat that stops. Every application exception is
terminal.

So `retry_for` names exactly one type: `CallbackDeliveryError`, from
`engine/callbacks.py`. That is raised when a verdict — a completion, a failure,
a validation result — could not be delivered to the control plane after the
worker's own retries, and it is the one failure where re-running the whole task
is the only way to find out whether the work landed. Everything else stays
terminal on purpose: an unreadable file fails the same way the second time, and
re-running a pipeline job to learn that again costs GPU minutes.

The list must not be widened. `Exception` in it would match *nothing*, because
no exception's type is `Exception`, while reading like a catch-all —
`tests/test_beam_deployment.py` fails if it grows past the one type.

Before that error is raised, the callback has already tried five times over
about fifteen seconds, which is enough to cross a Fly rollout without a task
retry. A refusal — a 401 from a wrong token, a 404 for a job that does not
exist — is not retried at all, at either level: it raises `CallbackRefused` and
fails the task immediately, because sending it again changes nothing except how
long it takes to notice.

**The Go reconciler is still the outer backstop**, and always was: it sweeps
`pending` at 2 minutes, `queued` at 5, `processing` at 30, and media tasks at 5
with a cap of three attempts. A container that dies without reporting anything
comes back through that sweep, not through Beam.

Two related numbers worth knowing before they surprise someone:

- A queued task expires after **2 hours** by default and is cancelled as
  `EXPIRED`. The reconciler re-dispatches a `queued` job after 5 minutes, so in
  practice it acts long before the TTL does — but a backlog deep enough to
  matter is one where both are firing.
- `max_pending_tasks` defaults to **100 and counts tasks in flight**, not merely
  waiting. Over that, `put` answers **429**. Each of the six queues gets its own
  100, and the control plane's own quotas sit in front of all of them.

## Concurrency, and the plan's cap

The Developer plan allows **5 concurrent GPU containers** and 30 CPU. The three
GPU queues sum to exactly 5 (1 + 3 + 1) and `tests/test_beam_deployment.py`
fails if they ever sum to more, because the excess does not queue politely: it
surfaces as `concurrency_limit_reached` with nothing in the task payload to say
so.

The pipeline pool holds the largest share because it is the only one whose tasks
are measured in minutes. If the plan's cap goes up, the first spare container
belongs there.

The three cpu queues sum to 24 against a 30 cap. GPU and CPU quotas are
separate, so a cpu burst starves nothing on the GPU side.

## Cost, in real numbers

Serverless billing is per-second and additive — GPU, plus CPU cores, plus RAM —
and there is **no charge for the cold start**: waiting for a machine and pulling
the image are both free. What is billed is `on_start`, the handler, and each
`keep_warm_seconds` second after it.

| Queue | Per second | Per hour of container life |
| --- | --- | --- |
| `process_cuda` (RTX 4090, 4 cores, 16 GiB) | ~$0.000275 | ~$0.99 |
| `process_whisper`, `media_task_cuda` (RTX 4090, 2 cores, 8 GiB) | ~$0.000233 | ~$0.84 |
| the three cpu queues (2 cores, 4 GiB) | ~$0.0000334 | ~$0.12 |

So a three-minute GPU job is about **five cents**, and an upload validation is
about a hundredth of one. Idle is genuinely zero: `min_containers=0` everywhere,
and volumes are free to 1 TB (then $0.021/GB/month).

The lever that matters is not the per-second rate, it is `keep_warm_seconds` —
10 on the pipeline pools, 30 on the two cpu queues that answer a waiting client.
Raising it trades money for latency directly.

## Reading logs, and the three shapes of failure

```sh
beam deployment list                      # id, name, active, version
beam logs --deployment-id <id>
```

**The container never starts.** The readiness gate is the usual cause: a release
mismatch, a missing artifact, or credentials that cannot reach R2. It shows as a
pool that accepts tasks and completes none, and the log line comes from
`_prepare_pool`.

**The task fails.** The handler reported it: `/internal/jobs/{id}/fail` carries
the reason and the job screen shows it. Nothing is lost.

**The task ran and nothing came back.** The callback did not land — a wrong
`HIDEVIDEO_API_BASE_URL`, a token mismatch, or the Fly app being down. The job
sits in `processing` until the reconciler's 30-minute sweep. This is the failure
worth checking `HIDEVIDEO_INTERNAL_API_TOKEN` for first.

## Rolling back

A deployment's older versions stay invokable at their own `-vN` URLs until they
are stopped, so the fastest rollback is to point the control plane at the
previous version explicitly:

```sh
fly secrets set --app hidevideo-api \
  HIDEVIDEO_BEAM_URL_CUDA=https://hidevideo-process-cuda-<id>-v7.app.beam.cloud
```

That is a deliberate pin and it stops the next deploy from taking effect for
that pool, so it is a stopgap with a note attached, not a resting state. The
clean version is to redeploy from the previous commit:

```sh
git checkout <previous> -- engine/
deploy/beam/deploy.sh cuda
```

`beam deployment stop|start|delete <id>` is how an old version stops answering
at all. Deleting one is irreversible and there is no reason to hurry.

## Why the machine that deploys needs torch installed

`beam deploy engine/beam_app.py:process_cpu` **imports the module**. The CLI
resolves `FILE:FUNCTION` through `load_module_spec`, which inserts the working
directory into `sys.path` and calls `importlib.import_module` on the path with
its separators turned into dots (`beta9/utils.py`, and
`beta9/cli/deployment.py` calls it) — so the decorator objects it then reads are
the ones this Python process built.

That means the deploy host needs everything `engine/beam_app.py` reaches at
import time, even though it never runs a model: `beam`, and `torch`, `cv2`,
`PIL`, `numpy` and `scipy` through the orchestrator and `media_inspection`.

Two ways to have that:

1. The project's own environment — `pip install -r requirements.txt` plus
   `engine/requirements-beam.txt`.
2. Only the import-time set, with the CPU build of torch:
   `pip install --index-url https://download.pytorch.org/whl/cpu torch==2.13.0`
   then `numpy scipy opencv-python-headless pillow beam-client`. This is what
   the GitHub Actions job does; it is the same import, an order of magnitude
   less download.

It is also the second reason the working directory matters. The module *name*
is derived from the path you type, so `engine/beam_app.py` typed from the
repository root is `engine.beam_app` — which is what the `on_start` hook's
serialised `<module>:<function>` has to resolve to inside the container.

## Changes needed outside this directory

- **`fly secrets set`** on the control plane, for the six URLs and the token —
  step 4 above. Nothing in this repository writes them.
- **`engine/beam_app.py`** is the source of truth for everything about a queue
  except its name-to-variable mapping. Adding a queue means adding it there and
  in `deployments.py`, and `tests/test_beam_deploy_config.py` fails until both
  are done.
- **`go/internal/config/config.go`** is where a new target's URL variable is
  read. The same test fails until it exists on both sides.
