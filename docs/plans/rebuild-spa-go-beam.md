# Rebuild HideVideo: Next.js SPA + Go API + Beam serverless-GPU workers (cheap PaaS, real queue)

## Progress log

Phase 0 (engine extraction + serverless-GPU workers) is landed as commits `1cfe4cf`, `8e892e9`,
`d42e61d`, `9482ae5`, `6ef61ca` on `feat/deploy-tools`. **Phase 1 (the Go control plane) is
complete**: health, auth, worker callbacks, maintenance mode, and progress/status/results all
serve from `go/`. **Phase 2 is closed** — uploads, dispatch, reconciliation, downloads and
routing all serve from Go, and the three surfaces that were still doing compute inside a
request (compress, the export rescale, the reference-face embedding) are media tasks on the
worker platform. **Phase 3 is complete**: the SPA carries the whole user-facing loop (sign-in,
upload including batches of up to 20, the schema-driven config form, the estimate/routing
screen, live progress, comparison/export), an admin-only panel for the queue, the model
releases and the accounts, the desktop authorize screen, a browser suite over all six screens,
and a tombstone that dismantles the old service worker. **Phase 4 is written and switched
off**: billing serves from Go in shadow mode, pairing serves from Go behind a flag set to `0`,
and nothing has been decommissioned — the FastAPI web tier, the Tunnel and the legacy pages are
all still live.

**The gap is now deployment rather than code.** The configuration exists for all three tiers —
the Go app on Fly, the Cloudflare edge and the Beam workers — and nothing has been deployed
anywhere: no Fly app, no published Worker, no Beam app, no account for any of the three.
Everything this log calls verified was verified against the local compose stack, which has now
been run rather than only described: `docs/validation-2026-08-29.md` is a job per module through
the real HTTP surface, and half of that document is what such a run cannot establish. See "What
is left" at the end.

For the mechanisms drawn out — where the queue lives, who may write job state, the Beam
deployments across the three profiles, what the browser reaches directly, the SSE→WS→poll ladder and
the reconciler's timeouts, plus the current route split and what is still open — see
`docs/architecture/phase0-queue-and-dispatch.html` (open it in a browser). It is current with this
log as of `5b1eb18`: seven figures, the last of which is the readiness gate and the deploy.

