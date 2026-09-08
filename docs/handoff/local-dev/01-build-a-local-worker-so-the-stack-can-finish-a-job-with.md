# build a local worker so the stack can finish a job with no Beam account

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `a1406eb04d63c7b63`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 166
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-a1406eb04d63c7b63.jsonl`
- **Superseded attempts** (same task, retried): `aaa9b353d2dcb0e3d`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `scripts/local_worker.py`
- `tests/test_local_worker.py`
- `compose.local-worker.yml`
- `docs/local-worker.md`

## Verification it actually ran

```
P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python && $P -m pytest tests/test_local_worker.py -q 2>&1 | tail -20
P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python && $P -m pytest tests/test_local_worker.py -q 2>&1 | tail -20
P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python && $P -m pytest tests/test_docker_context.py tests/test_local_compose_contract.py tests/test_next_local_com
P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python && timeout 600 $P -m pytest tests -q -x --ignore=tests/test_hv5_integration.py 2>&1 | tail -25
P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python && $P -m pytest tests -q 2>&1 | tail -25
P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python && $P -m pytest tests -q 2>&1 | grep -E "^E +ModuleNotFoundError" | sort | uniq -c; echo "--- run what coll
git stash list >/dev/null; P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python && $P -m pytest tests -q --continue-on-collection-errors 2>&1 | grep -E "^FAILED
P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python && $P -m pytest tests/test_beam_dispatch_schema.py -q 2>&1 | head -40
P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python && $P -m pytest tests/test_local_worker.py -q 2>&1 | tail -5 && $P -c "import ast,sys; ast.parse(open('scri
ls .github/workflows scripts/ci; echo "=== grep for test lists ==="; grep -rn "pytest\|tests/" .github/workflows/*.yml 2>/dev/null | head -20
head -20 tests/test_local_lifecycle.py; ls setup.cfg pytest.ini pyproject.toml tox.ini conftest.py tests/conftest.py 2>&1
python3 - <<'PY'
python3 - <<'PY'
wc -l scripts/local_worker.py tests/test_local_worker.py docs/local-worker.md compose.local-worker.yml; P=/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python; $P
```

## What it returned

```json
{
  "summary": "Built `scripts/local_worker.py`: a single process that is both the missing dispatcher and the missing worker for a machine with no Beam account, covering all three kinds of work \u2014 uploads awaiting validation, `pending` jobs, and `pending` media tasks \u2014 and reporting every verdict over the same six `/internal/*` callbacks a Beam worker uses, never by writing the database.\n\nThree decisions shaped it.\n\n(1) **The database credential.** I read every route in `go/internal/httpapi` and the control plane exposes no work queue: the `/internal/*` surface is exactly six *verdict* endpoints, all of which accept a report about work whose id the caller already knows, and everything that hands out work is session-authenticated user API. So credential-free discovery is impossible today, and the worker reads the database. That read is fenced structurally rather than by convention: `require_local_environment` refuses anything but `HIDEVIDEO_ENVIRONMENT=local` and the refusal is raised by `WorkQueue.__init__`, the only thing in the file holding a connection string \u2014 a gate in `main` would be one an importer walks around. It then delegates to `engine/environment_policy.py` rather than re-implementing its checks, so \"local\" cannot come to mean two things. The endpoint that would delete both the credential and the gate is written up precisely (a long-polling `POST /internal/work/next` returning the existing `dispatch.Job` / `dispatch.ValidationTask` / `dispatch.MediaTask` payloads plus a lease) in the module docstring and in `docs/local-worker.md`.\n\n(2) **Claiming looks exactly like dispatching.** Jobs and media tasks move `pending -> queued` with the same guarded statements `jobs.Store.MarkDispatched` and `mediatasks.Store.MarkDispatched` use, so the second worker to reach a row gets zero rows affected; promotion to `processing` is left to the first progress callback, so a broken progress callback shows up rather than being hidden. Uploads cannot be claimed exclusively \u2014 the schema has no in-flight state for a validation, and inventing one is a migration that belongs to the control plane \u2014 so the claim is the same optimistic compare-and-set on `updated_at` that `TouchValidation` performs, and a duplicated inspection is harmless because the verdict is idempotent. Because the Go reconciler is only started when a dispatcher exists, the worker also does one startup sweep, scoped to `external_task_id like 'local-worker:%'`, so killing it mid-pipeline is recoverable and it can never touch a job a real dispatcher gave to Beam.\n\n(3) **No GPU, and no copy of `beam_app.py` that can drift silently.** Nothing in the worker selects a device; `engine/core/device.py`'s CUDA\u2192MPS\u2192CPU fallback does, and `docs/local-worker.md` says which modules are realistically usable CPU-only. `engine/beam_app.py` imports the `beam` SDK at module scope, so it cannot be imported on any local machine \u2014 the job/validation glue and the two callback clients are therefore a second copy, which I flagged loudly in three places and pinned with tests that read the json tags straight out of `go/internal/httpapi/internal_*.go` rather than restating the shape. Media tasks are the one kind where local and Beam run byte-for-byte the same code, because `run_media_task` posts its own verdict.\n\nI also added `compose.local-worker.yml`, a merge overlay on `compose.local.yml`, because `compose.local.yml` publishes no database port (its contract test asserts the web container is the only published port), so the worker has to run on the compose network rather than on the host.",
  "files_created": [
    "/Users/user/hidevideo/scripts/local_worker.py",
    "/Users/user/hidevideo/tests/test_local_worker.py",
    "/Users/user/hidevideo/docs/local-worker.md",
    "/Users/user/hidevideo/compose.local-worker.yml"
  ],
  "verification": "Ran, with the scratch venv at /private/tmp/.../scratchpad/pyenv/bin/python (Python 3.9, so the worker is written to import cleanly there \u2014 every heavy engine import is deferred inside a function, as `backend/workers/runner.py` does):\n\n- `python -m pytest tests/test_local_worker.py -q` \u2192 **40 passed**. Covers the gate (unset/production/staging/development refused; `Local` accepted case-insensitively; the isolation policy catching a production DSN; the refusal firing from `WorkQueue.__init__` even when an engine is injected), the payload shapes (each payload's key set compared for equality against the json tags of `progressRequest`, `completeRequest`, `failRequest`, `validatedRequest`, `rejectedRequest`, `mediaCompleteRequest`, `mediaFailRequest`; every posted path matched against the routes actually registered in `go/internal/httpapi`; bearer token present; clamping and truncation), the claim (guards asserted in the SQL, and a connection double returning rowcount 0 for the loser of each of the three races), and the runners (result object-key layout, checksum, blocked-verdict path, rejected-upload deleting its object before posting).\n- `python -m pytest tests/test_local_compose_contract.py tests/test_next_local_compose.py tests/test_local_lifecycle.py tests/test_local_bootstrap.py tests/test_local_environment_policy.py tests/test_docker_context.py tests/test_dependency_contract.py -q` \u2192 34 passed, nothing regressed.\n- Full suite in that venv: 349 passed, 34 failed, 30 collection errors \u2014 all pre-existing and environmental (`ModuleNotFoundError` for PIL, fastapi, torch, cryptography, pydantic, which the scratch venv does not have). I checked a sample (`tests/test_beam_dispatch_schema.py`) and the failure is `No module named 'PIL'` reached through `backend.core.job_manager`, unrelated to anything I added. CI installs full `requirements.txt` on 3.12, where these pass.\n- CLI smoke tests, really executed: `--help` renders; `HIDEVIDEO_ENVIRONMENT=production` exits 2 with the one-sentence refusal and no stack trace; `HIDEVIDEO_ENVIRONMENT=local` with a non-local `DATABASE_URL` exits 2 with `Local environment isolation rejected variable DATABASE_URL`; a fully local environment then fails on the missing `HIDEVIDEO_API_BASE_URL` message, and with that set gets as far as `create_engine`, where the scratch venv has no psycopg (the image does).\n- `docker compose --env-file .env.local -f compose.local.yml -f compose.local-worker.yml config -q` \u2192 **CONFIG OK**, and I inspected the rendered `local-worker` service: every variable `engine/environment_policy.py` requires is present and local, the bind mounts resolve, and it joins the same project/network as `local-db` and `local-object-store`. `json.loads` parses the new compose file, keeping the property that every compose file here is JSON.\n- `sqlalchemy.text(...)` compiled each of the eight statements against the postgresql dialect and printed the bind parameters, which confirms `make_interval(secs => :seconds)` binds as one parameter and the `like 'local-worker:%'` literal is escaped to `%%` for psycopg's paramstyle.\n\n**Not verified, and worth being blunt about: nothing was run against a live stack. The Docker daemon is not running on this machine** \u2014 `docker ps` returns `Cannot connect to the Docker daemon at unix:///Users/user/.colima/default/docker.sock`. So no container was built or started, no job completed end to end, and none of the SQL has ever been executed by Postgres. `for update of j skip locked` on the joined select, `make_interval(secs => \u2026)`, and the `::text`/`cast(... as uuid)` round-trips are reasoned from the schema in `backend/persistence/models.py` and modelled on the Go statements they mirror, but a real `compose up` is the first thing that should happen next.",
  "changes_needed_elsewhere": [
    "engine/ (locked) \u2014 the change this worker is waiting for. Create `engine/worker_runtime.py` importing no `beam`, and move into it, unchanged: `HttpCallbackProgressSink`, `UploadValidationCallback`, `_validate_upload`, `_run_job`, `_output_path`, `_stage_face_reference` from `engine/beam_app.py`. Then `engine/beam_app.py` keeps only the images, volumes, `_on_start`, `POOL_MODULES`, `_StaticModelRepository` and the six `@beam.task_queue` decorators, each body becoming a one-line call into the new module. `scripts/local_worker.py` then deletes `ControlPlane`, `JobProgressSink`, `run_validation`, `run_job`, `_pipeline_output`, `_stage_face_reference` and `_object_store` (~230 lines) and imports them instead, leaving only work discovery. This is the only reason the local worker contains a second copy of that code: `engine/beam_app.py` does `import beam` at module scope, so it cannot be imported on a machine without the SDK.",
    "go/internal/httpapi (locked) \u2014 add `internal_work.go` with `mux.Handle(\"POST /internal/work/next\", s.requireInternalToken(http.HandlerFunc(s.handleWorkNext)))`, registered from `Handler()` in `server.go` next to `registerInternalRoutes`. Request `{\"worker_id\": string, \"pools\": []string, \"kinds\": []string, \"wait_seconds\": int}`; response 200 `{\"kind\": \"job\"|\"validation\"|\"media\", \"lease_seconds\": int, \"work\": <dispatch.Job|dispatch.ValidationTask|dispatch.MediaTask>}` or 204 when there is nothing to do. The claim behind it should call the existing writers \u2014 `jobs.Store.MarkDispatched`, `mediatasks.Store.MarkDispatched`, `uploads.Store.TouchValidation` \u2014 with `external_task_id` set to the polling worker's id, so the control plane stays the single writer. This removes `DATABASE_URL` from `scripts/local_worker.py` entirely, and with it `require_local_environment`, `WorkQueue` and every caveat in `docs/local-worker.md` about the upload claim being optimistic. It is worth more than the local stack: a pull queue is also how a self-hosted GPU box or a cheaper provider than Beam could join the fleet without being handed a database credential.",
    "go/internal/httpapi + go/internal/jobs (locked) \u2014 a `blocked` verdict has nowhere to go. HV5's screening returns `{\"terminal_state\": \"blocked\", \"reason_code\": \"content_policy_blocked\"}` with no output file. The schema has had the `blocked` job state since migration 0009 but no callback can reach it. Add `POST /internal/jobs/{id}/blocked` taking `{\"worker_id\", \"reason_code\"}` and a `Store.Block(ctx, jobID, workerID, reasonCode)` guarded the way `Fail` is (`isLive` on the previous state, an appended event, a `progress.Publish`). Note that `engine/beam_app.py`'s `_run_job` does not detect this case at all today and reports `pipeline_output_missing:/tmp/...`, which tells the user nothing about why their media was refused \u2014 `scripts/local_worker.py` detects it and reports the reason code through `/fail` as the best available approximation, and should switch to the new endpoint once it exists.",
    "deploy/local-edge/README.md (locked) \u2014 under \"Exercising the direct upload path\", the paragraph beginning \"No worker platform is configured locally, so nothing opens the object and the upload stays `uploaded_unverified`\" should point at the worker instead of only at the manual `curl`. Suggested addition after that paragraph: \"Or run the local worker, which posts the same verdicts for real: `docker compose --env-file .env.local -f compose.local.yml -f compose.local-worker.yml up -d --build local-worker`. It needs `HIDEVIDEO_INTERNAL_API_TOKEN` exported in the same shell as `hv-go-api`, and it reaches the control plane as `hv-go-api:8080`, which is why that container name is fixed. See docs/local-worker.md.\" The `curl` examples are still worth keeping: they exercise a verdict without waiting for a pipeline run.",
    "engine/pipeline/orchestrator.py (locked) \u2014 `run_pipeline` returns `output_video` or `output_image` rather than one normalised key, so three callers reconstruct the same thing: `_output_path` in `engine/beam_app.py`, `_run_job_pipeline` in `backend/workers/runner.py`, and now `_pipeline_output` in `scripts/local_worker.py`. Returning `output_path` alongside (or instead of) the mode-specific key lets all three drop that code.",
    "Nothing is needed in the Dockerfile: `scripts/` is not copied into the image, so `compose.local-worker.yml` bind-mounts `./scripts:/app/scripts:ro`. Adding `COPY scripts/ ./scripts/` would also work but would rebuild the web image for a change that only the worker needs."
  ],
  "open": [
    "Nothing has been run against a live stack: the Docker daemon is not running here (`colima` socket unreachable), so no container was built, no job completed end to end, and none of the SQL has been executed by Postgres. First real test: `python scripts/hidevideo_local.py start`, bring up `hv-go-api` per deploy/local-edge/README.md, then `docker compose --env-file .env.local -f compose.local.yml -f compose.local-worker.yml run --rm local-worker python scripts/local_worker.py --once` against an upload sitting in `uploaded_unverified`.",
    "The worker is not wired into `scripts/hidevideo_local.py`. That file is editable by me, but adding a `worker` command changes the `choices` tuple that `tests/test_local_lifecycle.py` reads, and the task scope was the worker itself \u2014 so it is still two `docker compose -f` flags rather than one lifecycle verb. A `python scripts/hidevideo_local.py worker` subcommand (and a matching lifecycle test) is a small, contained follow-up I can do next if wanted.",
    "Two workers can both validate the same upload. The schema has no in-flight state for a validation, so the claim is an optimistic compare-and-set on `updated_at`; workers starting together are separated by it, one starting later duplicates a deterministic inspection and its verdict is the no-op the Go handler already treats a Beam retry as. Wasteful, not harmful \u2014 and fixed properly by the `/internal/work/next` lease.",
    "Killing the worker mid-pipeline leaves the job claimed until the startup sweep (`--recover-after`, an hour by default) or a manual reset. The default is deliberately long because a CPU-only pipeline stage can be silent for a long time and there is no reconciler locally to arbitrate, but it means a crashed run is not instantly retryable. A `--recover-after 60` on a machine only running short image jobs is the sensible local override.",
    "The CUDA and whisper modules need their weights present on disk (`scripts/seed_local_models.py` into `.local-data/model_weights`, which the compose file mounts). The worker deliberately does not run `prepare_worker_models`, because that gate syncs from the bucket and the local bucket does not hold the artifacts \u2014 so a missing weight surfaces as a failed job with a visible reason rather than as a worker that refuses to start. If the preference is fail-fast instead, the gate needs the `_StaticModelRepository` placeholder out of `engine/beam_app.py`, which is part of the refactor above.",
    "`scripts/local_worker.py` is the right home only while it reads the database: it keeps a connection string out of `engine/`, where nothing else has one, and it sits next to `hidevideo_local.py` and `bootstrap_local.py`. Once `/internal/work/next` lands it stops being local-only \u2014 a credential-free pull worker is a deployment artifact \u2014 and it should move to `engine/pull_worker.py` and into the image, with at most a thin launcher left in `scripts/`.",
    "I could not verify the claim SQL's exact dialect behaviour without Postgres. The two constructs worth a second pair of eyes on first run are `for update of j skip locked` on the jobs/uploads join and `make_interval(secs => :seconds)` in the recovery sweep."
  ]
}
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
You are working in /Users/user/hidevideo, on branch feat/deploy-tools. Read before you write.

THE HOUSE STYLE IS NOT OPTIONAL. Comments and docs explain WHY in flowing prose,
naming the alternative rejected and the failure it would have caused. Study these:
  engine/media_tasks.py
  go/internal/mediatasks/mediatasks.go
  deploy/local-edge/README.md
  scripts/hidevideo_local.py
Never write a comment that restates the code. Every module carries a doc comment in that voice.

HARD CONSTRAINTS - read these twice, they are what keeps you from colliding with two other
workflows that are editing this repository RIGHT NOW:
- Do NOT git commit, git add, or git stash.
- You may CREATE new files freely.
- You may EDIT only: compose.local.yml is FORBIDDEN, and so is everything under
  go/, webapp/, engine/, backend/, deploy/local-edge/, .github/, scripts/ci/ and .claude/.
  If your work needs a change in any of those, describe the exact change in your report
  instead of making it. This is not negotiable - another agent is mid-edit in those trees.
- Files you MAY create: a new compose file at the repository root, a new script under
  scripts/ (but NOT scripts/ci/), a Makefile, a new doc under docs/, a new test under tests/.
- Run what you can and report the real outcome. Never claim you verified something you did not.

WHAT RUNNING THIS LOCALLY LOOKS LIKE TODAY, and why the owner asked for it to be simple.

Read all of this before you plan anything:
  deploy/local-edge/README.md          - the manual sequence, in full
  compose.local.yml                   - Postgres, MinIO, a MinIO init job, and the FastAPI app.
                                        Note it is JSON, not YAML - that is deliberate.
  compose.next-local.yml              - a second file, for the OLD frontend-next app
  scripts/hidevideo_local.py          - the existing lifecycle commands (up, down, health, ...)
  scripts/bootstrap_local.py          - generates .env.local with real random secrets
  tests/test_local_compose_contract.py - asserts things about compose.local.yml. READ IT.
                                        It is why you must not edit that file.
  engine/environment_policy.py        - the fail-closed isolation checks. HIDEVIDEO_ENVIRONMENT=local
                                        FORBIDS some flags (desktop pairing, direct R2 upload).
                                        Whatever you build has to respect that, not work around it.
  go/README.md                        - what the Go control plane needs in its environment
  engine/beam_app.py                  - the worker handlers, and _run_job / _validate_upload /
                                        run_media_task, which are the three kinds of work a
                                        worker does
  backend/workers/runner.py           - the LEGACY Postgres-lease worker. Read it carefully:
                                        it may already be most of what a local worker needs.
  go/internal/jobs/                   - how the Go control plane writes a job: it inserts
                                        'pending' with a pool, and moves it to 'queued' only
                                        when a dispatcher accepted it.

The sequence a person follows today is: build the SPA with one env var set; build the Go
image; run 'docker run' with about fifteen -e flags copied out of .env.local; bring up a
second compose file for the nginx edge; and separately export a token that is in no file.
Four steps, any of which can be got wrong silently.

THE HOLE THAT MATTERS MOST: with no Beam credentials - which is every local machine - the Go
control plane has no dispatcher. An admitted job is written 'pending' and NOTHING EVER CLAIMS
IT. An upload is written 'uploaded_unverified' and no validation verdict ever arrives, so it
never becomes 'available' and cannot be processed at all. A compress or rescale media task sits
'pending' forever. So the local stack cannot currently complete a single job end to end, which
means nobody can see their own change work.


TASK: build a local worker so the stack can finish a job with no Beam account.

Create it as a new file - engine/local_worker.py is forbidden (engine/ is locked), so put it
at scripts/local_worker.py and have it import from engine/. Say in your report if that home
is wrong and where it should move later.

It has to cover all THREE kinds of work, because covering only jobs leaves uploads stuck
before they can even become jobs:

1. Uploads awaiting validation. Poll for rows in 'uploaded_unverified', run the same
   inspection engine/beam_app.py's validate_upload runs, and report the verdict to the Go
   control plane over the SAME /internal/uploads/{id}/validated and /rejected callbacks a Beam
   worker uses. Do not write the database directly - go through the callbacks, or the local
   stack stops resembling the deployed one and stops being able to catch a callback bug.
2. Jobs. Poll for 'pending' jobs, claim one, and run the pipeline the way _run_job does,
   reporting progress, completion and failure through /internal/jobs/*.
3. Media tasks. Poll for 'pending' media_tasks and run engine.media_tasks.run_media_task,
   which already posts its own verdict.

The hard question, and you must answer it deliberately in a comment: a Beam worker holds NO
database credentials, and this worker needs to find work, which means reading the database.
That is a real tension with the architecture. Resolve it the honest way:
  - Prefer discovering work WITHOUT database credentials if the Go control plane exposes
    anything that could serve as a work queue. Read go/internal/httpapi/*.go and find out
    whether it does. If it does not, say exactly what endpoint would be needed - a
    long-polling /internal/work/next would be the shape - and note it as the change that
    would make this worker credential-free.
  - If it must read the database for now, say so in the docstring, say that this is the ONE
    thing about the local worker that does not resemble production, and make it structurally
    impossible for the code to be reused in a deployed worker: gate it on
    HIDEVIDEO_ENVIRONMENT=local and refuse to start otherwise, loudly. A worker that can be
    accidentally deployed is worse than one that is honest about being local-only.

Also: it must not need a GPU. Read engine/core/device.py and make sure a CPU-only machine
gets a working, if slower, run, and say in the docs which modules are realistically usable
without a GPU.

Write a test at tests/test_local_worker.py covering the parts that can be tested without
Docker: the environment gate refusing to start outside local, the callback payload shapes
matching what the Go handlers decode, and the claim being idempotent so two workers do not
both run one job. The scratch venv for running Python tests is
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python
and it has pytest, sqlalchemy, alembic, opencv-python-headless, numpy and pyyaml - no torch,
no fastapi. Design the test so it runs there.
````