- **Done — `8e892e9`:** Fixed the progress split-brain (issue "a" from the risk list) as the
  first concrete Phase-0 step. Note: issue "c" (the hardcoded `worker_id="gpu-primary"`) is
  only *partly* addressed — distributed workers now write progress under their real claimed
  worker id, but the in-process/desktop `PostgresJobRepository.save()` path at
  `backend/storage/job_repository.py:132` still stamps `gpu-primary`. Confirmed still present
  by a local run (a job row came back with `worker_id = gpu-primary`); finish this when the Go
  control plane takes over job-state writes. `backend/pipeline/orchestrator.py::run_pipeline`
  no longer takes `manage_job_lifecycle: bool`; it takes an injectable `progress_sink`
  (defaults to `JobManagerSink()`, preserving today's CLI/desktop behavior exactly). Added
  `backend/workers/lease.py::update_progress_statement` (lease-guarded, same ownership pattern
  as `renew_lease_statement`/`complete_owned_statement`) and
  `PostgresJobRepository.update_progress()`. `backend/workers/runner.py` now builds a
  `PostgresLeaseProgressSink` and passes it into the pipeline — **distributed/web jobs now
  actually report intermediate progress** instead of jumping 0%→100% (completion/failure stay
  the responsibility of `WorkerRunner.run_once()`, which already handles them correctly with
  the real R2 result key/checksum). Fixed the one other real caller
  (`scripts/real_media_acceptance.py`) and updated/added tests
  (`tests/test_worker_leases.py`, `tests/test_worker_runner.py`). Verified: `py_compile` on all
  touched files, plus the two directly-relevant test modules actually **executed** (installed
  `sqlalchemy` locally) — 5/5 and 6/7 pass (the one error is a pre-existing Python 3.9-vs-3.12
  syntax gap in `backend/core/model_paths.py`, a file untouched by this change); a full
  `unittest discover` run confirms no other test regressed (all other failures are pre-existing
  missing-dependency import errors — fastapi/torch/numpy/alembic/etc. not installed in the
  verification environment). This is the mandatory prerequisite for the Beam handler
  (`engine/beam_app.py`) and for the `engine/` extraction, both still to do.

- **Done — `1cfe4cf`:** the `engine/` package extraction. Moved (via `git mv`,
  history preserved) `backend/{attacks,audio,pipeline}/`, the compute-only subset of
  `backend/core/` (device, video_io, frame_batcher, visual_noise, metadata_cleaner,
  metadata_profile, image_metadata, image_safety, media_inspection, magic_bytes, ffmpeg_path,
  model_paths), the compute-only subset of `backend/models/` (wrappers, model_cache,
  ensemble_registry, artifact_manifest, artifact_sync, worker_readiness — `artifact_repository.py`
  correctly stayed behind, it's genuinely DB-bound), `backend/environment_policy.py`, and
  `backend/storage/object_store.py` into `engine/`. Split `backend/config.py` into
  `engine/config.py` (compute tunables + R2Settings/get_r2_settings/get_object_storage_backend,
  including moving `MAX_VIDEO_DURATION_SEC` there since `engine/core/video_io.py` needs it) with
  `backend/config.py` re-exporting everything web code still imports — zero changes needed in
  the ~20 web-side files that import from `backend.config`. Split `Job`/`JobStatus`/`JobProgress`
  out of `backend/core/job_manager.py` into `engine/jobs.py` (engine has no DB/web deps at all
  now); `backend/core/job_manager.py` re-exports them and now also defines `JobManagerSink`
  (moved out of `engine/pipeline/orchestrator.py`, whose default sink is now a genuine no-op —
  `cli.py` and `routes_process.py::_run_pipeline_sync` were updated to explicitly pass
  `progress_sink=JobManagerSink()` so their behavior is unchanged). Fixed one real pre-existing
  bug found by actually running the tests: `engine/core/model_paths.py` used Python 3.10+ union
  syntax (`str | Path`) with no `from __future__ import annotations`, which crashed on 3.9 —
  added the future-import (behavior-neutral on every Python version, same idiom used elsewhere
  in this codebase). Flagged one known, deliberate boundary violation rather than hiding it:
  `engine/attacks/{combined_attack,uap_attack}.py`'s face-"impersonate" mode still does a lazy
  `from backend.storage.file_store import file_store` lookup (that module is genuinely
  DB-bound) — commented inline as a tracked gap to fix when wiring `engine/beam_app.py` (a
  DB-less Beam worker needs the reference face already resolved in the job payload instead).
  Also fixed the Dockerfile (`COPY engine/ ./engine/` was missing — would have broken the
  container build) and `.gitignore` (added `engine/jobs/`, mirroring `backend/jobs/`).

  **Verification was real, not just static.** Installed actual project dependencies into the
  verification environment (torch CPU wheel, numpy, opencv-python-headless, PIL, scipy,
  sqlalchemy, cryptography, pydantic, pyyaml, requests) and: (1) imported every single
  moved module for real (`engine.{attacks,audio,pipeline,models,core,storage}.*`,
  `engine.jobs`, `engine.config`, `engine.environment_policy`) — all succeed; (2) ran
  `py_compile` across the entire repository — zero syntax errors; (3) ran the full test suite
  before and after (238 → 274 tests as more became importable) — went from 74 errors/2 failures
  to 35 errors/1 failure, and confirmed every single remaining one is `ModuleNotFoundError` for
  `alembic`/`fastapi`/`pytest` (genuinely not installed here) — zero `ImportError: cannot import
  name` and zero `AttributeError` remain, meaning zero regressions from the move. Along the way,
  caught and fixed several real things `py_compile`-only checking would have missed: a
  `unittest.mock.patch("backend.pipeline.orchestrator.job_manager", ...)` pattern used in 5 test
  files that no longer applies now that the orchestrator has no `job_manager` coupling at all
  (removed those patch clauses rather than renaming them — they were testing the coupling this
  extraction deliberately removed); a `from backend.core import device as device_module`
  submodule-style import in `tests/test_device.py` that plain `from backend.X import Y`
  string-matching missed; the `model_paths.py` Python-version bug above.

- **Done — `9482ae5` / `d42e61d` / `6ef61ca`:** `engine/beam_app.py` — the Beam `@task_queue`
  handlers, one pool per resource profile (`cpu`/`cuda`/`whisper`, matching `POOL_MODULES`),
  each with its own `Image()` (so the cpu pool never pulls in CUDA or ~2GB of weights),
  `QueueDepthAutoscaler(min_containers=0)` for scale-to-zero, and an `on_start` readiness gate.
  Added `ModelManifest.for_modules()` and `prepare_worker_models(modules=...)` so each pool
  syncs/warms only its own artifact subset. `HttpCallbackProgressSink` reports progress to the
  (not-yet-built) Go control plane over HTTP — `POST /internal/jobs/{id}/{progress,complete,fail}`,
  bearer-token authenticated — since Beam workers hold no DB credentials at all; completion/
  failure are deliberately no-ops on the sink itself, mirrored from how `PostgresLeaseProgressSink`
  already does this. Flagged `_StaticModelRepository` as a tracked placeholder for the same
  reason (no DB access until the Go API exposes a readiness-reporting endpoint).

  **Verified against the real `beam-client` SDK** (installed from PyPI, not guessed): all three
  `@task_queue` definitions decorate and import successfully — confirmed `RTX4090` is a real
  `GpuType`, matching the cost-research recommendation exactly. `tests/test_beam_app.py`
  exercises the HTTP callback contract against a real local `HTTPServer` (auth header, percent
  clamping, exact JSON bodies), the `on_start` pool-filter wiring with mocks, and a routing
  contract test (every `hide_mode` claimed by exactly one pool). This caught two real bugs:
  the callback's "never crash a job" error handling only caught `URLError`, missing a bare
  `OSError`/`socket.timeout` a dropped connection actually raises (fixed); and a second instance
  of the earlier Python-version bug, this time in `backend/billing/repository.py` (fixed the
  same way). Full suite: 312 tests, only `alembic`/`pytest` missing account for the remainder —
  zero regressions. (Environmental note, not a code bug: after `beam-client` is imported
  alongside the rest of the suite, the test *process* lingers past printing its results before
  exiting in a bare env with no project deps preinstalled — worth a look when real CI is set up in a later phase, but
  doesn't affect the actual test outcomes, which were captured from the log before the hang.)

  Landed as 5 separate commits (`git log --oneline`): the engine extraction, the progress-sink
  fix, the beam_app.py feature, and two small incidental Python-version bugfixes it surfaced.

- **Verified by running the stack locally** (`scripts/hidevideo_local.py` →
  `compose.local.yml`: Postgres + MinIO + web, all on loopback). Confirms the Phase-0 work
  holds up outside the test suite:
  - The image builds with `COPY engine/ ./engine/` (Step 9/15) — the Dockerfile fix in
    `1cfe4cf` was load-bearing; without it the container build breaks.
  - All 8 Alembic migrations apply cleanly (`0001` → `0008`); `/health/ready` returns
    `{"ready": true, "revision": "0008"}`.
  - The extracted package is live at runtime: startup logs `engine.core.device: Using CPU`.
  - Admin login works; `/api/runtime/capabilities` and `/api/admin/workers` respond.
  - An image upload succeeds end-to-end through `engine/core/{magic_bytes,image_safety}.py`
    and `engine/storage/object_store.py`, landing in MinIO (`storage_backend: "s3-local"`).
  - **The progress fix is confirmed against the DB, not just mocks.** A `hide_image_1` job
    produced this `hidevideo.job_events` trail: `created` → `processing 0` → `processing 30`
    → `failed 30`. Real intermediate progress, which is exactly what `8e892e9` set out to fix.
  - The job first failed with `model_artifact_missing:yolov8n.pt` — the fail-closed offline
    model gate behaving correctly, since no weights were seeded yet.

- **Modules now verified running to completion, with the real model release seeded.** Staged
  all 14 manifest artifacts (1.96GB) from their origin URLs, each checked against the
  manifest's pinned size + SHA-256, then installed them with the project's own
  `scripts/seed_local_models.py` (which re-verifies every artifact: "Modelos locais
  verificados: 14"). Note the documented flow assumes a pre-existing
  "cache-verificado" — there is no in-repo script that fetches the release from its origins,
  so that first step had to be done with a throwaway fetcher. **Worth adding a
  `scripts/fetch_model_release.py`** to close that onboarding gap.
  - `hide_image_1` (PGD vs YOLO+CLIP) completes. Output is a genuine adversarial
    perturbation, not a passthrough: 76,643 of 76,800 pixels changed, **max abs delta
    exactly 4** — precisely the `eps=4/255` L∞ budget, i.e. the PGD clamp is correct —
    mean abs delta 2.07.
  - `hide_video_2` (LSB, streaming path) completes: 20 frames in / 20 out, output is valid
    H.264 with the AAC audio track preserved (so `engine/core/video_io.py`'s ffmpeg
    extract/reencode/mux all work), frames genuinely modified (mean delta ~1.7, consistent
    with 1-bit LSB).
  - Progress granularity confirmed in `hidevideo.job_events`: `hide_image_1` recorded
    `0 → 30 → 80 → 95 → 100 → completed`, `hide_video_2` recorded
    `0 → 10 → 22 → 74 → 95 → 100 → completed`. This is the clearest evidence the `8e892e9`
    progress work does what it claims.
  - Caveat: pointing the in-container test suite at the live local Postgres left a stray
    test-created job row behind (`hide_video_1 / failed`). Harmless in a dev DB, but the
    suite should target a throwaway database.
  - Full suite in-container with real deps (fastapi/alembic/torch all present): **299 tests,
    8 errors, 0 failures** — 6 errors are `pytest` missing from the runtime image (CI has it),
    2 need the model weights above. No code defects.
  - Incidental finding, fixed in `d482b41`: `tests/test_beam_app.py` errored wherever the
    optional `beam-client` is absent — which includes CI. Now skips instead.
  - Incidental finding, fixed: `scripts/hidevideo_local.py` shelled out to a standalone
    `docker-compose` binary, which does not exist on a modern Docker install (Compose v1 is
    EOL; it ships as the `docker compose` subcommand). The documented local flow could not
    run at all on such a host. `compose_base()` now resolves the available front-end and
    `_require_docker()` probes that it actually works; verified by deleting the local shim
    and re-running `hidevideo_local.py status`/`verify` successfully.

- **Phase 1 started — `f1af91a`, `24acf4b`:** the Go control plane skeleton, in `go/`.
  - **`internal/authcrypto`** retires the top risk on the list: it reimplements
    `backend/auth/{security,totp}.py` byte-for-byte (PBKDF2 hashes, HS256 tokens, RFC 6238
    TOTP, the `sha256(jti)` revocation key) and is pinned in *both* directions — golden vectors
    emitted from Python for Python→Go, and a live cross-check that mints a token and a hash in
    Go and has the real Python code accept them for Go→Python. `EncodeToken` is byte-identical,
    which required declaring `Claims` in Python's dict insertion order and emitting the JWT
    header as a fixed string (Go randomises map iteration order). Zero external dependencies:
    uses the stdlib `crypto/pbkdf2` added in Go 1.24.
  - **`internal/config`** ports both fail-closed guards — local isolation and
    `sslmode=verify-full` — with the isolation guard verified end-to-end in a container
    (a production DSN and a production bucket are each rejected by name).
  - **`internal/db`** keeps the Alembic revision gate with Python's exact reason strings, as
    readiness *state* rather than an error, so an unreachable database yields 503 rather than a
    crash. Pool capped at 8 (Supabase's budget is shared with the workers).
  - **`internal/httpapi`** serves `/health/{live,ready}` behind security headers. Verified
    against the running FastAPI app: identical keys and values.
  - Ships a distroless/nonroot Dockerfile (~20 MB, no Python or CUDA) that runs the tests
    during the build.
  - Footgun found and fixed: Python's `DATABASE_URL` uses SQLAlchemy's `postgresql+psycopg://`
    scheme, which **pgx rejects outright**. Both stacks read the same variable during the
    cutover, so `config` normalises the driver suffix away rather than requiring a second
    variable that could drift.
  - **`3ec6449` closes both gaps flagged above.** The `/internal/jobs/{id}/{progress,complete,fail}`
    callbacks now exist, so `engine/beam_app.py` no longer posts into the void: shared-secret
    auth with a constant-time compare, failing closed when unconfigured, bounded bodies that
    reject unknown fields. `internal/jobs` guards transitions on current state (no `queued`
    state or worker lease exists at revision 0008) behind `SELECT ... FOR UPDATE`, mirrors
    Python's `job_events` milestone rule, and upserts `job_results` on `job_id`. A retry for a
    finished job answers `200 {"applied": false}` rather than an error Beam would keep
    retrying. Boot no longer requires a reachable database — a malformed DSN is still fatal,
    but the pool connects lazily and a maintenance gate serves 503 with `Retry-After` until the
    database returns, with readiness cached 5s to match Python's `MaintenanceController`.
    Verified live: the full callback sequence drove a real job pending→completed, writing the
    artifact row and exactly three `job_events` with no duplicates from retries — and recording
    the **real** `worker_id`, which is the other half of issue "c". Pausing the database
    container confirmed a fresh server boots into maintenance and recovers unaided.

- **Auth is cut over — the whole `/api/auth/*` surface now runs on Go.** `POST /login`
  (rate-limited, TOTP-aware), `POST /logout`, `GET /me`, `POST /2fa/{setup,verify,disable}`
  and the admin `GET|POST /users`, `PATCH /users/{id}/modules`, `DELETE /users/{id}`. New
  packages: `internal/users` (accounts + module grants), `internal/authstore` (lockout
  counters, the revocation list, the desktop-session binding) and `internal/ids`.
  `authcrypto` grew a from-scratch **Fernet** implementation, because
  `users.totp_secret_encrypted` is written by Python's `cryptography.fernet` and a Go server
  that cannot open it is a 2FA user locked out of their own account. `Server` now takes a
  `Deps` struct instead of a widening parameter list.

  The four checks Python performs on a session are all present, and each is load-bearing:
  signature+expiry, the revocation list (which is what makes logout mean anything for a
  stateless token — and it **fails closed** if that lookup errors), the account still existing
  and being active, and, for a `client_type=desktop` token, its `desktop_sessions` row still
  being live. Errors use FastAPI's `{"detail": ...}` envelope with Python's exact strings,
  since the legacy frontend reads `data.detail` on every failed call. The unknown-username path
  still burns 200k PBKDF2 iterations against a dummy hash (there is a test asserting the login
  does not return in microseconds) — skipping it is a username oracle.

  **Verified live against the running local stack, against both apps at once.** The load-bearing
  property is that sessions are interchangeable, and it holds in both directions: a cookie Go
  issued is accepted by FastAPI and vice versa, and the `/api/auth/me` payloads are
  byte-identical — including `created_at`, which needed `ISOFormat` because Python's
  `datetime.isoformat()` writes `+00:00` and six fixed fraction digits where Go's RFC3339Nano
  writes `Z` and trims trailing zeros. Also confirmed on the real database: Go logs in against
  the PBKDF2 hash **Python wrote**; a user created through Go logs in on **FastAPI**; logout on
  Go writes `sessions.token_hash = sha256(jti)` and the token is then refused by *both* stacks;
  five bad passwords produce a lockout that FastAPI reports with the identical message and
  remaining seconds (`Too many attempts. Try again in 899s.`); `GET /users` output diffs clean
  against FastAPI's; a 2FA secret enrolled through Go decrypts under `cryptography.fernet` with
  the same key, and the `qr_data_uri` is a real 530×530 PNG. A revoked-session desktop token,
  a non-admin hitting the admin surface, self-deletion, and a malformed user id (a clean 404,
  where Python raises and answers 500) all match too. No `ERROR` lines in the server log
  throughout; test rows were cleaned up afterwards.

  Test suite: 148 cases, zero skips. The golden-vector generator now also emits Fernet
  ciphertexts and `otpauth://` URIs — the latter pins percent-encoding, where Go's
  `url.QueryEscape` would have written `+` for a space and named the authenticator entry wrong.
  Deliberately **not** ported: `ensure_initial_admin` (Python still owns seeding) and the
  desktop bundle's `desktop_launch_authenticated` env-var path, which belongs to the local
  desktop app rather than a server. One incidental gap closed: `TOTP_ENCRYPTION_KEY` was
  undocumented in `.env.example` even though `postgres_user_repository.py` has always required
  it for any account with 2FA — now documented, and threaded through `compose.local.yml` as an
  optional variable so existing `.env.local` files keep working.

  Took one dependency, `github.com/skip2/go-qrcode` (MIT, no transitive deps), for the
  `qr_data_uri` the legacy admin page assigns straight to an `<img>` src. Writing a QR encoder
  by hand was not a good trade; the SPA will render this client-side in Phase 3, at which point
  the dependency can go.

- **Phase 1 is complete — progress, status and results are on Go too.** `GET /api/status/{id}`,
  `GET /api/results/{id}`, a new SSE stream at `GET /api/progress/{id}/events`, and
  `GET /ws/progress/{id}` kept bit-compatible so today's `frontend/js/websocket.js` talks to it
  unchanged. New packages: `internal/labels` (the masking port), `internal/progress` (the
  in-process fan-out) and `jobs.Snapshot` (the read side of the store).

  **The poll is gone.** A worker callback into `/internal/jobs/*` now publishes to a broker and
  every stream watching that job wakes at once; measured end-to-end on the live stack, a
  callback reached a connected SSE client in **30–40 ms**, against the 0–500 ms the FastAPI
  loop's half-second poll cost — and it costs one database read per *change* instead of two per
  second per connected client. A one-second backstop re-read stays for now, and it is not
  decoration: while FastAPI still runs jobs in-process, those writes land in the database
  without ever passing through this process, and the backstop is what lets a Go-served stream
  follow a Python-run job. It can be lengthened to a pure lost-callback net once dispatch is
  Go-owned. Both transports re-read the row when woken rather than trusting a payload on the
  signal, so there is exactly one source of truth for what a client is told.

  **Verified live, side by side.** Across every job in the local database, all 16 admin
  responses (`/api/status` and `/api/results`) are identical to FastAPI's, and `/api/status` is
  identical byte-for-byte. Two Python WebSocket clients — one against each stack, on the same
  job — received **frame-for-frame identical messages**, same keys, same order, same values,
  both closing cleanly on completion; the Go one was driven only by the backstop, since the
  writes went straight to the database. The callback path was exercised separately end to end
  (`progress` ×3 then `complete`), and a failed job's payload matches too. An IDOR probe returns
  the same 404, with the same wording, for a job that belongs to someone else and one that does
  not exist — on `/api/status`, `/api/results`, the SSE stream and the WebSocket handshake.

  **One deliberate divergence, hardening:** the WebSocket rejects a cross-origin handshake
  (Starlette does not check `Origin`). The socket authenticates with the session cookie, so
  without that check any page could open one on a visitor's behalf; `SameSite=Strict` already
  withholds the cookie cross-site, and this is the second lock. Confirmed live — a handshake
  from another origin gets a 403.

  **A real leak found and closed on both stacks — `job.error` bypassed the label map.**
  `progress_for_user`/`sanitize_for_user` were applied to the stage, the message and the
  results, but `job.error` was passed through untouched on `/api/status`, `/api/results` and the
  WebSocket. A real failure from this pipeline reads `model_artifact_missing:yolov8n.pt` — two
  jobs in the local database still carry exactly that — so any non-admin whose job failed was
  handed the model name every other field goes to lengths to hide. Fixed in the Go endpoints
  first, then in the FastAPI app: `routes_results.py` gained a `_visible_error` helper used by
  both routes, and `websocket_progress.py` masks the same field. Both now answer
  `model_artifact_missing:Modelo A.pt` to a regular user and the real text to an admin, verified
  live on all three surfaces against both stacks. `sanitize_for_user` returns `None` unchanged,
  so a successful job still serialises `"error": null`. Python suite went 300 → 305 tests with
  the same 8 pre-existing errors (6 are `pytest` missing from the runtime image, 2 need the
  model weights) and zero failures before and after — measured, by running the suite with the
  change stashed and unstashed.

  One real bug the live diff caught and nothing else would have: result payloads were being
  decoded through `float64`, so a stored `0.0`/`10.0` came back as `0`/`10`, and any integer
  above 2^53 would have silently lost precision. `jobs.Get` now decodes with `UseNumber`, and
  masking passes `json.Number` through untouched (it is a named type, so the type switch does
  not mistake it for text).

  Test suite: 190 cases, zero skips, race-clean. The masking port is cross-checked against the
  live Python implementation — the full label table entry by entry, every progress percentage
  from -5 to 104, and a nested payload — because a name present in one table and not the other
  is a leak on whichever stack is missing it.

  Second dependency taken: `github.com/gorilla/websocket` (BSD, no transitive deps). A
  hand-rolled frame codec in a control plane is where subtle bugs live, and the endpoint has to
  stay bit-compatible with a client already in the field.

  Two cosmetic non-differences an operator diffing the stacks should expect: Go's
  `json.Encoder` appends a trailing newline, and Go sorts JSON object keys where Python
  preserves insertion order. Neither is observable after `JSON.parse`.

- **Phase 2 started — migration 0009 and the `queued` state, on both stacks.** The schema
  foundation everything else in this phase sits on: `jobs.external_task_id`,
  `jobs.dispatched_at`, `jobs.pool` (backfilled from `module_id`, with a value constraint), a
  partial `ix_jobs_dispatch_watchdog` on `dispatched_at` for the reconciler's sweep, and
  `queued` added to `ck_jobs_state`.

  **The state was the risky part, and it is not a schema-only change.** `PostgresJobRepository`
  builds a `JobStatus` from whatever the row says, so a value the enum did not know would raise
  rather than degrade — a job the Go side queued would have broken every Python read of it.
  Three more places decided "is this job still active?" by listing states by hand: the enqueue
  quota, the duplicate-job check, and the upload-delete guard. A queued job missing from any of
  them means a user can exceed their quota, or delete the upload out from under a job that is
  about to run. Those literals are now one `ACTIVE_JOB_STATES` tuple in `job_repository.py`
  that all three read, which is the actual fix — the duplication is what made this dangerous.
  On the Go side `isLive` gained `queued` too: without it the *first* worker callback after
  dispatch would be dropped as late and the job would sit at 0% forever. The legacy frontend
  needed nothing — its batch renderer passes a literal `'processing'` and only branches on
  `completed`/`failed`, so an unknown state passes through harmlessly.

  `pool` is deliberately **nullable**: the FastAPI enqueue path is still in service and does not
  set it. Tightening it to NOT NULL belongs in a later migration, once that path is gone.

  **Verified against the live database.** 0008 → 0009 applied cleanly, `pool` backfilled
  correctly (`hide_video_1`→cuda, `hide_video_2`/`hide_image_1`→cpu), constraints and the
  partial index in place. A job written in the new state round-trips: Python reads it as
  `JobStatus.QUEUED`, Go's `/api/status` reports `"status":"queued"`, a worker callback against
  it is **applied** (`{"applied":true,"state":"processing"}`) rather than dropped, the
  duplicate-job check counts it, and `DELETE /api/uploads/{id}` refuses with *"Este arquivo esta
  sendo processado"*. The skew gate was exercised in the direction that matters: with the
  database on 0009 and a Go build expecting 0008, `/health/ready` returned 503
  `migration_required` and every API route served maintenance — fail-closed, as designed — and
  went green once rebuilt.

  Two tests exist to stop this drifting. The migration duplicates `POOL_MODULES` rather than
  importing it (a migration must keep emitting the same SQL forever), so a test reads the
  worker's table out of `engine/beam_app.py` with `ast` — no import, so it runs in CI where
  `beam-client` is absent — and fails if the two disagree. And a Go test reads
  `backend/persistence/database.py` to assert both revision gates name the same revision; if
  they diverge, one stack serves maintenance to every request while the other serves traffic.
  Incidentally fixed `test_default_expected_revision_tracks_current_migration_head`, which
  hardcoded `"0008"` despite its name — it now derives the head from the migration files, so it
  tests what it claims and stops being a chore on every migration.

  Python suite 305 → 316, zero failures, same 8 pre-existing errors. Go suite race-clean.

- **Phase 2 — `internal/objectstore`: SigV4 signed by hand, pinned against botocore.** The
  bucket client the upload and export routes need: `CreateMultipart`, `PresignUploadPart`,
  `ListParts`, `CompleteMultipart`, `AbortMultipart`, `PresignGet`, `Head` and `Delete`, plus
  the path-escape guard ported from `object_store.py::_validate_key`. Roughly 830 lines
  including the SigV4 implementation, and **no new dependency** — the AWS SDK would have
  brought about fifteen modules to provide eight calls.

  Writing a signer is only defensible if it can be held to the reference, so it is:
  `testdata/generate.py` emits vectors from **botocore itself** — twelve presigned URLs and five
  header-signed requests, over keys chosen for the encodings that break signers (a space, `+`,
  `&`, a literal `%`, non-ASCII, and the characters SigV4 calls unreserved but Go's escaper does
  not). Each presigned URL carries the instant it was signed, so the Go test reads that back and
  signs at the same moment; all seventeen match. Same arrangement as
  `internal/authcrypto/testdata`, and it runs in CI, where boto3 is absent.

  **The vectors immediately earned themselves — they caught two real bugs.** `objectURL` built
  its path with `path.Join(endpoint.Path, bucket, key)`, and against an endpoint with no path of
  its own that yields `bucket/key` with **no leading slash**: a perfectly valid-looking URL
  whose canonical request is wrong, failing only as `SignatureDoesNotMatch` against a live
  bucket. And the emitted URL left `+`, `=` and `&` literal in the path — legal, and the
  signature was correct either way, but botocore percent-encodes them and a bare `&` in a path
  handed to a browser is asking for an intermediary to mangle it. A third was caught in the
  generator rather than the signer: it used botocore's generic `SigV4Auth` where boto3's S3
  client uses `S3SigV4Auth`, which is the one that signs `x-amz-content-sha256`.

  **Verified live against a real S3 implementation**, not only against vectors: a throwaway
  MinIO, a two-part 5 MiB multipart upload pushed through presigned URLs by a bare HTTP client
  holding no credentials (exactly what the browser has), parts listed back with the right sizes,
  completion submitted **deliberately out of order** to prove the client sorts, the assembled
  object downloaded through a presigned GET and compared byte for byte, then deleted. A URL with
  four characters of its signature altered is refused. `AbortMultipart` releases the parts and
  is idempotent, so a retry is not an error. Those tests are opt-in through
  `HIDEVIDEO_TEST_S3_ENDPOINT` so CI does not trip over them.

  One trap handled that is easy to miss: `CompleteMultipartUpload` answers **200 and then
  reports failure in the body**, streaming whitespace while S3 assembles the object. Reading the
  status as the answer would record a completed upload that does not exist, so every response is
  scanned for an `<Error>` regardless of status.

- **Phase 2 — `/api/multipart/*` on Go, except completion.** `POST /start`,
  `GET /{id}`, `POST /{id}/parts/sign` and `DELETE /{id}` now serve from Go, against the
  object-store client above. New packages: `internal/uploads` (the multipart half of
  `upload_repository.py`, including the advisory-lock-guarded reservation) and
  `internal/multipart` (the service: idempotency, part accounting, the state machine). The API
  never sees the file bytes — it admits the upload, opens a multipart against the bucket, and
  hands out presigned URLs the browser PUTs to directly.

  **Completion deliberately stays with FastAPI, and this is the interesting finding.**
  `POST /{id}/complete` does two things: assemble the object, which is control plane, and
  validate the media, which is not. The validation reads frame counts through
  `cv2.VideoCapture` — **OpenCV, not ffprobe** — and OpenCV's `CAP_PROP_FRAME_COUNT` is an
  estimate for several containers that ffprobe does not reproduce. Porting it to Go would mean
  a video one stack accepts and the other rejects, and `media_facts` that disagree with what the
  pipeline later sees. It is genuinely engine work. Completion moves over when validation
  becomes a cpu-pool job, which is blocked on Beam dispatch — the next slice. The local edge
  carves out that one path with a regex `location`, which nginx gives precedence over the
  prefix.

  **Verified end to end against real Postgres and real MinIO, with both stacks running.** Go
  admitted a 40 MiB upload and signed three parts; a client holding no credentials PUT all three
  straight to the bucket; `GET /{id}` then reported the parts and their sizes from the bucket;
  re-signing returned **none** (a resumed upload does not re-send what already landed); and
  FastAPI completed the upload Go had started — the cross-stack handoff — assembling all 40 MiB.
  That file was random bytes behind an MP4 header, so validation rejected it and marked the row
  `rejected`/`deleted`, which is the step working. A real ffmpeg-generated MP4 then went through
  the whole path to `state=available` with correct `media_facts` (320×240, 10 fps, 30 frames).
  Idempotency holds live: a repeated `start` returns the same upload, leaves one row, and opens
  **no second bucket upload**; the same key for a different file is refused. A second
  authenticated user gets 404 on every route for someone else's upload, and the row is untouched.

  **Three parity gaps the live comparison caught**, none of which unit tests would have: Go's
  errors rendered as `multipart: upload rejected: unsupported media type` — a Go error chain in
  the user's browser — where Python says `Unsupported media type for multipart upload`; and two
  field bounds (the size ceiling and the idempotency-key pattern) answered 400 where pydantic
  answers **422**, because it enforces them on the request model before any business rule runs.
  All three fixed; all four rejection cases now match Python on both status and message. The one
  remaining difference is that a 422 body carries a string where FastAPI emits pydantic's
  structured list — the same known difference as the auth routes, and the legacy frontend
  renders that list as `[object Object]` anyway.

  Also fixed: `/health/ready` still reported `direct_r2_upload: false` from a hardcoded
  constant. It now tracks whether the routes are actually mounted, so an operator is not sent
  looking in the wrong place.

- **Phase 2 — `POST /api/process` on Go.** Module authorization, execution routing, upload
  ownership, the full request validation, and the advisory-lock enqueue with its quotas. Three
  new packages: `internal/jobconfig`, `internal/execpolicy`, and `jobs.Create`.

  **The sixty-parameter request is the substance here, and its bounds are cost controls.**
  `uap_epochs`, `hv4_steps`, `batch_size` and `quality` decide how long a job occupies a GPU
  billed by the second; `eps` decides whether the output is usable at all. A table that size
  cannot be kept in step by eye, so `ProcessRequest` is dumped from pydantic into
  `testdata/fields.json` and a Go test compares the table field by field — name, type, default
  and every bound. A field in one and not the other fails the build with a message saying which
  way the leak runs: a missing field would be silently dropped from the config the engine reads,
  and an extra one would be stored on jobs nothing knows how to run. All 54 fields match.

  The routing decision is pinned the same way. `recommend_route` weighs six thresholds against a
  capability report, and the control plane always supplies the *web* one, which declares
  nothing — so the outcome collapses to a function of module and requested route, but the
  reasons are user-facing Portuguese assembled from those thresholds. All 18 combinations are
  recorded from Python and reproduced exactly.

  **The job is enqueued as `pending`, not `queued`, and that is deliberate.** Nothing dispatches
  yet, so it is left in the state the existing Postgres lease worker already claims — which
  means the route could be cut over and exercised *before* the worker platform exists. Dispatch
  moves it to `queued` with the task id when Beam lands.

  **Verified live against the real database, both stacks up.** A request through Go produced a
  row with the right module, `pool = cpu` (Go sets it; Python leaves it null), 58 config keys and
  the routing decision recorded, plus the `created` event. `PostgresJobRepository.claim_next` —
  the *existing Python worker's own claim query* — then claimed that row and read it back
  correctly: right owner, right upload, all 58 keys, `eps` intact. The same request to both
  stacks returns byte-identical responses down to the Portuguese reason strings, and the two
  stored configs have the same key set with **no differing values**. Quotas hold across the
  cutover in both directions: a second job on the same upload is refused 429 *"This upload
  already has an active job"*, and Python refused an enqueue because the job **Go** had created
  counted against the account's limit.

  Two environment gaps this surfaced, neither caused by the change: the distributed worker will
  not start locally because the model-release registry from 0008 was never seeded
  (`active_release_mismatch`), which is the same onboarding gap as the missing
  `scripts/fetch_model_release.py`; and every upload in the local database had been swept to
  `deleted` by retention. Related: `/api/process` accepts an upload in any state, matching
  Python — with an in-process pipeline that merely fails, but once dispatch is real it means
  paying for a container start on media that is already gone. Worth refusing a non-`available`
  upload when the reconciler slice lands.

- **Phase 2 — Beam dispatch.** `internal/dispatch` hands an admitted job to the task queue and
  `jobs.MarkDispatched` moves it `pending → queued` with the task id and `dispatched_at` —
  the columns migration 0009 added.

  **The transport needed establishing rather than assuming.** Beam's Python SDK enqueues over
  **gRPC**, through a stub id obtained by preparing a runtime — none of which a Go server can
  do, and reproducing it would mean reimplementing an internal protocol. A *deployed* task queue
  also answers plain HTTP, and that is what this uses: the request shape is the one the SDK
  itself prints as a deployment's invocation snippet (`POST`, a JSON body of the handler's
  keyword arguments, `Authorization: Bearer`), so it is the platform's public contract rather
  than a private one copied by hand. The response shape is *not* documented there, so an
  accepted task whose body carries no readable id is still treated as accepted — losing the id
  costs only a cross-reference in Beam's dashboard, and the reconciler sweeps on `dispatched_at`,
  which is always set.

  The payload is pinned to the workers: a test reads the `process_cpu`/`process_cuda`/
  `process_whisper` signatures out of `engine/beam_app.py` with `ast` — no import, so it runs in
  CI where `beam-client` is absent — and fails if the keys Go sends and the arguments the
  handlers take disagree. A parameter added to a handler that nothing sends would otherwise
  surface as a TypeError inside a container that has already been started and billed, long after
  the call that caused it returned 200.

  **A refused dispatch fails the job rather than leaving it pending.** With a task queue as the
  only worker, a pending row nothing claims would sit consuming the account's quota with no sign
  of trouble; a visible failure the user can retry is the honest outcome. `error_summary` gets a
  classified reason (`dispatch_failed:no_pool_configured`, `dispatch_failed:platform_unavailable`)
  and the client a 503, which is the status that reads as "try again" rather than "this request
  was wrong". That becomes the reconciler's job when it lands, at which point an undispatched job
  can be retried on a timer instead. The converse case is handled the other way: if the *task*
  was accepted and only the state write failed, the request still succeeds — the worker's first
  callback moves the row on regardless. Dispatch also runs on a context detached from the
  request, so a client that gives up mid-call cannot leave a job accepted by the platform but
  never marked queued.

  **The dispatcher is optional, and that is what keeps the route testable.** With no
  `HIDEVIDEO_BEAM_*` configured, an admitted job stays `pending` for the Postgres lease worker —
  how the route behaved before the queue existed, and what makes local development work with no
  Beam account at all.

  **Verified live against the real database**, dispatching to a stub that speaks the documented
  contract: a job went to `queued` with `external_task_id` and `dispatched_at` set, the stub
  received `POST /cpu` with the bearer token and a body carrying exactly the six keyword
  arguments (including the `input_key` a credential-less worker needs to find its input), and the
  worker callbacks then drove it `queued → processing → completed` with the task id preserved. A
  refusing platform produced `failed` + `dispatch_failed:platform_unavailable` + 503; a module
  whose pool has no deployment produced `dispatch_failed:no_pool_configured` rather than a job
  accepted and lost.

- **Phase 2 — the reconciler.** `internal/reconciler` sweeps on a ticker for work that has
  stopped moving and either gives it another attempt or fails it. This replaces the Postgres
  lease reaper, which worked from a lease Beam workers do not hold.

  Beam owns worker liveness; what it cannot cover is the gap *between* the two systems — a
  dispatch that never landed, a task accepted whose container never started, a worker that ran
  and whose completion callback was lost. Each leaves a row saying "in progress" forever, holding
  the account's quota and telling the user something is happening when nothing is.

  **Three states, three timeouts**, because they mean different things: `pending` with no
  `dispatched_at` never reached the platform (2 min), `queued` is waiting on a cold start
  measured in seconds (5 min), `processing` may be inside one long pipeline step (30 min). The
  defaults are deliberately generous — sweeping too eagerly restarts a job that was working and
  throws away the GPU time it had already spent. Each failure records which way it died
  (`dispatch_failed:never_reached_the_worker_platform`, `dispatch_timeout:no_worker_started_the_job`,
  `worker_timeout:no_progress_reported`) so whoever reads it can tell a platform that never took
  the work from work that started and stopped.

  **Two safety properties carry the design.** Every write is conditional on the `updated_at` the
  sweep read, so a worker that reported in between the scan and the decision keeps its job — the
  reconciler is a backstop, not an authority on liveness. And a session-level advisory lock
  (884220, outside both ranges the Python app uses) makes the sweep single-flight across
  instances; it is non-blocking, because a missed pass costs nothing and queueing behind another
  instance would only pile up sweeps that find the work already done. It is held on one acquired
  connection, so a crashed process drops it rather than wedging the sweep.

  **This let the dispatch-failure path become the right one.** `POST /api/process` no longer
  fails a job the platform would not take; it leaves it `pending` with no `dispatched_at` — which
  is exactly what the sweep looks for — and reports `pending`, the state the row is really in. A
  platform blip now resolves itself instead of burning the user's request. That was only safe
  once something existed to pick the job up.

  **Verified live against the real database**, with a stub that refuses and then accepts. A
  refused job was admitted `pending`, retried as attempts 1, 2 and 3 — the stub saw
  `attempt: [0, 1, 2, 3]`, so the number a worker is told matches the one recorded — and then
  failed with `dispatch_timeout:no_worker_started_the_job`, leaving a history of
  `created → queued ×3 → failed`. A job planted as `processing` at 40% with a worker an hour
  silent came back to `queued` at 0% with the dead worker cleared and re-dispatched. A job
  reporting progress every 6s against a 15s timeout was untouched: attempt still 0, worker
  preserved. And with **two instances sweeping every second for eight seconds**, the job advanced
  two attempts, not sixteen — one per timeout window, not one per instance per tick.

- **Phase 2 — media validation as a cpu-pool job, and `/complete` on Go.** The last route held
  back by compute has moved. `engine/beam_app.py` gains a `validate_upload` handler — its own
  deployment on the CPU profile, no GPU and no weights, because a probe reads a file rather than
  running a model — which downloads the object, checks its size, hashes it, checks its magic
  bytes and probes it with the same OpenCV the pipeline uses, then posts the verdict to
  `/internal/uploads/{id}/{validated,rejected}`.

  **This is the change that makes the whole thing asynchronous, and it moves work the client has
  to do.** The probe cannot answer inside the request any more, so `POST /complete` assembles the
  object, records `uploaded_unverified`, asks a worker, and returns with `media_info` empty and
  `state` saying where the upload really is. `frontend/js/multipart-upload.js` now waits for the
  verdict — polling `GET /api/multipart/{id}`, which gained `media_info` and `validation_error`
  so both outcomes are readable from it — and surfaces a rejection's reason rather than handing
  the caller a file nothing has looked at.

  **`POST /api/process` now refuses an upload that is not `available`**, which closes the gap
  flagged two slices ago. Python did not check this: with an in-process pipeline the job merely
  failed. Dispatching one now means paying for a container to open a file that was rejected, or
  never validated at all. The refusal is a 409 and says which case it is, because "still being
  checked" is worth waiting for and "not available" is not.

  Three things make the async hand-off safe. The verdict callback is **not** best-effort like
  progress is — a lost one strands the upload — so the worker raises on a failed post and lets
  Beam retry the whole task; the control plane treats a repeated verdict as a no-op
  (`applied: false`), so running it twice costs nothing. The reconciler gained a second sweep for
  uploads sitting `uploaded_unverified` past a timeout, claiming each by bumping `updated_at`
  before re-requesting so a verdict that landed in the meantime wins and the next pass does not
  pick up the same upload. And the dispatch contract test now covers both payload types:
  `validate_upload` takes a different set of arguments from the pipeline handlers, and sending
  one where the other is expected would unpack as garbage inside a container that had already
  been billed.

  **Verified live end to end.** An upload completed to `uploaded_unverified`; `/api/process`
  refused it with *"O arquivo ainda está sendo verificado"*; the worker received the task with
  the right object key, kind and declared size; the verdict landed and the row became
  `available/available` with its hash and `media_facts`; `/api/process` then queued a job. A
  repeated verdict answered `applied: false` and left the row untouched. A rejected upload became
  `deleted/rejected` carrying its reason, the client's poll read that reason back, and processing
  it was refused. The reconciler was seen re-requesting a verdict that never came.

  One bug worth recording because of how it hid: wiring the validator into `main.go` was a string
  replace that silently missed after gofmt realigned the struct fields, so the callback route was
  never mounted and the worker's verdict got a 404. Every other edit in this work asserted its
  anchor first; that one did not.

- **Phase 2 — downloads and previews as signed redirects.** `GET /api/export/{id}`,
  `GET /api/stream/{id}` and `GET /api/video/original/{id}` now serve from Go. None of them
  reads any media: each checks who is asking, then answers **302** to a URL the client fetches
  straight from the bucket. That is what keeps a multi-gigabyte download off a $2/month
  instance, and it is what the signer was built for.

  **The download filename was the interesting constraint.** A redirect cannot set
  `Content-Disposition` — the API never sees the response — so it has to travel inside the
  signed URL as S3's `response-content-disposition`, which means it is *covered by the
  signature* and a client cannot rename someone else's file by editing the URL. The header is
  the RFC 6266 pair: a sanitised ASCII `filename` (control characters, quotes and backslashes
  become underscores, per rune rather than per byte so an accent does not become two) plus
  `filename*=UTF-8''…` so the real name survives where it is understood. Names still read
  `approved_<original stem>.<ext>`, as they did.

  **Rescale stays on Python, and the edge splits on the query parameter.** `?resolution=WxH` is
  ffmpeg work that cannot answer inside the plain navigation the download button performs
  (`window.open`), so it belongs on a worker — and that needs a client able to wait for a job,
  which is Phase 3's. An nginx `map` on `$arg_resolution` picks the upstream; Go answers **501**
  if such a request reaches it anyway, rather than silently handing back the unscaled file, which
  is the failure that would be hardest to notice. The eventual design is neat: a rescale becomes
  its own cpu-pool job with its own `job_results` row, so `/api/export/{rescale_job_id}` needs no
  special case at all and the `resolution` parameter disappears.

  **Verified live against real MinIO**, following the redirect from inside the network: 302 with
  `Cache-Control: no-store`, then 200 with `Content-Type: image/png`, the full
  `Content-Disposition` in both forms, and bytes whose sha256 matched the object exactly. The
  stream route carried no disposition. A URL with four characters of its signature altered was
  refused by the bucket with 403. Through the edge, `?resolution=1080x1920` was answered by
  Python while everything else was answered by Go — the query-argument split working.

  One thing the export routes do *not* inherit: `routes_export.py::_cleanup_after_download`,
  which deletes the upload and the job once a download finishes. It is dead code there — no
  route references it — and with a redirect the API never learns the download happened, so it
  could not be ported even if it were live. Retention already expires both.

- **Phase 2 — `/api/runtime/*` on Go.** `GET /capabilities` and `POST /recommend`, both behind
  the session check the Python router applies at the router level. Small, because
  `internal/execpolicy` already existed and was already pinned: `recommend` is that package plus
  the same 409 envelope `/api/process` uses, and `capabilities` is a constant.

  A constant because it describes the *client*, and from a browser there is nothing to probe —
  the desktop app measures its own machine and sends that instead. Declaring zeros is the honest
  answer, and it is what makes every module's local profile fail. The document is compared field
  by field against what Python emits, reusing the `web_report` already captured in the execpolicy
  vectors.

  **The live comparison is worth recording because it looked like a total failure and was not.**
  Compared against the local stack, all 18 module/route combinations differed. That is a
  *configuration* difference: `is_desktop_runtime()` is true when an install has no distributed
  workers, so the local Python app answers as a desktop runtime and reports the container's real
  hardware — which makes `hide_video_2` and the image modules come back `local_supported: true`.
  Go is a server and is never a desktop runtime. Run against a Python instance with
  `HIDEVIDEO_DISTRIBUTED_WORKERS=1`, which is what the web tier actually is, `capabilities` is
  identical and **all 18 recommend combinations match on both status and body**.

- **Phase 2 is nearly closed.** Auth, progress, status, results, uploads, dispatch,
  reconciliation, downloads and routing all serve from Go. What the plan still lists under this
  phase and has not been done: `/api/upload-reference-face` and `/api/compress/{id}` as async
  cpu-pool jobs, and the export rescale as one — all three are the same shape as the media
  validation that landed above, and all three need a client that can wait for a job, which is
  what Phase 3 brings. The legacy chunked upload stays as the fallback the direct path falls back
  *to*.

  Still unverified against real Beam: the account, the deployments and the four invoke URLs this
  plan lists as not started. That is the single largest piece of unproven ground in the rebuild.

- **Phase 3 started — `webapp/`, the SPA's foundation.** A Next.js static export with strict
  TypeScript, hand-scaffolded rather than generated: the API client, the session, sign-in
  including the second factor, and a module list. Small on screen, but it settles every decision
  the rest of the phase builds on.

  **Static export because there is no server.** Cloudflare serves the files at the root and
  routes `/api` and `/ws` to Fly, so both halves share an origin — which is what makes the API's
  `SameSite=Strict` cookie work and means this code never holds a token. No server components,
  no route handlers; every byte of data is fetched from the browser at runtime.

  **The two build gates the plan called for are in place and both were load-bearing
  immediately.** `emit-headers.mjs` writes a Content-Security-Policy with **no `unsafe-inline`**,
  by hashing the inline bootstrap Next emitted for that exact build and naming those hashes in
  `script-src`; verified by re-hashing every inline script in the export and confirming all ten
  are covered, with neither `unsafe-inline` nor `unsafe-eval` present. It emits the Pages
  `_headers` file *and* the nginx include the local proxy uses, from the same values — a CSP that
  is strict in production and lax in development is one that gets discovered in production. That
  include is generated, not committed, because a stale copy would block the very scripts it is
  meant to allow.

  `check-bundle.mjs` reads the denylist out of `labels.py` rather than copying it, and it fired
  on the first run — on `clip`, which is a CSS property and appears in React as `clipPath` and
  `clipboardData`. Real false positives, and the fix is the interesting part: a leaked name
  arrives as a *value*, so all-lowercase and all-uppercase entries are matched only as whole
  quoted strings, while anything with a digit, a separator or mixed case — `yolov8n`,
  `ViT-B/32`, `ArcFace` — is matched anywhere. That keeps the strict half strict.

  **A security finding on the way in.** The Next version pinned from memory (15.5.4) carries a
  critical advisory; 15.5.23 fixes it but leaves two transitive highs (`sharp`/libvips,
  `postcss`) whose only fix is Next 16. On a greenfield app with nothing depending on framework
  internals that is the cheapest it will ever be, so the app is on **16.3.2 with zero
  advisories**.

  Verified in the shape it deploys in: the local edge grew a second listener on **:8081** that
  serves the export at the root with `/api` and `/ws` proxied to Go — one origin, root-absolute
  asset paths resolving, sign-in and `/me` working on the session cookie alone. Port **:8080**
  keeps serving the old frontend against the same API, so the two run side by side while the
  rewrite proceeds.

  **Next in Phase 3:** upload (the multipart client, which now has to wait for validation),
  the schema-driven config form for all six modules, `useJobProgress` (SSE → WS → poll), and
  comparison/export. Then admin and desktop-authorize. No Playwright yet — the parity suite the
  plan asks for needs enough screens to compare.

- **Phase 3 — uploads in the SPA.** `webapp/src/lib/upload.ts`, the `useUpload` hook and a
  screen at `/upload/`. Both transports, and the client **asks which one it may use** rather
  than inferring it from a failure: `/health/ready` already reports `direct_r2_upload`, and the
  answer is genuinely not derivable here — the flag is off in a local environment by policy and
  on in production, so guessing from a status code means discovering it by failing a request
  first.

  Direct is presigned parts PUT straight to the bucket, adaptively concurrent, signed in
  batches of 64 so a URL is not already expired by the time its part is reached. Chunked is the
  legacy `/api/uploads/*` append, sequential because the server tracks one committed offset per
  upload, and it is what the direct path falls back *to* on a 503 — the status the API answers
  when the bucket is unreachable, and the only one worth falling back on. Resume keeps just the
  idempotency key in `sessionStorage`: handing the same key to `start` returns the same upload,
  and the server then reports which parts the bucket already holds, so a local part list would
  only be a second, staler copy of something authoritative.

  **The interesting part of the screen is the wait that is not the network.** Completing a
  direct upload assembles the object; a worker opens it afterwards, and until that verdict
  lands `POST /api/process` refuses the upload. So the client polls for it, and `validating` is
  its own phase with an *indeterminate* bar — a full bar that is not finished is how someone
  decides the app is broken and reloads.

  Two things this exposed, both of which would have failed only in a browser:

  **The CSP blocked the upload it was written for.** `connect-src 'self'` covers the API, and
  the direct PUT is a fetch to the *bucket's* origin — not the navigation an export redirect
  performs, which is why the original comment reasoned its way to the wrong conclusion. That
  origin is not knowable from the code, so `emit-headers.mjs` now takes
  `HIDEVIDEO_BUCKET_ORIGIN`, validates it, reduces it to an origin (a path in a CSP source is
  either ignored or silently narrowing) and names it in `connect-src`, `img-src` and
  `media-src`. Unset means same-origin only, which is right for a build whose uploads go
  through the API. Also removed the one inline `style` attribute that had been sitting in the
  login page since the scaffold — `style-src 'self'` blocks a style attribute exactly as it
  blocks a `<style>` block, so the progress bar is a native `<progress>` rather than a div
  whose width would have to be inline.

  **Presigned URLs were signed with an address no browser can reach.** `objectstore.Client`
  built every URL from `R2_ENDPOINT_URL`, which locally is `local-object-store:9000` — a name
  that exists only on the compose network. Every presigned URL is handed to a browser, so the
  direct upload and the export redirect were both unexercisable from the real UI. Added
  `R2_PUBLIC_ENDPOINT_URL`: server-side calls keep using the endpoint, presigning uses the
  public one, and it defaults to the endpoint so production (where R2 has one address) is
  unchanged. It is covered by the local isolation guard, because it is the address that ends up
  *inside* a signed URL. Worth stating plainly: SigV4 signs the Host header, so this changes
  what is signed and not merely where the request goes — whatever serves that address must pass
  the Host through unchanged.

  **Deliberately not done: enabling direct upload locally.** `HIDEVIDEO_DIRECT_R2_UPLOAD` must
  be `0` when `HIDEVIDEO_ENVIRONMENT=local`; both `engine/environment_policy.py` and the Go port
  refuse to start otherwise. Relaxing a fail-closed guard to make a test easier defeats the
  thing it exists for, so the local stack exercises the chunked path — which is exactly what the
  plan keeps it for — and the direct path is exercised against a second, non-local control plane
  run against the same database and bucket. That rig is written down in
  `deploy/local-edge/README.md` rather than left in shell history.

  **Verified live, by running `upload.ts` itself** under node against the running stack — the
  real module, the real routes, through the edge; only a cookie jar and a `sessionStorage` were
  supplied. Chunked through `:8081`: readiness reported `direct_r2_upload: false`, the client
  chose chunked unprompted, the file landed with `{width: 640, height: 480}` and `/api/process`
  queued a job on it. Direct against the second control plane: `start` → `sign` → **PUT to
  `127.0.0.1:9000` answered 200**, which is the public-endpoint signing proven — MinIO
  recomputed the signature over the host it received. A 40 MB file went as three parts that hit
  the bucket **out of order (3, 1, 2)**, so the concurrency is real, and completion reassembled
  them in order. A simulated worker verdict ended the wait (`applied: true`) and the upload
  became processable; the rejection callback surfaced the worker's reason verbatim through
  `UploadRejected`. A 40 MB `.png` was refused with *"File exceeds the 20 MiB limit"* — the
  per-kind rule, reported as the message it is. And with the bucket pointed at a dead port, the
  client was told direct was available, got a 503 from `start`, and finished the upload on the
  chunked transport without the caller knowing.

  One incidental fix, found the hard way: `deploy/local-edge` bind-mounted `webapp/out`, and
  `next build` deletes and recreates that directory — so the mount pointed at a deleted inode
  and every page 404'd after a rebuild, with nothing in the logs to say why. It mounts `webapp`
  with the root at `out` now.

  **Not exercised live:** resume after a reload (the mechanism is server-side and covered by the
  Go tests, but the client half has not been driven through a real interruption) and the
  five-minute validation timeout.

  **Next in Phase 3:** the schema-driven config form for all six modules, `useJobProgress`
  (SSE → WS → poll), and comparison/export. Then admin and desktop-authorize.

- **Phase 3 — the config form, and the endpoint that describes it.** `GET /api/config-schema`
  (`go/internal/configschema`) plus `webapp/src/lib/schema.ts` and a `/process/` screen. All six
  modules, fifty-odd parameters, and **not one field name written into the SPA**.

  That is the point of it. Several controls are named after real models and techniques, hiding
  those from a regular user is what `labels.py` and its Go port enforce on every other response,
  and `check-bundle.mjs` refuses to ship a bundle containing them — so a form authored in the
  client would either leak the names or fail the gate. The server describes the form instead and
  the client renders whatever it is handed. This is the **replacement for
  `backend/auth/page_filter.py`**: the same rule (decide on the server, before serialisation),
  the same admin/user wording split it encoded as `<!--A-->`/`<!--U-->` pairs, as data rather
  than markup surgery.

  Two filters, and they are different. Wording follows the *role*. The set of modules follows
  the *grants*, so a form ending in a 403 is never offered.

  **Defaults and bounds are read from `jobconfig`, not repeated.** A new `jobconfig.Describe`
  exports the contract the request is validated against, so the schema cannot advertise a range
  the route would reject or a default it would not apply — a form and a job that disagree about
  a default is the sort of thing nobody notices until a result is wrong. Tests hold that line
  from four directions: every field is a real parameter, every default matches the one the route
  applies, every offered choice actually survives `jobconfig.Build`, and every condition names a
  field in the same module (one that does not is a control that silently never appears).

  **The leak test found the real boundary, and it is worth recording rather than papering
  over.** The first version asserted that the whole serialised non-admin document survives
  `MaskString` unchanged. It does not, and cannot: `target_model`, the value `yolo`, `method=pgd`
  are the *wire contract*, and the client has to send them back. So the assertion is on display
  strings — labels, hints, titles, choice labels, placeholders — and a second test,
  `TestWireIdentifiersAreNotHidden`, records the residual exposure deliberately, so it is visible
  in the suite instead of implied by a missing test. This is **not a regression**: the old page
  shipped `data-field="target_model" data-value="yolo"` to every role and swapped only the button
  text beside it. Closing it means opaque aliases translated server-side — a protocol change that
  would break parity with the legacy client while both are live.

  Two things the schema-driven approach buys immediately. `eps` renders as **`4/255`** rather
  than `0.0157`, derived from the *step* the server sent rather than from the field's name —
  naming a field in the client is exactly the coupling this avoids. And only *visible* fields are
  submitted: a weight belonging to an attack that is switched off was never a choice anyone made,
  and storing it would put a value in `jobs.config` that the form never showed, which is what a
  result gets explained by later.

  **Verified live, by running `schema.ts` itself** against the stack, as a real non-admin account
  created for the purpose. The admin document names YOLO, CLIP, FGSM and PGD; the same request as
  a regular user comes back with "Objetos", "Significado", "Rápido", "Preciso" and only the two
  modules that account was granted. Flipping `hash_attack` revealed `lambda_hash`; `eps` rendered
  as `4/255`; 18 of 23 fields were submitted; and the row in `hidevideo.jobs` came back
  `hash_attack=true, lambda_hash=0.3, quality=standard, eps=0.01568627450980392` — exactly what
  was on screen. `check-bundle` still passes with 42 names and none present, which is the gate
  that would have caught this being done the easy way.

  Two smaller things. The route set `Cache-Control: private, no-store` until it turned out
  `withSecurityHeaders` already sets `no-store` on every response; `private` adds nothing on top
  of it and differing from every other route for no benefit is worse than not, so the header came
  back out and the reasoning moved into a comment. And a reminder about images rather than code:
  `docker restart` restarts a container from the image it was *created* with, so the rebuilt
  binary was not running and the new route 404'd against a suite that passed. Recreate, do not
  restart.

  **Next in Phase 3:** `useJobProgress` (SSE → WS → poll) and comparison/export, which is what
  turns the queued job this screen produces into something a user can see and download. Then
  admin and desktop-authorize.

- **Phase 3 — watching a job, and getting the file back.** `webapp/src/lib/progress.ts`,
  `useJobProgress`, and a `/job/` screen that shows progress, then the comparison and the
  download. This closes the loop the plan set out: login → upload → configure → process → live
  progress → download, all of it from the SPA.

  **The ladder is SSE → WebSocket → poll**, and the ordering is not arbitrary. SSE is plain
  HTTP, so it survives an intermediary that will not carry an Upgrade, and `EventSource`
  reconnects on its own using the `retry:` the server already sends. The WebSocket stays because
  the API serves it bit-compatibly for the legacy client and because some proxies buffer event
  streams regardless of `X-Accel-Buffering`. Polling always works and costs a request a second.

  **The demotion rule is the subtle part, and getting it wrong is invisible.** A transport is
  abandoned only if it *never delivered a frame*. `EventSource` reports the server closing a
  finished stream as an `error` — which is exactly what happens every time a job completes — so
  demoting on any error would quietly move every successful job down to polling and nobody would
  notice, because polling works.

  The screen shows which rung is carrying it, because the three are not equivalent: a bar that
  looks slow under "consulta periódica" may not be slow at all.

  **Comparison and export are redirects, not streams.** `/api/export/{id}`, `/api/stream/{id}`
  and `/api/video/original/{id}` each answer 302 to a signed bucket URL, so they belong in an
  `href` or a `src` and the media never passes through the API. The download is an anchor rather
  than a fetch for the same reason, and the filename rides inside the signed URL because a
  redirect cannot set a header. The preview starts as a `<video>` and falls back to an `<img>`:
  the URL is a redirect, so its content type is not knowable until it has been followed, and the
  job record does not say which it produced.

  One limitation, stated rather than worked around: the job screen takes the upload id from the
  URL alongside the job id, because `/api/status` does not report which upload a job ran on and
  adding it would change a payload the legacy client also reads while both stacks are live.
  Without it the result is still shown and still downloadable — only the left half of the
  comparison is missing.

  **The local stack could not show any of this until now, and the fix was already built.** Every
  export redirect pointed at `local-object-store:9000`, which no browser resolves — the same
  defect `R2_PUBLIC_ENDPOINT_URL` was added for two slices ago. `deploy/local-edge/bucket.conf`
  now publishes the object store on loopback with the Host header passed through unchanged (SigV4
  signs it), the control plane signs against that address, and `HIDEVIDEO_BUCKET_ORIGIN` puts it
  in `img-src`/`media-src` so the strict CSP does not block the very previews the screen exists
  to show. All three are in the local-edge README as part of the standard setup.

  **Verified live by running `progress.ts` itself against the stack, once per rung.** A job was
  queued through the SPA's own upload and process path, then driven by the callbacks a Beam
  container would post. Each rung delivered `pending 0% → processing 10/45/90% → completed 100%`
  and stopped on its own; polling coalesced the 45% frame, which is what a one-second interval
  against 500 ms updates does and is worth knowing before someone reports it as a bug. Node ships
  no `EventSource`, so the SSE rung ran against a small `fetch`-based shim that exercises the real
  parsing path — `data:` lines, blank-line framing, comment heartbeats. The WebSocket rung
  demoted to polling on the first attempt, correctly: node does not send the session cookie on a
  handshake, the server refused it, and the ladder did exactly what it is for. With the cookie
  supplied the way a browser supplies it, the socket carried the whole job.

  **And the download works end to end from outside the compose network**: 302 → 200,
  `Content-Type: image/png`, `Content-Disposition: attachment; filename="approved_spa-sample.png"`
  with the `filename*=UTF-8''` form beside it, and bytes whose sha256 matched the object exactly.

  **Next:** admin (`/api/admin/{workers,models}`) and desktop-authorize, which is what Phase 4
  opens with. The Playwright parity suite the plan asks for now has enough screens to compare.

- **Phase 4 — the operator panel, and the access control under it.** `GET /api/admin/workers`,
  `GET /api/admin/models`, `POST /api/admin/models/{promote,rollback}` in `go/internal/admin`,
  and an `/admin/` screen carrying the queue, the model releases and the accounts.

  **This surface is for operators, not customers, and that is enforced by the API rather than by
  the client.** Five layers, each stopping something the others do not:

  1. a valid session at all (401 if not — distinct from 403, so a client knows whether logging in
     would help);
  2. the admin role, read from the *account* on every request rather than from the session token,
     so demoting someone takes effect on their next request instead of when their token expires —
     there is a test that demotes a user mid-session and asserts the next call is refused;
  3. for anything that changes state, a second factor enrolled on the acting admin. Promoting a
     release changes what every worker runs, and a stolen session cookie must not be enough. This
     is Python's rule (`routes_admin_models.py::_validate_action`), kept identical;
  4. for the same routes, a same-origin request. The session cookie is already `SameSite=Strict`,
     but this is the control that does not depend on a browser honouring the attribute. A request
     with **no** `Origin` header is refused rather than allowed — browsers send it on every POST,
     so its absence means the request did not come from a page on this site;
  5. a typed confirmation word, per action, so a mis-click is not a promotion and confirming a
     promotion cannot carry a rollback through.

  On top of that every payload is an allowlist rather than a row (`_safe_release` and friends,
  ported), and every mutation writes an attributable `model_update_events` row **in the same
  transaction** as the change — a promotion nobody can attribute is worse than one that did not
  happen. The one-active-release invariant is held by doing both writes behind a `SELECT … FOR
  UPDATE` on the target, and by failing closed when the target does not exist: promoting a
  missing release would otherwise retire the active one and leave nothing active at all.

  `RequireAdmin` in the SPA is deliberately *not* the control, and says so in its own comment —
  the bundle is public and the routes are guessable. It stops a regular user being shown a page
  whose every request would fail, and keeps the operator screens from being a discoverable part
  of the product for people they are not for.

  **The workers view is the one the plan asked for rather than the one Python had.** Python
  reported `pending_jobs` and a lease-holder list, which described the old Postgres-lease worker.
  This adds the queue as it actually is now: pending vs queued (admitted vs handed to the
  platform), the per-pool breakdown across the three Beam apps that cost very different amounts
  per second, the in-flight jobs with their worker and attempt number, and an `undispatched_jobs`
  count — admitted but never dispatched, exactly what the reconciler sweeps, so a number that
  stays above zero means it is behind or not running. Python's two keys are unchanged, which is
  what lets the edge move the route without the old admin page noticing.

  **The edge caught the exact failure its own footer warns about.** `/api/admin/` was still
  listed as Python's on the SPA origin, so every guard passed, every response looked right, and
  the payload was Python's — the cutover appearing to work when it was not. Both server blocks
  now route it to Go.

  **Verified live against both stacks.** A regular account is refused all four admin routes and
  `/api/auth/users` with `403 Admin privileges required`; an admin reads the queue and the
  releases. With no second factor, a same-origin promotion is refused with *"Ative o 2FA antes de
  alterar modelos"*; from `https://evil.example` and with no `Origin` at all it is *"Origem
  inválida"*. With 2FA genuinely enrolled through the API, the wrong word gives 400, an unknown
  release 404, and the right one promotes: the baseline went `approved/active` → `retired`, the
  candidate the other way, and the audit trail distinguishes `release_promoted` from
  `release_rollback` afterwards — which is the only thing that does. With two real jobs queued and
  one driven in-flight, the panel showed `pending 1 / processing 1`, the `cpu` pool breakdown, the
  in-flight job with `beam-cpu-7f2a` at 35%, and `undispatched_jobs: 1`. Python's payload for the
  same moment is byte-identical on the keys it owns. Test accounts, releases, jobs and the 2FA
  enrolment were all cleaned up afterwards.

  **Next:** desktop-authorize, billing in shadow mode, and then the decommission — plus the
  Playwright parity suite, which now has six screens to compare.

- **Phase 4 — desktop pairing, the crypto half; plus the documentation and a CI hole.**

  **The gate that was not one.** `go/Dockerfile` ran `go test ./... 2>&1 | tail -20`. A pipeline
  exits with its *last* command's status, so `tail` returning 0 masked a failing test and the
  build produced an image anyway — the README's "a failing commit cannot produce a deployable
  artifact" had been inoperative since it was written. Proved by adding a deliberately failing
  test and watching the build now stop. That was also the *only* Go gate: CI ran pytest,
  pip-audit and the Python container build and nothing else, so neither the Go suite nor
  `npm run verify` — which carries the bundle secret-string scan, a security control — had ever
  run in CI. Both are jobs now.

  **Desktop pairing is the one surface with software in the field that cannot be upgraded
  first**, so the port started from the crypto rather than the routes. An installed client holds
  an Ed25519 key and a refresh token Python issued and will present them to whichever stack
  answers; every value it signs over is now pinned against golden vectors emitted from the real
  Python implementation (`testdata/generate_desktop.py`, committed and deterministic, so a diff
  means Python changed).

  Three of those would have been plausibly wrong. The nonce is an HMAC over the authorization id
  *rendered as Python renders it* — any other UUID spelling silently changes every signature
  taken over it. The PKCE challenge hashes the verifier **string**, not the 32 bytes it decodes
  to, which produces a believable value that never matches. And `Hash` deliberately does not
  reuse `RevocationKey`, whose `""` guard would make a state comparison disagree with Python's
  `_hash("")`; a test asserts the two disagree. The base64url decoder is strict where the JWT one
  is tolerant, because two accepted spellings of a key mean a comparison against a stored
  spelling can be sidestepped.

  The loopback guard is what keeps the flow from being an open redirect — the code travels in
  that URL's query string — and it refuses `localhost` even though it usually resolves to
  127.0.0.1, because it is a name and a name can be made to resolve elsewhere. Sixteen refused
  forms are pinned, including `http://127.0.0.1:1@evil.example/callback`.

  Refresh rotation revokes the whole family on replay. That logs the honest client out too, and
  is the right trade: a replayed token cannot be distinguished from a cloned client, and the
  alternative leaves an attacker with a working session.

  **Not done, and it is the larger half:** the Postgres repository, the eight HTTP routes, the
  SPA authorize screen, and live verification against a real client. The service is driven by an
  interface and covered against a fake, so the shape is settled.

  Two findings worth carrying into that work. **The authorize page can move to the SPA freely** —
  the installed client only ever observes the loopback `?code=&state=` GET and never inspects the
  page. But **the obvious port would break under our own CSP**: Python's page is a form POST whose
  response is a 303 to the loopback, and `form-action 'self'` applies to redirect targets in
  Chrome. It has to be a JSON API with the page navigating itself. Also flagged, in Python and
  not yet fixed: `refresh_history` is an unbounded unindexed JSONB array scanned on every refresh,
  and `revoke_refresh_family` guards only on `family_id`, so it can move an already-expired row to
  `revoked`.

  **The documentation was audited against the code and rewritten.** `README.md` never named `go/`,
  `webapp/`, `engine/` or Beam and taught a four-command flow that exercises none of them; it is
  now a map of the repository plus which stack answers which path, with the local stack in two
  labelled halves. `go/README.md` claimed "stdlib only" against three direct dependencies, called
  itself Phase 1, and described revision 0008 and a world with no `queued` state.
  `deploy/local-edge/README.md` was the most accurate document here and still could not be
  followed — it referenced a Go container on :8090 without ever giving the command, though its
  nginx `upstream` requires the name `hv-go-api` exactly. `runtime-compatibility.md` gated on a
  self-managed NVIDIA host that Phase 0 retired. The v1.0 architecture and the hybrid-phase
  validation record are marked as history rather than rewritten — they are accurate records of a
  system that existed, and the only problem was that nothing said so.

  An adversarial pass over what was written caught five false claims and **one real defect**.
  The claims: that the cpu pool's modules "do not run a model" (two of the four are
  model-backed — it is the *image* that carries no Torch); a list crediting Go with the rescaled
  export, which the edge still routes to Python; "the only process that writes to Postgres",
  which is the target rather than today; an image tag (`hidevideo-go-api:runtime`) the
  repository's own build command does not produce; and ":8081 proxies /api to Go", which omits
  the three upload/compress prefixes still on Python.

  **The defect is worth recording in full, because of what it says about how this has been
  verified.** `deploy/local-edge/nginx.conf` replaces the image's entire `nginx.conf` and never
  included `mime.types`, so every static asset was served as `text/plain` — and the SPA is served
  with `X-Content-Type-Options: nosniff`, which means a browser refuses to execute `text/plain`
  JavaScript or apply `text/plain` CSS. **The SPA has never actually booted in a browser.** Every
  page returned 200 and every API call worked, because all of this session's verification was
  curl status codes and node driving the API modules directly — none of it was a browser, and
  nothing that checks a status code can see this. Fixed and confirmed: `application/javascript`
  and `text/css` now, `text/html` for the shell.

  Also corrected: the long-standing claim in this log that no in-repo script fetches the model
  release. `packaging/stage_offline_resources.py --download-missing` does exactly that — all 14
  manifest entries carry a `url`, it verifies the SHA-256, and it stages the layout
  `seed_local_models.py --source` expects. The gap was in `scripts/`, not in the repository.

- **Merged with `main`, and Phase 4's pairing flow is on Go.**

  `main` had moved 25 commits: a seventh module (HV5, a defensive streaming pipeline with
  content screening) and a second Next.js app. Both sides had also added a migration numbered
  **0009**, which would have left Alembic with two heads and `upgrade head` failing outright.
  main's landed first, so this branch's dispatch migration is renumbered **0010** with
  `down_revision 0009`; its check constraint is rewritten wholesale, so it now carries both
  `queued` and `blocked` — listing only its own state would have silently dropped the other and
  failed the first blocked job written afterwards.

  **The Go stack would have rejected HV5 outright.** The request pattern admitted only
  `hide_video_[1-4]`, so `/api/process` would have answered 422, and `execpolicy` had no profile
  for it, which is a 500. Both fixed, along with the twelve `hv5_*` parameters, the cuda pool
  assignment, the grant list, the config schema and the SPA. Verified differentially: 363 tests,
  and the failures are the same eight that already fail on `origin/main` in the same container.

  Where the two sides disagreed on masking, main's is stricter and won. `error_for_user` gives a
  non-admin a whitelisted sentence rather than raw text with the model names masked out, because
  the shape of `model_artifact_missing:` is informative on its own. Go mirrored the weaker rule
  after the merge, so the same failed job told a user more when the edge routed to Go than to
  Python; that is closed, and the public message table is now pinned across the two languages by
  a test that reads the keys out of `labels.py` rather than copying them.

  **Desktop pairing now serves from Go** — the repository and the seven routes, on the crypto
  pinned to Python's golden vectors two slices ago. Two deliberate departures. Authorize answers
  JSON rather than a 303 to the loopback, because the SPA is served under `form-action 'self'`
  and browsers apply that to redirect targets; the client cannot tell, since it is blocked on its
  listener and only ever sees the eventual `?code=&state=` GET. And `RevokeRefreshFamily` is
  scoped to `state='active'`, where Python's is not — theirs can move an already-expired row to
  `revoked` and lose the record that it simply ran out.

  **Verified against the live database using the desktop client's own crypto**, so a mismatch
  would surface here rather than in the field: the handshake completes, each of the four proofs
  fails on its own *without consuming the code*, a replayed code is refused, the issued token
  authenticates on `/api/auth/me`, refresh rotates, and a replayed refresh token revokes the
  family with reason `refresh_reuse`. Each distinct reason is logged while the client sees one
  message.

  Two defects found on the way. Two context keys declared as vars of one empty-struct type
  compare equal, so adding the claims key silently shadowed the user key and every authenticated
  handler panicked — caught by the suite, invisible to a build. And `/health/ready` had been
  reporting `desktop_pairing: false` as a hardcoded literal.

  **The authorize screen and the edge routing are done too.** The screen is the one a native
  client depends on: the installed app opens it in the system browser and blocks on its loopback
  listener. Confirming is a button rather than an effect, because this is the moment a person
  grants a program access to their account and a page that acted on load would grant it to
  whatever opened the page. The callback address is shown, since it is the one piece a person can
  check — the API refuses anything that is not `http://127.0.0.1:<port>/callback`, and showing it
  makes that refusal legible. Handing the code over is a navigation, not a fetch: a fetch would
  deliver it to the page rather than to the process waiting on that port.

  The login screen gained a `next` parameter, because sending someone to a bare login loses the
  request a still-blocked client was making. Validated to a path on this site and never one
  beginning `//` — a protocol-relative URL is an origin wearing a path's clothes, and getting it
  wrong turns the login page into an open redirect.

  **Two edge corrections.** `/api/desktop/` was unlisted on the SPA origin, so it fell into the
  catch-all and reached a Go instance with pairing switched off: a 404 where the installed client
  expects an answer. It routes to Python until the flag flips. And on the legacy origin the whole
  surface stays Python's, because its `/desktop/authorize` is a server-rendered form that posts
  back to itself — splitting it would leave a half-rendered page nothing could submit.

  Verified against a real loopback listener: the page's confirm reaches the API and the navigation
  delivers a 43-character code and a 64-character state, both passing the checks
  `desktop/loopback_callback.py` actually performs.

  **What pairing still needs before it carries traffic:** `HIDEVIDEO_DESKTOP_PAIRING=1` in a
  deployed environment and the two edge lines flipped to Go. It cannot be exercised on the local
  stack at all, because the isolation policy requires that flag off — the same shape as direct
  upload, and verified the same way, against a second non-local control plane.

  One operational note worth recording: renumbering the migration left the *local* database
  holding dispatch columns under what is now HV5's revision number, so it needed a one-off repair
  (add `blocked`, stamp 0010) rather than a schema change. A fresh database walks
  0008 → 0009 → 0010 and needs none of it. Both running containers also had to be recreated, since
  each fails closed on a revision it does not agree with — which is the gate working.

- **Phase 2 is closed: the three synchronous surfaces are media tasks.**

  Compress, the export rescale and the reference-face embedding were the last
  things doing compute inside the request that asked for them, which is why
  they were the last things on FastAPI. A control plane that dispatches rather
  than processes cannot answer any of them synchronously.

  They are a new kind of row — `media_tasks`, migration **0011** — dispatched
  to the same Beam queues the pipeline uses and polled by the client.
  Deliberately not `jobs`: a job has progress, a module, a config carrying a
  schema version and a result artifact the export routes serve, and widening
  it to fit a rescale would mean loosening every constraint that makes a job a
  job, starting with `config ? 'schema_version'` and the not-null `upload_id` a
  rescale does not have. Two invariants sit in the database rather than in Go:
  exactly one subject, and one open task per request. The dedupe index is
  partial on `state <> 'failed'`, which is what makes asking twice cheap,
  asking after it finished free, and a failure not permanent.

  **Compress writes to a new key and never touches the original.** The control
  plane repoints the upload — guarded on the key it was asked to replace, so a
  stale or re-dispatched task cannot move the row onto bytes that are no longer
  the upload's — and only then deletes what the row has stopped referencing. A
  worker deleting first would lose the media whenever the callback did not
  land. A re-encode that came out no smaller is not a failure and touches
  nothing, which is what the Python route did too.

  **The rescale stays off the GET.** `?resolution=` serves a rescale that
  already exists and never starts one; `POST /api/export/{id}/rescale` is what
  asks. A GET that starts a container is one a prefetch, a link preview or a
  browser retry can bill the account for — and all three happen to a download
  URL.

  **Two Beam deployments, not one:** the same handler code in two images,
  because the ffmpeg kinds must not pay for torch and the face embedding cannot
  run without it. Both images also gained `imageio-ffmpeg`. Neither had a
  system ffmpeg nor the fallback `engine/core/ffmpeg_path.py` looks for, so
  every re-encode — the *pipeline's* included, on the cpu pool — would have
  found nothing to run. That was a pre-existing hole, found by needing it.

  The reconciler gets a third sweep. Unlike validation it counts attempts:
  validation is a probe, a media task can be a ten-minute re-encode, and an
  unbounded retry on a file ffmpeg cannot read would bill for it forever.

  **And the reference-face embedding is now read by something.** The attacks
  resolved a reference by importing `backend.storage.file_store` — the known
  boundary violation carried in this log for four slices. On a Beam worker that
  lookup could only ever return nothing: no database credentials, no local
  upload directory. The job did not fail; it quietly ran *untargeted*, which is
  the worst of the three available answers. The reference now travels as object
  keys, `/api/process` resolves both (the photo from the upload row, the
  embedding from its completed task), the worker stages them next to the video,
  and `engine/attacks/face_reference.py` is the only place that still knows
  `file_store` exists — for the desktop build, which has a local store and no
  control plane. A reference with no embedding is refused rather than silently
  downgraded, which is the first time that difference has been visible to
  whoever asked.

  **On the SPA**, `waitForMediaTask` is the client that can wait — polling, not
  a stream, because a media task reports once and there is nothing for a stream
  to carry in between. Three screens use it: a compress panel on the upload
  screen, a resolution picker on the job screen, and a real reference-face
  control in the config form, which had been a text box for an id an admin had
  to obtain some other way.

  **Verified:** the Go suite (including new handler, callback and reconciler
  tests), the Python contract tests for 0011 and for the worker handlers, and
  `npm run verify` — typecheck, build and the bundle secret gate. Not verified
  against a live stack: Docker was not running in this session, so nothing here
  has met a real ffmpeg, a real bucket or a real Beam container. The end-to-end
  exercise belongs with the first deployment, along with everything else in the
  "nothing is deployed" gap below.

  One edge change, on the SPA origin only: `/api/compress/` now falls through
  to Go. Port 8080 keeps the synchronous Python route, because the legacy page
  reads the sizes out of the response body and would have nothing to read.

  Two documentation corrections while in there: `go/README.md` still listed
  desktop pairing as FastAPI's and still said `desktop_pairing` in
  `/health/ready` was a hardcoded false. Both had been fixed in code a slice
  earlier.

- **`a4021a4` — five stopped workflows, landed as one commit.** Five agent groups ran in parallel
  and were stopped mid-review; what they had written was re-checked against the tree and committed
  together rather than left in a working directory. It closes almost everything this log listed as
  a Phase 3 leftover, opens Phase 4's billing half, and brings the first deployment configuration
  the repository has ever had.

  **Phase 3's leftovers are built.** Batch upload (`webapp/src/hooks/useBatchUpload.ts`, ≤20
  files) and the estimate/routing screen (`useRouteRecommendation.ts`,
  `components/ExecutionRoute.tsx`) — the SPA finally calls `/api/runtime/recommend`, which had
  sat unused since Phase 2. The service-worker cutover is a **tombstone rather than a flag**:
  `webapp/public/service-worker.js` unregisters itself and deletes the `hidevideo-shell-v6`
  caches, and `emit-headers.mjs` serves it with the no-store headers the legacy origin already
  sent for that URL — a client holding the old shell will fetch exactly one file from the
  network, so that file has to be the one that dismantles it.
  `tests/test_service_worker_tombstone.js` is what holds it.

  **And there is a Playwright suite** — seven specs over the six screens, served by
  `webapp/e2e/serve.mjs`, which parses `out/_headers` and replays it so the browser meets the
  deployed CSP rather than a permissive test server's. `webapp/e2e/support/api.ts` answers every
  request in-process, so it needs no database, bucket or worker platform. It exists because the
  `mime.types` incident passed every status-code check ever written here. It passed when it was
  written. It is **not in CI**, and there is no `test:e2e` script.

  **Phase 4's billing half is in Go, in shadow mode** — `go/internal/billing/` and
  `httpapi/billing.go`, with `tests/test_hubla_webhook_go_contract.py` as the cross-language
  contract. Nothing has flipped: `HIDEVIDEO_BILLING_SHADOW=1`, so Go records what it would have
  done and Python still owns the URL Hubla posts to.

  **The worker-readiness placeholder is gone.** `_StaticModelRepository`, which this log carried
  as a known gap, is replaced by `engine/models/readiness_reporter.py` reporting to the new
  `/internal/workers/*` callbacks (`go/internal/httpapi/internal_workers.go`), so the operator
  panel's worker view reads readiness a worker actually claimed instead of a constant.

  **`clientIP` reads a forwarded header now, and only from a proxy it was told to trust.**
  `HIDEVIDEO_TRUSTED_PROXIES` names the ranges and `go/internal/httpapi/session.go` takes the
  entry that range appended, not the leftmost one a client can invent. A malformed entry is fatal
  at startup rather than skipped, because the failure it prevents is the silent kind: the app
  keeps serving, every request keys on the proxy's own address, and the per-IP half of the login
  lockout collapses onto one bucket shared by the whole internet. That closes the last item on
  the "known gaps" list below — in code. Setting it is a different matter; see what is left.

  **The local stack is one command** — `Makefile`, `compose.dev.yml`, `compose.local-worker.yml`,
  `scripts/dev.py`, `scripts/local_worker.py`, `docs/local-development.md`: Postgres, MinIO, the
  Go API and a worker that runs `run_pipeline` in a loop, which is what this file's "Local
  development" section describes.

  **And the deployment configuration for two of the three tiers**: `fly.toml` with the `[env]`
  block, the pinned deploy invocation and the `[[files]]` stanza that installs the Supabase root
  CA, `deploy/fly/README.md` as the runbook, and `.github/workflows/deploy.yml` running Alembic
  to head before the rollout. Plus **`docs/architecture/queue-contract.md`, frozen** — the
  document this file asks for under Verification and did not have.

  It also carries `docs/handoff/` (`BLOCKERS.md`, `STATE.md`, and the five groups' task files,
  which are the record of what the stopped agents had and had not finished) and a model-tier
  review pipeline under `scripts/ci/` and `.claude/`, which is tooling rather than product.

- **`2c0da52` — the worker fleet could not start, in seven ways.** The deployment research pass
  produced a critic, and the critic produced thirteen code-level blockers; nine were repairs and
  they are all here. Every Beam pool was unstartable and none of it was visible from a test,
  because the decorators only run at import and `tests/test_beam_app.py` skips whenever
  `beam-client` is absent — which is always, in CI.

  `on_start=_on_start("cpu")` passed a closure, and Beam serialises the hook as
  `<module>:<func.__name__>`, so the container looked up `engine.beam_app:_start` and found
  nothing. `HIDEVIDEO_MODEL_RELEASE` was read with an empty default and set nowhere, so the
  readiness gate that closure would have run blocked on `active_release_mismatch` regardless —
  and it must *not* default to the manifest's release, because the comparison exists precisely
  because image and release are set independently. No decorator declared `secrets=` or `env=`, so
  no worker received the bucket credentials, the API base URL or the internal token. Three
  deployments shared `app="hidevideo-cpu"` and two shared `app="hidevideo-cuda"` with no `name=`,
  and `app` groups while `name` is the deployment. boto3 was in `requirements.txt` and in none of
  the three images. Importing the module reaches `torch` through the orchestrator and `PIL`
  through `media_inspection`, and the cpu image had no torch and the whisper image no pillow, so
  containers of both died before claiming anything. The model volumes were mounted at
  `/data/model_weights` with nothing pointing at them, so weights were re-downloaded on every
  cold start into a directory the pipeline does not read. And the GPU pools could ask for eight
  containers against a plan that allows five.

  `tests/test_beam_deployment.py` is the part that keeps them fixed. It reads `engine/beam_app.py`
  with `ast` instead of importing it — the only way any of this is checkable in CI — and it also
  checks the general form of the last two: every third-party package reached during import,
  computed from the source, must be installed by every image. Each check was verified by
  reintroducing the blocker it covers.

- **`0e473c7` — the readiness gate stops being an outage, and the two Origin checks learn where
  they are.** The remaining blockers were decisions rather than repairs, and these two were taken.

  **The revision gate now asks for "at least", not equality.** Exact equality made every schema
  move an outage in both directions — migrating to 0012 took every running 0011 binary out of
  service, and deploying an 0012 binary before its migration did the same in reverse — so there
  was no ordering without a window and no rollback across a migration at all. That is the failure
  that reads as a working deploy: a running machine, a passing `/health/live`, and every API call
  a 503. What it gives up is the guarantee that a build never meets a schema it does not know, so
  it holds only while migrations are additive; that condition is now a section in
  `deploy/fly/README.md` rather than a commit message. Both stacks changed together —
  `go/internal/db`'s `revisionAtLeast` and `backend/persistence/database.py`'s
  `_revision_at_least` — and a pair of revisions that cannot be ordered numerically falls back to
  exact equality, which also keeps a missing `alembic_version` row out of service rather than
  reading it as revision zero.

  **The Origin checks compare against a configured origin.** `progress_stream.go` kept gorilla's
  default `CheckOrigin` and `admin.go` compared `parsed.Host == r.Host`; both are correct only
  behind an edge that preserves Host, and the edge this stack is getting does not — a Worker
  reaching the app with `fetch()` sends the Fly hostname, while Origin stays the public one, so
  every admin mutation and every socket upgrade would have been refused.
  `ADVERSARIAL_VIDEO_ALLOWED_ORIGINS` is now read for it — the variable the Python stack already
  uses for the same question, rather than a second name for it, which would be one more way for
  the two stacks to disagree about which origins are ours. Entries are normalised at load to the
  `scheme://host` form a browser sends, and `httpapi.originAllowed` is the one comparison both
  call sites make.

- **`1cc9eae` — the public edge, with the worker callbacks left off it.** `deploy/cloudflare/` was
  the last thing genuinely missing from the configuration, and the decision it waited on was
  whether the eight `/internal/*` callbacks belong on the public hostname. They do not.

  One Worker serves the Next export at `/` and proxies `/api/*` and `/ws/*` to Fly. Workers rather
  than Pages because Cloudflare now points new projects there, and rather than pure configuration
  because that path does not exist below Enterprise — Origin Rules' DNS-record override is
  Enterprise-only and Snippets start at Pro with a 5 ms budget, which is not a WebSocket proxy.

  `run_worker_first` is the security boundary and not a tuning knob: what it does not name is
  served from the asset layer and never reaches an origin. It names `/api/*` and `/ws/*` and
  nothing else, so through this hostname the callbacks are answered by the 404 page, and the
  workers reach them at the Fly hostname — which is what `engine/beam_app.py`'s `_WORKER_SECRETS`
  comment already required of `HIDEVIDEO_API_BASE_URL`, for this reason.

  The route list is written twice, in `wrangler.toml` and again in `worker.js`, which refuses
  anything outside its own allowlist — deliberate duplication, because a mistake in one of them
  should not be enough to publish a route that moves job state.
  `tests/test_cloudflare_edge.py` checks that the two agree, that neither grew an `/internal`
  entry, and — the comparison nobody makes by hand — that every route registered in
  `go/internal/httpapi` outside `/internal/` and `/health/` is one the edge admits, read out of
  the Go source. Nine mutations, nine caught. The deploy workflow's new `edge` job asserts the
  same pair against the live hostname after Fly: `/api/config-schema` answers 401 (Go answered)
  and `/internal/workers/...` answers 404 (the asset layer did).

- **`1950a80` and the CI step after it — the browser suite is green, and something runs it.**
  Two of the fifty specs failed, for two unrelated reasons, and neither was the app.

  **The fixture contradicted the client.** `/api/auth/users` answered a constant list, and the
  operator panel re-reads that list after every write — `act()` awaits the request and then calls
  `load()`, and every control in the table renders from the answer. So a grant handed out was
  un-handed the moment the reload landed, and `check()`, which verifies the new state the instant
  it has clicked, reported that clicking changed nothing. A fixture that answers nothing is a named
  failure; a fixture that answers the state *before* the write is a passing test asserting on
  something the screen is about to discard, which is worse. The four account routes now share a
  mutable list, reproducing what the screen can observe of the Go handlers: the effective grant an
  admin reports whatever is stored, the username order `List` returns rows in, the 201 a create
  answers with, and a delete that removes the row rather than returning it inactive. Refusals are
  deliberately not reproduced — those are the API's to enforce, Go tests them, and a spec that
  wants one asks with `api.refuse`.

  **And one spec was wrong about the DOM**, waiting on a second `Usuário` field that has never
  existed on that screen, so it could not have passed as written — which is also what the committed
  `.last-run.json` was: a partial run, not a green one.

  The grant spec now clicks and then asserts rather than calling `check()`. The checkbox is
  controlled by the fetched list, so the click never sets it; the round trip does, and
  `toBeChecked()` is the same assertion with the retry that wait needs — a real one now, because
  the fixture remembers the write.

  **It runs in CI**, as two steps in `webapp-verify` rather than a job of its own: a separate job
  would build the export a second time, and it would be a *different* export. There the browser
  opens the exact bytes the bundle scan just cleared, behind the exact `out/_headers` they deploy
  with, which is the whole point of the suite. The job keeps its name, because renaming a required
  check is how a gate silently stops gating.

- **`deploy/beam/` — the worker tier gets a deploy path.** It was the one tier with none: the
  `beam secret create` invocations lived in a comment, the six deployments were named only on
  their decorators, and the mapping from a deployment to the `HIDEVIDEO_BEAM_URL_*` the Go
  dispatcher reads it from existed nowhere at all. That last one is the reason this is a directory
  rather than a page of instructions. Getting it wrong does not fail loudly: the dispatcher has no
  URL for that target, jobs of one module sit in `pending`, every other module works, and the only
  sign is a log line nobody is reading.

  **`deployments.py` is that join**, and it holds only the join — handler, deployment name, app,
  the dispatcher's target key, and the variable its URL goes into. GPU type, memory, ceilings and
  timeouts stay on the decorators, where Beam reads them; a second copy would be a second thing to
  drift. `tests/test_beam_deploy_config.py` holds it against both sides: every queue in
  `engine/beam_app.py` has exactly one entry with the same name and app, every
  `HIDEVIDEO_BEAM_URL_*` in `go/internal/config/config.go` has exactly one entry, and the secrets
  and volumes the runbook tells an operator to create are the ones the worker declares. Fifteen
  checks, each verified by making the mutation it exists to catch.

  **`deploy.sh` changes to the repository root before it does anything**, and that is the one
  correctness check in the directory rather than a convenience. Beam serialises an `on_start` hook
  as a module path relative to the deploy-time working directory, so a deploy run from
  `deploy/beam/` produces containers that cannot resolve their own readiness gate — and it fails
  at the first cold start, not at deploy time. It also checks the seven secrets exist *before* the
  first image is built, because a queue with none deploys perfectly and then fails every task on
  its first line, and finding that out at the end costs six image builds.

  It strips the `-vN` label off the invoke URL it prints. A deployment answers at both the
  versioned URL and a versionless one that always resolves to the latest; pinning the first means
  the next deploy lands, reports success, and changes nothing about what is actually invoked.

  **The runbook is written from the research pass rather than from a terminal** — nothing here has
  been run, and it says so. What it adds beyond the commands is the part that will not be obvious
  at 2am: that `HIDEVIDEO_INTERNAL_API_TOKEN` failing to match is invisible from the worker side,
  that promoting a model release is two steps in one order, that there is no health field for
  "which pools can I reach" because an unreachable pool is a pending job rather than an unready
  app, and that `retries=3` did not mean what it looked like. That last one turned out to be
  worth fixing rather than documenting — see the entry below.

  One thing the runbook first recorded as unknown is now settled, against the `beam-client`
  package installed on this machine rather than against prose: `beam deploy` does import the
  module it is pointed at — `load_module_spec` puts the working directory on `sys.path` and calls
  `importlib.import_module` — so the host that publishes a worker needs everything
  `engine/beam_app.py` reaches at import time. It is also the second reason the working directory
  matters, since the module *name* is derived from the path typed on the command line.

  **The CI job is `workers`, and it is skipped by default.** It runs after the migration and
  before the Fly rollout — the control plane is the thing that dispatches, so it should not be
  newer than what it dispatches to — and `deploy` guards on `needs.workers.result != 'failure'`
  rather than on success, because a skipped dependency would otherwise skip the rollout too.

- **What `retries=3` actually retried, which was nothing.** Three docstrings in this repository
  said that a failed callback raises "which makes Beam retry the whole task". None of it was
  true. Beam's runner asks for a retry only when the raised exception's *type* appears in
  `retry_for`, matched with `type(error) is listed` rather than `isinstance`, and no queue set
  `retry_for` at all — so `retries=3` covered container-level death and nothing else, and an
  undeliverable verdict marked the task failed and left the job, upload or media task waiting for
  the reconciler. The deploy research found this and nobody had actioned it.

  **`engine/callbacks.py` is the fix, and most of it is not about Beam.** The retries that matter
  are the cheap ones: five attempts over about fifteen seconds, which is enough to cross a Fly
  rollout, and each one costs a single HTTP request rather than the minutes of GPU a task retry
  costs. Only when those are exhausted does it raise `CallbackDeliveryError` — and that type, and
  only that type, is what the six queues now name in `retry_for`. It is the one failure where
  running the whole task again is the only way to find out whether the work landed.

  **A refusal is not a failure to deliver.** A 401 from a wrong token or a 404 for a job that does
  not exist raises `CallbackRefused` and stops immediately, at both levels: retrying turns a clear
  misconfiguration into a slow one. Transient is a refused connection, a timeout, a 429, or any
  5xx — the control plane being restarted, which ends.

  Progress stays best-effort and explicitly so. A dropped frame is a bar that moves late; a raise
  there would end a job that was about to succeed, and by the time a retry landed its percentage
  would be stale.

  What this does not change is the outer backstop. The reconciler still sweeps `pending` at two
  minutes, `queued` at five, `processing` at thirty and media tasks at five — a container that
  dies without reporting anything comes back through that sweep, and always did.

  `tests/test_callbacks.py` drives the ladder against a real loopback server that answers a
  programmed sequence of statuses, so the backoff and the transient/permanent split are checked
  against what the control plane would actually send. `tests/test_beam_deployment.py` gained three
  checks that keep `retry_for` present, pointed at that one type, and un-widened: `Exception` in
  that list would match nothing at all while reading like a catch-all, which is the shape of the
  bug this entry is about.

- **`docs/deployment.md` — the seam between the three runbooks.** Each runbook is complete about
  its own tier and silent about the others, which leaves the most expensive class of mistake
  undocumented: a value that lives in two tiers and has to be the same in both. Nothing owned
  that, so this file does.

  **The table is the point.** Thirteen rows, each a value in two places and what breaks when they
  disagree — and what they mostly have in common is that nothing raises. A mismatched
  `HIDEVIDEO_INTERNAL_API_TOKEN` means every job runs to completion, bills for its GPU, and
  reports nothing, while the worker sees an HTTP error with no reason in it. A fresh
  `AUTH_SECRET_KEY` logs out every user of both stacks. A `HIDEVIDEO_API_BASE_URL` pointing at the
  public hostname instead of the Fly one gets Cloudflare's 404 page for every callback, because
  `/internal/*` is deliberately unrouted there.

  **The order has a dependency that looks circular and is not.** The workers need the Fly
  hostname; the control plane needs the six invoke URLs. `fly apps create` decides the hostname
  long before anything is deployed to it, so the loop opens there — which is why the first step of
  a first deploy is to create an app and *not* deploy it.

  **One defect found while writing the table.** The edge job built the SPA without
  `HIDEVIDEO_BUCKET_ORIGIN`, so `emit-headers.mjs` emitted a Content-Security-Policy naming no
  bucket — correct for a local build whose uploads go through the API, and wrong for production,
  where `HIDEVIDEO_DIRECT_R2_UPLOAD=1` means the browser PUTs parts straight to R2 and reads
  previews from it. The published app would have failed to upload anything while every
  status-code check in the workflow passed. It is derived from `CLOUDFLARE_ACCOUNT_ID` rather than
  added as a seventh secret, since R2's S3 endpoint is built from that same id, and guarded
  because an empty one produces `https://.r2.cloudflarestorage.com`, which parses as a URL and is
  not an origin anything serves.

  Two smaller corrections in passing: the Fly runbook's example invoke URLs named four
  deployments that do not exist (`hidevideo-cpu`, `hidevideo-validate`, …) rather than the ones
  `deploy/beam/deployments.py` deploys — and the name is what the URL is built from.

  `tests/test_deployment_docs.py` holds the seam: every repository secret the deploy workflow
  reads is named in the document, every cross-tier value has a row, all three runbooks are still
  linked, the Fly runbook still uses the manifest's names, and the edge job still builds with a
  bucket origin — that last one read out of the step rather than the file, because a mention in a
  comment would otherwise satisfy it. Five checks, each verified against the drift it exists to
  catch.

- **The local stack, actually run — and the two things that were broken in it.** Docker was up
  for this session, which it had not been for the four before it, so `make dev` was run rather
  than read. It failed on its first step, on every machine: `run` in `scripts/dev.py` passed
  `cwd=PROJECT_ROOT` as a hard-coded keyword and then spread `**kwargs` after it, so `npm ci`
  and `npm run build` — the two steps that legitimately run in `webapp/` — raised TypeError for
  a duplicate keyword before npm was reached. `setdefault` instead. Nothing static catches it:
  it is a valid call to a function taking `**kwargs`, and it fires only on the path `--skip-spa`
  avoids, which is the first run on a machine.

  With that fixed the entry point does what it claims. It builds the export, builds both images,
  starts nine containers and reports every tier ready on revision 0011 — the FastAPI monolith,
  the Go control plane, both edge origins, the object store and the worker — which is the
  `local-dev` group's first-run verification, cut short when it was written and never run since.

  **The whole user loop was then exercised end to end against it**, which nothing in this plan
  had been. Sign-in through the edge to Go; a chunked upload through the edge to Python,
  published to the local bucket; `POST /api/process` admitting a `hide_video_2` job as `pending`;
  `scripts/local_worker.py` claiming it, loading YOLO and CLIP on CPU from the seeded weights and
  running the pipeline; twelve frames of live progress arriving over `/internal/jobs/{id}/progress`
  → the broker → SSE, in order and terminating on `completed`; and `GET /api/export/{job}` handing
  back a 302 to a presigned URL on the browser-facing bucket origin that downloads 38 KB of real
  MP4. The signature verifies because Go signs against `127.0.0.1:9000` and `hv-bucket` passes the
  Host header through — the reasoning in `compose.dev.yml` holds in practice, not only on paper.

  **`POST /api/compress` answered 404 on the SPA origin, and had since Phase 2.**
  `registerMediaTaskRoutes` returned early when `s.mediaDispatch` was nil, and `main.go` built the
  media-task store only for a `*dispatch.Beam`. No local machine has Beam credentials, so on every
  local stack those routes did not exist, the edge's `/api/` catch-all reached the Go mux, found
  nothing, and the compress button answered 404 with nothing in any log to say why. Two comments
  in the tree said this was fine — `main.go`'s "the edge keeps sending compress, rescale and
  reference-face to Python" and `nginx.conf`'s "/api/compress/ is Go's on this origin now" — and
  both are true of port 8080, where the legacy page reads a synchronous body Python still answers,
  and neither is true of 8081, where the SPA reads a task id and polls. There was no fallback
  there to keep.

  A task is a row before it is a dispatch. The job path has always worked that way — admit, then
  dispatch only `if s.dispatcher != nil` — so media tasks now match it: the store is built wherever
  there is a database, the routes wherever there is a store, and a task with nowhere to be pushed
  is admitted `pending` and answered 202. `registerInternalMediaTaskRoutes` is gated on the same
  store, so `/internal/media-tasks/{id}/complete` had not been registered either — the verdict had
  nowhere to go even if a task had existed. Verified live: 202 with a pending task, claimed within
  two seconds, ffmpeg run, `completed` with the sizes on the next poll. Two Go tests cover
  registration with no dispatcher, both confirmed against the mutation.

  This was not a new discovery. `docs/local-development.md` had described the 404 as "a real gap"
  and named this exact fix as what would close it; it was the one item in that document's "what
  does not work locally" list that was not a deliberate refusal. That section now records it
  closed.

  **The third kind of work cannot be reached locally at all, and that is the policy working.**
  `scripts/local_worker.py` covers upload validation, and nothing on a local stack ever writes
  `uploaded_unverified`: that state comes from `POST /api/multipart/{id}/complete`, the multipart
  routes are served only when `HIDEVIDEO_DIRECT_R2_UPLOAD` is on, and
  `engine/environment_policy.py` refuses that flag locally — so the SPA reads
  `direct_r2_upload: false`, takes the chunked transport, and Python validates inside the request
  and publishes `available` in one step. Turning the flag on to exercise the branch would be
  turning off the thing the policy exists for. `claim_validation` and `run_validation` are
  therefore covered by `tests/test_local_worker.py` and by nothing else until there is a
  deployment; `docs/local-worker.md` now says so beside the table that implied otherwise.

  Green alongside all of it: the Go suite, the 50-case browser suite, and the 55 cases in
  `tests/test_local_worker.py` and `tests/test_dev_compose_contract.py`.

- **A job per module, over HTTP, and the validation record that came out of it.** The plan's
  end-to-end verification item asks for one video per module — login, upload, process, live
  progress, download — and the only thing resembling it was `scripts/real_media_acceptance.py`,
  which calls `run_pipeline` in-process. That is a test of the pipeline and no test of the
  system: it opens no socket, so it cannot see an unregistered route, a callback that 401s, a
  presigned URL signed for the wrong origin, or a progress frame that never leaves the broker.
  Every defect this stack has produced has been of that kind.

  **`scripts/local_acceptance.py` is that run**, and three of its choices are the substance. It
  drives the *edge* rather than the control plane, because the route split is where the mistakes
  are and a route can answer on `:8090` while 404ing on `:8081`. It reads the SSE stream rather
  than polling `/api/status`, because polling proves the row moved, which the database would show
  anyway, while the stream is what has separable parts. And it uses the chunked upload and says
  so: the multipart routes are served only under `HIDEVIDEO_DIRECT_R2_UPLOAD`, which the policy
  refuses locally, so the plan's "multipart + chunked" cannot both be covered here and half that
  item still waits on a second, non-local control plane.

  **Seven of seven modules pass**, each finishing and each handing back real bytes through its
  presigned URL — `hide_video_2`, `hide_image_1`, `hide_image_2`, `hide_video_5`, `hide_video_3`,
  `hide_video_1` and `hide_video_4`, on cpu, cuda and whisper pools alike, all on a CPU fallback.
  The compress media task runs the same way. `docs/validation-2026-08-29.md` is the record, with
  the timings, what was checked and — at the same length — what it does not establish, which is
  everything about Beam, Fly and Cloudflare.

  **Two more defects, both of the same shape as the first two: a claim nothing had submitted.**
  `hv4_target_text` is conditionally required, and both role wordings of its hint told the user to
  leave it empty for a "degrade instead of target" mode that exists in no validator and in no
  pipeline. The suite already knew the field was required — `baseRequest` in
  `configschema_test.go` works around it and calls it "the only conditionally-required parameter"
  — because nothing in that file looked at hint text. The new check is the general rule: a text
  field whose hint offers an empty value must have a route that accepts one, verified by building
  the config the way `POST /api/process` does. What it does *not* close is that the schema has no
  way to say "required", so the SPA cannot stop the submit; that is a `Field` addition and a
  client change, and it is not made here.

  And `hide_video_5` refused every job with `content_screening_unavailable`, which is the
  screening gate failing closed — correct for a module whose subject is content screening — for
  want of the two `open_nsfw` artifacts. The manifest declares them required for that module and
  carries their URLs and SHA-256; `packaging/stage_offline_resources.py --download-missing` is
  what fetches them, and no document said so at the point a reader needs it. Not a code defect: a
  step that existed and was not written down where the failure sends you.

  **What holds it from going stale.** `tests/test_local_acceptance.py` pins the script's tables
  against the sources they stand in for — every module the route can dispatch has an entry, the
  pool map matches `poolByModule` *and* `POOL_MODULES`, every parameter it sends is one
  `jobconfig` accepts, and every value is inside the bound that admits it. That last check exists
  because of a real one: `hv4_steps: 10` against a floor of 20 answered 422 after six modules had
  already run.

- **The architecture of record, and a timeout of zero found while writing it.**
  `docs/architecture/architecture-of-record.md` is the v2.0 document, and the last thing this
  file has asked for since it was written. The v1.0 record describes the pre-rebuild system and
  is marked as such, so until now the only current description of the architecture was this
  progress log, seven HTML figures and three runbooks — none of which is a map. Seventeen
  sections: the tiers, the repository shape, which stack answers which route, the data model and
  the revision gate, the pipeline from upload to download, the modules and pools, security, the
  deployment topology, CI, local development, failure behaviour, capacity, what is still Python,
  and the gaps.

  It defines nothing. `queue-contract.md` owns the payloads and the state machines,
  `deployment.md` owns the cross-tier seam, the two local documents own the laptop, and the
  validation record owns the measurements; a contract written down twice is one that will
  disagree with itself, so §0 is the table of what belongs where and the rest links to it. The
  first thing the document says is that nothing is deployed, because an architecture of record
  for a system that has only ever run on a compose stack has to lead with that or every
  present-tense sentence in it is a lie of tense.

  **Writing it turned up a live defect that three documents already described and nobody had
  fixed.** `reconcilerConfig` built its `seconds` map from five names and
  `HIDEVIDEO_RECONCILE_VALIDATION_SEC` was not one of them, so `ValidationTimeout` was the
  missing-key zero and `sweepValidations`' cutoff of `now.Add(-0)` matched every upload awaiting
  a verdict — including one whose worker was still probing it. Up to `Batch` of them were
  re-dispatched on every 60-second pass, forever, on a platform billed by the second, with
  nothing logged; and the variable could not work around it, because it was read from a map
  nothing ever wrote into. The deploy research found this and `deploy/fly/README.md` listed it
  under "changes needed outside this directory", where it stayed. 300 seconds now, the same
  grace the queued sweep gives, and that runbook entry records it closed.

  I could not write "the reconciler sweeps validations at five minutes" while the code said
  zero, which is the argument for writing a document of record at all: it forces every number
  in it to be looked up, and a number that is looked up is a number that gets checked.

  **`tests/test_architecture_record.py` is what keeps it true.** Twelve checks over the
  document's checkable half — the Alembic revision against `config.ExpectedRevision`, the six
  Beam deployments against the manifest, the module-to-pool table against `poolByModule`, the
  reconciler graces and the limits against the defaults in `config.go`, the counts against the
  tree, and every relative link against the filesystem. Six kinds of drift introduced
  deliberately, each caught by the check meant for it. One of them exists because of the defect
  above: every variable the limits table names must be read by the code, since a table naming a
  variable nothing reads is exactly how that one survived.

- **The SPA review pass, and the fixture that agreed with the bug.** The last of the three
  groups to be read rather than spot-checked. Five findings, four fixed and one raised.

  **The upload screen read a key no probe has ever emitted.** `media_info.duration`, where every
  probe writes `duration_sec` — `get_video_info` names the facts, `validate_video_facts` returns
  them untouched, and they travel unchanged through the worker callback and out of both upload
  endpoints. The "Duração" row therefore rendered for no file that has ever existed, and
  `looksLikeImage`, which decides `<img>` against `<video>`, asked for the same absent key and so
  called every video an image. Nothing calls that one yet, which is the only reason it was
  invisible rather than wrong on screen.

  **The browser suite could not have caught it, and that is the finding.**
  `webapp/e2e/support/api.ts` is a mock whose `media_info` fixtures were written from the
  client's expectations rather than from a response, so they carried `duration` too: the suite
  agreed with the defect and went green. `MediaInfo` is `Record<string, unknown>` deliberately,
  because the probe owns the shape — which makes it the one payload the compiler cannot check
  and the one place a shared guess survives. Every other endpoint the SPA consumes was then
  diffed field by field against a live response from the running stack; those all agree.
  `tests/test_media_fact_keys.py` holds the screen, the helper and the fixture against
  `get_video_info`, verified against all three reintroduced.

  **A cancelled upload could flip back to an error.** Both hooks decided "this was a cancel"
  from the error's shape alone, and the part pool does not oblige: it records the first failure
  it saw and rethrows that one after the rest unwind, so a part already refused — an expired
  signature, a 403 — is what comes out of a cancel that followed it. The screen went from idle
  back to a red error the person had just dismissed, at the moment they were most likely to be
  cancelling. Both check the signal first now.

  **The progress ladder dropped the transport it replaced**, and this one is written down at the
  size it actually is rather than the size it first looked. Every rung assigned `cleanup` over
  the previous rung's, and a failing WebSocket fires `onerror` and then `onclose` — the pair the
  specification requires — so the ladder demoted twice and the first poll loop's timer became
  unreachable. That reads like a runaway poll and is not one: `stopped` is shared by every loop,
  so the orphan ticks and returns without asking for anything. A wasted timer and one duplicate
  request. The first draft of the test asserted the runaway and passed against the bug, which is
  how the overstatement was caught.

  The suite gains its first test above the polling rung — a stubbed socket failing the way a real
  one does — and the test says plainly that it pins the hand-over rather than the timer, because
  the timer has nothing observable to pin.

  **`npm run lint` could not run.** `next lint` was removed in Next 16; the script parsed "lint"
  as a directory. Two agents diagnosed it while working on the SPA and each recorded it as
  pre-existing, which is how it survived. Removed, because there is nothing behind it — no
  eslint dependency, no config, nothing in CI. **The SPA has no linter**, and that is the one
  finding here left open rather than closed: adding one is a tool decision with a ruleset
  attached, and the class it would catch is exactly what this pass had to look for by hand.

  **Hardening in passing:** the bundle secret gate treated all-caps acronyms as ordinary words,
  so YOLO, CLIP, CRNN, PGD, FGSM and UAP were only caught as a bare literal — while the leak
  shape they have is a sentence. A hardcoded "Modelo YOLO" matched nothing. Matched anywhere
  now; nothing in the build matches them unquoted, which is what made it free. EAST keeps the
  exception it earns by being a word.

- **An outside review of this plan, and where its twelve findings landed.**
  `docs/project-plan-review-2026-08-29.html` — a documentation-and-structure review, written
  against the tree as it stood at 00:33 on 29 August. It is committed unedited, because a review
  is evidence of what a reader saw at a moment and rewriting it to agree with the tree would
  destroy the only thing it is good for. This entry is the disposition instead.

  **The three P0s all stand, and this file already named all three.** Nothing is deployed; the
  Fly hostname answers the internet with only a bearer token in front of `/internal/*`; and
  `PYTHON_ORIGIN` is empty. The two that are decisions are still the owner's to take. The review's
  contribution here is not the finding but the framing: it separates them into decisions to be
  taken *before* provisioning, rather than things to discover during it.

  **Three of the P1s are one gap wearing three hats** — billing and pairing have no cutover
  evidence, multipart upload and the validation worker are not exercised end to end, and
  capacity, retry and cost are unmeasured. Each is blocked on the same missing staging
  environment, and none of them can be closed by any amount of further local work.

  **One P2 was right, and it is fixed above.** The verification paragraph in this log said only
  `hide_video_2` and `compress` had been run for real. The seven-module acceptance run landed
  sixteen minutes after that paragraph was written, and nobody came back to it.

  **One P2 was right about a contradiction and wrong about where it was.** It read "six modules"
  in this file as a stale current claim. Those sit in dated Phase 3 entries and were true when
  written — the config form really did carry six modules on 24 August, and this log records HV5
  arriving as "a seventh module" when `main` moved under it. The real contradiction was in
  `phase0-queue-and-dispatch.html`, whose prose said "two of the six modules never touch a GPU"
  while its own diagram, in the same document, named all seven and put three of them on the CPU
  profile. Three of the seven, now, matching the picture beside it.

  **Two P2s were already closed when the review was written**, six minutes later in one case:
  the architecture of record it asks for is `408a9b1`, and the "What is left" bullet it calls
  stale had been rewritten on 24 August. Both are the cost of reviewing a tree that is moving.

  **The one recommendation not acted on** is to split this file into a short current plan and an
  archive. It is a fair reading — 2,100 lines of plan and journal is a poor place to look
  something up — and it is left open rather than done quietly, because the journal is currently
  the only record of *why* several decisions went the way they did, and splitting it is the kind
  of move that loses exactly that. `architecture-of-record.md` already exists to be the short
  document; if anything supersedes this file, that is the candidate.

  **The last P2 is the honest one:** validation is split across records taken in different
  environments, and the missing one is a staging record. That cannot be written until there is a
  staging environment, which is the same P0 as everything else here.

- **The two edge decisions, taken and built.** Both were the owner's to take and both had been
  sitting in `deploy/cloudflare/README.md` as a pair of options with no choice made.

  **`X-HideVideo-Edge-Auth`, and being honest about what it buys.** The Worker injects a secret
  header on every request it forwards; `go/internal/httpapi/edge_auth.go` refuses anything on
  `/api/` or `/ws/` that arrives without it. `hidevideo-api.fly.dev` answers the internet, so
  until now the login rate limit, the Managed Ruleset and the custom rules were all skippable by
  asking the origin by name. They are not any more.

  **It does not protect `/internal/*`, and the question it was chosen to answer was about
  `/internal/*`.** That is worth stating plainly rather than letting the commit imply otherwise.
  The eight callbacks never traverse Cloudflare — `engine/beam_app.py` points the workers at the
  Fly hostname, which is the whole reason those routes are withheld from the edge — so a header
  the Worker adds cannot be a control on them. Requiring it there would break every callback, and
  giving the workers the header would put the secret inside a Beam container and destroy the one
  claim it makes: that the request came through the edge. `edgeAuthExemptPrefixes` therefore names
  `/internal/` and `/health/` exactly, and a test holds that list against the prefixes the edge
  withholds. `HIDEVIDEO_INTERNAL_API_TOKEN` is still the only thing in front of the callbacks, and
  Fly private networking — the other option, a design change — is still what would close it.

  `/health/*` is exempt for a different reason worth keeping: a probe that started failing on a
  missing header would pull the app out of Fly's load balancer at the exact moment the Worker was
  misconfigured, turning a typo into an outage.

  **Both halves fail open when unset**, which is the deliberate asymmetry against
  `requireInternalToken`'s fail-closed. That one guards a write path into job state; this one
  restores a defence that is absent by default anyway, and a local stack has no Worker in front of
  it. The failure mode that *is* sharp is setting the Fly secret without the Worker's: everything
  403s. The runbook and `.env.example` both say to set the Worker's first.

  **`PYTHON_ORIGIN` stays empty, as a scope decision rather than a pending one.** Desktop pairing
  and Hubla billing are out of the first release. `fly.toml` already had
  `HIDEVIDEO_DESKTOP_PAIRING=0` and `HIDEVIDEO_BILLING_SHADOW=1`, the SPA links to neither
  surface, and the 503 is the right answer for a published path that is deliberately unserved.
  What it costs is now written where someone planning the launch will read it: no desktop pairing,
  and Hubla entitlement changes stay wherever they are handled today. This also removes the
  billing shadow comparison from the launch gates, which the outside review had listed as a P1.

  **Five tests, each verified against its own mutation.** Three in Go — the check off when no
  token is set, the 403 on a missing and on a wrong header across `/api/` and `/ws/`, and the two
  exemptions — caught by removing the middleware from the chain and by emptying the exempt list.
  Two in `tests/test_cloudflare_edge.py`, holding the header name in `worker.js` against the one
  in `edge_auth.go` and the unconditional delete of a client-supplied header before the set;
  caught by drifting the name, by moving the delete after the set, and by shortening the
  exemptions. The name check earns its place: a one-word drift between two files that never import
  each other 403s every request the Worker forwards.

  Those two went into a class of their own, because the existing `EdgeConfigTests` skips whole on
  an interpreter without `tomllib` and these need only the two source files. On the 3.9 available
  here the configuration tests skip and these three run, which is the arrangement that suits the
  failure they catch.

- **What is left.** Kept current deliberately: the bullet that used to sit here still said there
  was no `fly.toml` and no Cloudflare project, and still listed batch upload, the routing screen,
  the service-worker kill-switch, `_StaticModelRepository` and the `clientIP` gap as open. All of
  those had closed.

  **Nothing is deployed.** Still the largest gap, and now the narrowest description of it: the
  configuration now exists for all three tiers, and no Fly app has been created, no Worker
  published, no Beam app deployed, and no account set up for any of the three. Every "verified
  live" in this log means the local compose stack behind `deploy/local-edge`, which is a real
  exercise of the code and no evidence at all about Beam cold starts, GPU-seconds, Fly's
  networking or Cloudflare's routing.

  **The Beam deploy path is written and unproven.** `deploy/beam/` carries the runbook, the
  manifest and the script, and `.github/workflows/deploy.yml` has a `workers` job — see the entry
  above. Unproven means unrun: no workspace, no deployment, no container. Everything checkable
  without one has been checked, including two claims read out of the installed `beam-client`
  package rather than out of prose.

  **The three settings that were empty or absent are now two decisions taken and one thing
  left.** `HIDEVIDEO_TRUSTED_PROXIES` is set — see the review entry above.

  `PYTHON_ORIGIN` is still `""` and now stays that way: desktop pairing and Hubla billing are
  **out of scope for the first release**, so the 503 on `/api/desktop/` and the Hubla webhook is
  the intended answer rather than a gap. What it costs is written down in
  `deploy/cloudflare/README.md` rather than implied — no desktop pairing in the first release,
  and Hubla entitlement changes stay with whatever handles them today, since nothing here takes
  that traffic.

  The **Fly hostname still answers from the internet**, and the edge header that was the second
  of that file's two options is now built: `X-HideVideo-Edge-Auth`, injected by the Worker and
  required by Go on `/api/` and `/ws/`. **It does not close `/internal/*` and was never going
  to** — the workers reach the callbacks at the Fly hostname without passing through Cloudflare,
  so the eight routes are exempt by construction and `HIDEVIDEO_INTERNAL_API_TOKEN` remains their
  only control. Fly private networking is what closes that, it is a design change rather than a
  setting, and it is the one open item left at this boundary.

  **Phase 4 remains, and every piece of it now waits on a deployment rather than on code.**
  Billing is written and in shadow mode; the diff against Python has never been run, because
  nothing is running. Desktop pairing is written; `fly.toml` sets `HIDEVIDEO_DESKTOP_PAIRING=0`
  and the two edge lines still point at Python, and the flag cannot be exercised on the local
  stack at all — the isolation policy requires it off, so this needs a second, non-local control
  plane. The decommission has not started: the FastAPI web tier, the Cloudflare Tunnel and
  `deploy/systemd/*` are all still live, the legacy chunked upload (`/api/uploads/*`,
  `/api/upload`, `/api/upload-image`, `/api/upload-reference-face`) stays while the legacy pages
  do, and `frontend/` was never moved to `/legacy/` behind an admin flag — the Worker has no
  `legacy` route. The tombstone landing first is what makes leaving that one safe.

  **Verification, and what it has now met.** The local stack has been run: see the entry above
  for the loop that was exercised against it end to end, real ffmpeg and real bucket included,
  and `docs/validation-2026-08-29.md` for the per-module run that followed. **All seven modules
  passed**, each dispatched as a job through the edge and each producing real output bytes; the
  cuda and whisper ones ran on the CPU fallback, because this machine has no GPU.

  That is the correction this paragraph needed. It used to close by saying only `hide_video_2`
  and `compress` had been run for real, and it used to list the per-module acceptance run
  (HV1–HV4, HI1–HI2 — a list that omitted HV5) among the things still untouched. The run landed
  sixteen minutes after the paragraph was written and nothing came back to it, which is the same
  failure the entry above this one describes: a record that stops being re-read is a record that
  stops being true.

  What none of it touches is Beam, Fly or Cloudflare, so the rest of this file's Verification
  section is still untouched — the 30-user burst test, cold-start and GPU-seconds-per-module
  measurement, and confirming the reconciler re-dispatches a killed job. Nothing local can answer
  any of those: the reconciler is not even started without a dispatcher, and a module timed on a
  CPU fallback says nothing about the hardware the bill is computed on.
  All three groups have now had a review pass. Go's found one live defect, local-dev's found two
  — one of them the entry point's own first step — and the SPA's found five, of which the one
  worth remembering is not a line of code: the browser suite's fixtures were written from the
  client's expectations rather than from a response, so a wrong key was agreed on by both sides
  and the suite went green over it.

  **Documents.** Both of the ones this file asked for exist.
  `docs/validation-2026-08-29.md` is the first measurement of the rebuilt stack, taken from a
  running system rather than from a reading, and `docs/architecture/architecture-of-record.md`
  is the v2.0 architecture document. Each of the two it replaced now points forward to its
  successor. `queue-contract.md` stays frozen and stays the definition of the surface between
  the two languages; the record links to it rather than restating it.

  **Known gaps carried forward.** None. Issue "c" from the original risk list is closed: the
  in-process/desktop save path stamped `worker_id = "gpu-primary"`, which named a worker that was
  not running the job on a column the admin queue view groups by, so a desktop run showed the GPU
  box as busy. It defaults to `in-process` now, with `HIDEVIDEO_WORKER_ID` overriding it — the
  same variable the Beam handlers honour, so one convention covers every writer of that column.
  The `clientIP` and `_StaticModelRepository` items that used to head this list closed earlier.

  What remains is not code. Every open item above waits on a deployment that needs accounts,
  credentials and money: a Fly app, a Cloudflare Worker, a Beam workspace. The two missing
  documents and the unreviewed local-dev tooling are the only things left that can be finished
  without one.


## Context

HideVideo is a SaaS + desktop tool that applies **adversarial perturbation** to videos and
images so machine classifiers (YOLO/CLIP detection, OCR, face, NSFW, perceptual hash, Whisper
ASR) misread the media while humans see the original. Six modules: Hide Video 1–4, Hide Image 1–2.

Today it is a **Python monolith**: FastAPI (`backend/main.py`) serves both the API and a
hand-written vanilla-JS frontend (`frontend/`); the ML engine is PyTorch/OpenCV/ffmpeg
(`backend/attacks/*`, `backend/pipeline/*`, `backend/models/*`, `backend/audio/*`). Jobs run
through a Postgres `SKIP LOCKED` lease queue consumed by an always-on GPU worker. Storage is
Cloudflare R2; Postgres is Supabase. Prod is a bare GPU VM + Docker + systemd behind a
Cloudflare Tunnel; there is no CD.

**Goal (user decisions):** rebuild as **Next.js SPA + Go backend + separated Python workers**,
migrating **incrementally (strangler)** to **full feature parity**, on the **cheapest
fully-functional managed/PaaS hosting** (not Kubernetes — too costly), with a **real message
queue**. Confirmed platform choices:

| Layer | Choice | Why |
|---|---|---|
| Frontend | **Cloudflare Workers** (static assets) | Free, unlimited bandwidth, commercial OK; same account as R2 |
| API | **Fly.io** (always-on Go VM) | ~$2–5/mo, no WS/SSE time cap, ffmpeg in image, no handshake cold-start |
| GPU workers + queue | **Beam** (serverless GPU) | RTX 4090 $0.42/hr, ~2–3s cold start, per-ms billing, **built-in `@task_queue` + autoscaler**, scale-to-zero, $30/mo credit |
| Job ledger / users / billing | **Supabase Postgres** (kept) | Zero DB migration; Alembic stays migration owner |
| Object storage | **Cloudflare R2** (kept) | $0 egress — the clear default for a video app |

**GPU-seconds are 80–95% of the bill.** Beam scale-to-zero + baking model weights into the
image + routing CPU-only modules off the GPU are the cost levers. Estimated total: **~$28–35/mo
idle** (mostly the Supabase $25 floor), **~$80–130/mo** at 30-user burst.

**"Real queue":** Beam's `@task_queue` is a genuine distributed queue with retries, DLQ, and
autoscaling — it replaces the Postgres `SKIP LOCKED` transport. Postgres remains the **durable
job ledger** (state, attempts, quotas, history, results). This satisfies the real-queue
requirement with no separate broker to run.

**Zero-migration auth:** the auth crypto is pure-stdlib (PBKDF2 password hashes in a
self-describing `pbkdf2$iters$salt$hash` format; HS256 tokens signed from `AUTH_SECRET_KEY`).
Go reproduces both byte-for-byte, so existing password hashes verify and `adv_session` cookies
issued by Python or Go validate on both — the property that makes the strangler seamless.

## Target architecture

```
Browser
  │  ├─ static SPA ......... Cloudflare Workers, asset layer (Next.js export)
  │  ├─ direct multipart ... Cloudflare R2  (upload PUTs, signed by API)
  │  └─ API + SSE .......... Cloudflare proxy/WAF ─▶ Fly.io  (Go control plane)
  │                                                    │
  │                          Supabase Postgres ◀───────┤  durable job ledger
  │                          (users, uploads, jobs,     │  (sole DB writer)
  │                           results, progress, billing)│
  │                                                      │  Go .put(job) ─▶ Beam @task_queue
  │                                                      │        (real queue + autoscaler)
  │        SSE progress ◀── in-process fan-out ◀── HTTP callbacks ◀──┐  scale-to-zero
  │                                                                   │
  │                          Beam workers (Python engine/, DB-less) ──┘
  │                            worker-cuda   HV1, HV3            (4090, weights baked)
  │                            worker-whisper HV4               (whisper baked)
  │                            worker-cpu    HV2, images, compress (CPU task, no GPU)
  │                              ▲ downloads input / uploads result ─▶ R2
```

Each worker "pulls only the resources it needs" via a **per-profile Beam app**: the CPU app
ships no CUDA and no weights; the CUDA app bakes CLIP/YOLO/torchvision/face/OCR/NSFW; the
Whisper app bakes only tiny/base/small (~215 MB). Go routes each job to the right app by module.

### The queue + worker contract (freeze in `docs/architecture/queue-contract.md`)

Workers are **DB-less** — they talk only to Beam (dispatch), the Go API (config + callbacks),
and R2 (objects). Go is the **sole Postgres writer**, so Supabase connection count stays bounded
to the always-on API (no pool storm from ephemeral scale-to-zero workers).

1. **Enqueue** — `POST /api/process`: Go validates auth + module permission + quota under the
   existing advisory lock (884211), inserts `jobs` row `state=pending`, then `beam.put({job_id,
   config, input_key})` to the module's app; sets `state=queued`, `external_task_id`,
   `dispatched_at`.
2. **Run** — Beam autoscales a GPU/CPU worker, which downloads `input_key` from R2 and runs the
   `engine/` pipeline with an **HTTP-callback progress sink**.
3. **Progress** — worker → `POST /internal/jobs/{id}/progress` (shared-secret + job token) →
   Go updates the row and fans out over SSE.
4. **Complete** — worker uploads to `results/{owner}/{job}/attempt-{n}/output{ext}`, then
   `POST /internal/jobs/{id}/complete` with the R2 key + sha256 + payload → Go writes
   `job_results`, `state=completed`. Completion is **idempotent** (conditional on state), so
   Beam retries (same job_id, attempt-scoped key) are safe.
5. **Failure / reconciliation** — worker `POST …/fail`, or the Go **reconciler** (always-on
   ticker + advisory lock) sweeps jobs stuck in `queued/processing` past a max-duration
   timeout, bumps `attempt_count`, re-dispatches, or fails at `max_attempts` (DLQ). This
   replaces the Postgres lease reaper (Beam owns worker liveness; this is the backstop for lost
   callbacks).

### Progress transport
Worker HTTP callbacks → Go **in-process pub/sub** → **SSE** (`/api/progress/{id}/events`;
WebSocket kept for parity). Single Fly instance handles ~30 users. Multi-instance later: use
Supabase **LISTEN/NOTIFY** (Supabase is always-on, so a listen connection is fine — this is why
keeping Supabase, vs a scale-to-zero DB, keeps LISTEN/NOTIFY viable) or Upstash Redis pub/sub.
This fixes today's 0%→100% split-brain regardless.

### Invariants to preserve (port, don't drop)
- Fail-closed **local isolation** `backend/environment_policy.py` (ported to Go; engine keeps
  calling `validate_environment()`); **TLS verify-full** for Supabase
  (`backend/persistence/settings.py`); maintenance mode on Alembic revision mismatch; model
  **readiness gate** (`backend/models/worker_readiness.py`, now per-profile subset baked into
  each Beam image); path-escape guards (`object_store.py::_validate_key`); **IDOR-safe 404s**.
- **Sensitive-name masking** (`backend/auth/labels.py::sanitize_for_user`, `progress_for_user`,
  `GENERIC_PROGRESS_STAGES`) + admin-section stripping (`backend/auth/page_filter.py`). In the
  SPA this becomes API-side authorization: Go serves a **role-filtered config schema** and
  sanitizes all output (results, progress, config); the bundle carries no sensitive literal,
  enforced by a **CI grep gate** over `out/**/*.js` against the `labels.py` denylist.
- Enqueue advisory lock + quotas (`MAX_ACTIVE_JOBS_PER_USER=2`, `MAX_PENDING_JOBS_GLOBAL=100`,
  no duplicate active job per upload), idempotency keys, login rate-limit/lockout, token
  denylist, Hubla webhook idempotency + version monotonicity, desktop refresh-token rotation
  with family revocation, PT-BR user-facing strings.

## Repository shape after the rebuild

```
engine/          NEW Python package (extracted from backend/) — the ML compute, no web deps
  attacks/ audio/ pipeline/ models/ core/(compute subset) storage/object_store.py
  beam_app.py    NEW: Beam @task_queue handlers (cpu/cuda/whisper) wrapping run_pipeline
go/              NEW Go control plane (Fly.io)
  cmd/hidevideo/  internal/{config,db,queue(beam dispatch),progress,auth,httpapi,storage,
                  uploads,policy,reconciler,webassets}
webapp/          NEW Next.js SPA (output:'export', TS strict, App Router) → Cloudflare Workers
deploy/          fly.toml, beam configs, the Cloudflare Worker, docker-compose.local.yml
backend/         SHRINKS to: Alembic tree + desktop app; api/auth/billing/web deleted at the end
frontend/        DELETED after SPA cutover
desktop/         KEPT (PyInstaller bundle imports engine/, runs it in-process locally — no Beam)
```

## Engine extraction (`engine/`)
Move (rename imports, **no logic change**): `backend/attacks/*`, `backend/audio/*`,
`backend/pipeline/*`, `backend/models/*`, the compute-only `backend/core/*`
(`device, video_io, frame_batcher, visual_noise, metadata_*, image_*, media_inspection,
magic_bytes, ffmpeg_path, model_paths`), `backend/storage/object_store.py`,
`backend/environment_policy.py`. Exclude all `api/`, `auth/`, `billing/`, `web/`, FastAPI deps.
Enforce with an import-linter rule ("engine may not import backend", cf.
`tests/test_dependency_contract.py`). Desktop imports `engine` and runs it in-process
(behavior unchanged). Core refactor: `pipeline/orchestrator.py` drops the global `job_manager`
import and the `manage_job_lifecycle` flag; `run_pipeline(job, path, progress_sink)` takes a
**mandatory injected sink** (the `progress_callback` param already exists). The Beam handler
(`engine/beam_app.py`) builds an `HttpCallbackProgressSink`, replacing the Postgres-polling
`backend/workers/runner.py` (lease/claim logic is dropped — Beam owns dispatch).

## Schema changes (additive Alembic migrations, Python-owned — minimal now)
- **0009**: `jobs.external_task_id TEXT`, `jobs.dispatched_at TIMESTAMPTZ`, `jobs.pool TEXT`
  (routing: cpu/cuda/whisper, backfilled from `module_id`); add `queued` to the job-state check
  constraint. No NOTIFY trigger and no lease/worker-registry tables are needed in the Beam model
  (simpler than a k8s design). Bump `expected_revision` in `backend/persistence/database.py`;
  Go gates on `alembic_version == expected_revision` (adopt goose in Go only after the FastAPI
  web tier is retired).

## Phased plan (strangler — shippable at every step; Supabase + R2 shared throughout)

**Phase 0 — Extract `engine/` + move GPU compute to Beam (biggest cost win first).** Extract
`engine/`; add `engine/beam_app.py` (cpu/cuda/whisper `@task_queue` handlers, weights baked per
profile). Add a transitional dispatch shim + callback endpoints to the **current FastAPI** so it
enqueues to Beam instead of the in-cluster GPU worker (feature-flagged). Retire the always-on
GPU VM. **Exit:** GPU is serverless + scale-to-zero, real queue live, monthly GPU cost drops
from always-on to per-job — with no frontend/Go work yet.

**Phase 1 — Go skeleton on Fly: health, auth, progress (first cutover).** `hidevideo-api` on
Fly with config, Alembic revision gate, maintenance mode, SSE broker, security-headers/CSP/
cache-policy middleware. Port auth byte-for-byte (golden vectors from Python for PBKDF2/HS256/
TOTP). Cut over `/health/*`, `/login`, `/logout`, `/me`, `/2fa/*`, `/users*`, progress SSE +
`/ws/progress/*`, `/api/status/{id}`, `/api/results/{id}`. Cloudflare DNS/proxy routes these
paths to Fly; the rest stay on the current FastAPI. Sessions interchangeable (same
`AUTH_SECRET_KEY`, `sessions` table). **Exit:** auth + progress served from Go.

**Phase 2 — Uploads + jobs on Go.** Direct-R2 multipart first (`/api/multipart/*` — the primary
path so the Fly API needs no durable disk), then resumable chunked (small-file fallback), then
`POST /api/process` (advisory-lock enqueue mirroring `job_repository.py::create` → `beam.put`),
`/api/runtime/*`, `/api/export/{id}` (presigned R2 GET redirects; resolution rescale as a
cpu-pool Beam job), `/api/stream/{id}`, `/api/video/original/{id}`. `/api/upload-reference-face`
and `/api/compress/{id}` become async cpu-pool jobs (no synchronous ML/ffmpeg in a request).
Reconciler GA. **Exit:** the whole user-facing product runs on Go + Beam.

**Phase 3 — Next.js SPA on the Cloudflare edge.** Build `webapp/` against the Go API: auth →
upload (multipart, chunked, batch ≤20) → schema-driven config form (all 6 modules) →
estimate/routing → progress (`useJobProgress`: SSE→WS→poll) → comparison/export → admin →
desktop-authorize. Strict CSP without `unsafe-inline` (build-time SHA-256 of Next's inline
bootstrap). Deploy to Cloudflare; one Worker serves the export at `/` from its asset layer and
proxies `/api/*` and `/ws/*` to Fly — Workers rather than Pages, and rather than pure routing
configuration, for the reasons recorded under `1cc9eae` in the progress log. Old
`frontend/` kept at `/legacy/` behind an admin flag; service-worker kill-switch for clients on
`hidevideo-shell-v6`. Playwright parity + bundle secret-gate green. **Exit:** `frontend/*`,
`page_filter.py` deletable.

**Phase 4 — Admin, billing, desktop pairing, decommission.** `/api/admin/{workers,models}`
(workers view now reflects Beam queue depth + in-flight jobs; models promote/rollback with the
one-active-release invariant). Billing last (Hubla webhook in **shadow mode** first, diffed vs
Python, before flipping the real URL). Desktop pairing last (installed clients in the field;
protocol bit-compatible, `tests/test_desktop_pairing_protocol.py` as contract). Delete the
FastAPI web tier + the Cloudflare Tunnel + systemd units; `backend/` shrinks to Alembic +
desktop. **Exit:** the Cloudflare Worker + Fly Go API + Beam workers + Supabase + R2; parity 100%.

## Local development
Postgres + MinIO + the Go API + a **local engine worker** that runs `run_pipeline` directly in a
loop — no Beam cloud needed. `HIDEVIDEO_ENVIRONMENT=local`, so the fail-closed isolation checks
fire (the Go port and `validate_environment()` in the worker).

Built, and not as the single `docker-compose.local.yml` this line first asked for: `compose.dev.yml`
is the whole stack behind `make dev` (`scripts/dev.py`), `scripts/local_worker.py` is the worker,
and `compose.local-worker.yml` adds that worker to the older isolated stack in `compose.local.yml`.
`docs/local-development.md` is the runbook and `docs/local-worker.md` covers the worker.
`scripts/local_acceptance.py` drives a job per module through the edge against a running stack;
`docs/validation-2026-08-29.md` is the record of the first such run.

## Edge
Replace the outbound-only Cloudflare Tunnel with **one Cloudflare Worker in front of the Fly
app** (Fly serves public HTTPS; Cloudflare provides TLS, DDoS, WAF, rate limiting). The Worker
serves the SPA from its asset layer and proxies only the prefixes it names, which is what keeps
the eight `/internal/*` worker callbacks off the public hostname — see `deploy/cloudflare/` and
the `1cc9eae` entry in the progress log. Supabase reached over TLS verify-full; R2 over the S3 endpoint. Keep R2 CORS
(`deploy/r2-cors-production.json`).

## Critical files
- `backend/pipeline/orchestrator.py` — inject progress sink, remove `manage_job_lifecycle` (split-brain fix).
- `backend/workers/runner.py` — replaced by `engine/beam_app.py` (Beam handler; drop Postgres lease/claim).
- `backend/storage/job_repository.py` — enqueue quotas/advisory lock to port into the Go `queue` package + `beam.put`.
- `backend/models/{worker_readiness,artifact_manifest}.py` + `packaging/model_manifest.json` — per-profile weight baking (manifest already tags each artifact by module).
- `backend/auth/{security,settings,totp,labels,page_filter}.py` — auth crypto to reproduce byte-for-byte; sanitization → Go serializer + role-filtered config-schema endpoint.
- `backend/environment_policy.py`, `backend/persistence/settings.py` — fail-closed isolation + TLS, ported to Go and kept in the engine.
- `frontend/js/{app,upload,multipart-upload,websocket,comparison,execution-routing}.js` — parity source of truth for the SPA.
- `deploy/systemd/*.service`, `docker-compose.yml`, `compose.local.yml`, `.github/workflows/ci.yml` — replaced by fly.toml + Beam configs + the Cloudflare Worker + docker-compose.local.yml + a build/deploy CI.

## Verification
- **Contract tests**: freeze the queue/callback contract; golden vectors from Python for
  password/JWT/TOTP formats (before Phase 1); port `tests/test_desktop_pairing_protocol.py`.
- **Per phase**: the ~90 tests in `tests/` are the spec — ported as Go table tests, cross-language
  contract tests, or kept as `engine/` tests. CI spins an empty Postgres and runs Alembic to head.
- **End-to-end (local compose)**: process one video per module (HV1–HV5, HI1–HI2) — login →
  upload (multipart + chunked) → process → live SSE progress → download — verifying routing
  (HV2/images to the CPU worker, HV1/HV3/HV5 to CUDA, HV4 to Whisper) and that non-admin output
  carries only masked labels. **Met on 29 August** — `docs/validation-2026-08-29.md`, all seven
  through the edge, the cuda and whisper modules on the CPU fallback for want of a GPU.
- **Beam staging**: deploy the three Beam apps to a staging environment; run the 30-user burst
  load test (`scripts/load_test_30_users.py` adapted) to measure cold-start latency, GPU-seconds
  per module, and per-job cost; validate the reconciler re-dispatches a killed job.
- **CI**: build + deploy Go (Fly), workers (Beam), SPA (the Cloudflare Worker); run Playwright over the
  wizard + admin plus the bundle secret-string gate; migrations run before the Go rollout.

## Cost & top risks
**Cost:** ~$28–35/mo idle (Supabase $25 + Fly $2–5 + R2 $1–2 + Beam ~$0), ~$80–130/mo at burst
(≈all Beam GPU-seconds). Biggest lever: keep cold starts low and weights baked so you don't bill
idle warm GPU; route CPU-only modules off the GPU.
1. **Cold starts** — first job after idle pays ~2–3s on Beam; acceptable for this UX. A small
   business-hours keep-warm window is the compromise if needed (avoid 24/7 warm — ~$300/mo/4090).
2. **Crypto format mismatch** (password/JWT/TOTP) → mass logout / 2FA lockout — golden vectors before Phase 1.
3. **Lost callbacks** — a worker that dies mid-job or a dropped completion callback: the Go
   reconciler (timeout-based re-dispatch, idempotent completion) is the safety net; validate in staging.
4. **DB-less-worker discipline** — workers must never open a Supabase connection (would storm the
   pool at scale-to-zero); enforce by giving the Beam images no DB creds.
5. **Desktop coupling** — `engine/` extraction must keep the PyInstaller bundle green.
