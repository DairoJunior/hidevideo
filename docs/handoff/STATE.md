# Where the work actually stands

Measured against the tree, not taken from the agents' own reports. Everything
below was re-run after the workflows were stopped.

## Verification, as of the handoff

| Check | Result |
|---|---|
| `gofmt -l go/` | clean |
| `go build ./...` | passes |
| `go vet ./...` | passes |
| `go test ./...` | passes, no failures |
| `cd webapp && npm run verify` | passes — typecheck, static export, and the 42-name bundle secret gate |
| The ten new/changed Python suites | **149 passed** |
| The full `pytest tests/` in the scratch venv | 386 passed, 34 failed, 30 collection errors — **all** from missing modules (`fastapi` 39, `cryptography` 18, `torch` 6, `pydantic` 2). Environmental, not regressions: the scratch venv is deliberately minimal. Run the full suite in the project container to see it green. |

Docker was never running during this session, so **nothing was exercised against
a live stack** — no Postgres, no MinIO, no browser, no Beam container. Every
"passes" above is a static or unit-level check.

## Landed and committed earlier in the session

Three commits, all green when made:

- `7173f56` — the three synchronous surfaces became media tasks (migration 0011,
  `media_tasks` table, Go store and routes, two Beam handlers, reconciler sweep).
- `2c31c99` — the impersonation reference travels in the job config, closing the
  `file_store` boundary violation the plan had carried for four slices.
- `1751e97` — the SPA client that waits, plus three screens that use it.

## Landed in the working tree, uncommitted

Written by the stopped workflows and by me directly. All of it is in the tree and
all of the verification above covers it.

**The model-tier pipeline** (mine, complete):
`scripts/ci/model_router.py`, `scripts/ci/tiered_review.py`,
`scripts/ci/requirements.txt`, `tests/test_model_router.py` (27 tests),
`.github/workflows/claude-tiered-review.yml`, `.claude/agents/{mechanical,reviewer,architect}.md`,
`.claude/settings.json`.

**The frozen queue contract** (mine, complete): `docs/architecture/queue-contract.md`.

**Go control plane** (`go-completion` group, implementation complete, review cut short):
`go/internal/billing/`, `go/internal/httpapi/billing.go` + test,
`go/internal/httpapi/internal_workers.go` + test, `engine/models/readiness_reporter.py`,
`tests/test_hubla_webhook_go_contract.py`, `tests/test_worker_model_reporting.py`,
plus edits to `config.go`, `admin.go`, `server.go`, `main.go`, `engine/beam_app.py`.

**SPA** (`spa-completion` group, implementation complete, review cut short):
`webapp/src/hooks/useBatchUpload.ts`, `webapp/src/hooks/useRouteRecommendation.ts`,
`webapp/src/components/ExecutionRoute.tsx`, `webapp/public/`,
`tests/test_service_worker_tombstone.js`, plus edits to `api.ts`, `upload.ts`,
`useUpload.ts`, `process/page.tsx`, `admin/page.tsx`, `globals.css`,
`emit-headers.mjs`, `frontend/index.html`, `frontend/service-worker.js`.

**Local development** (`local-dev` group, implementation complete, first-run
verification cut short): `Makefile`, `compose.dev.yml`, `compose.local-worker.yml`,
`scripts/dev.py`, `scripts/local_worker.py`, `docs/local-worker.md`,
`docs/local-development.md`, `tests/test_dev_compose_contract.py`,
`tests/test_local_worker.py`.

**Deployment** (`deploy-config` group): this line said "barely started ... treat
this group as **not done**", and re-checking the tree afterwards it was too
pessimistic. `fly.toml` (18 KB, with the deploy invocation, the `[env]` block and
the `[[files]]` certificate stanza), `deploy/fly/README.md` (24 KB runbook),
`deploy/fly/prod-ca-2021.crt` and `.github/workflows/deploy.yml` all landed and
are committed, along with `tests/test_fly_config.py`. What is genuinely missing
is the edge: `deploy/cloudflare/` does not exist. See the note below.

## Since the handoff

- **Nine of the thirteen blockers are fixed** (`2c0da52`) — the eleven in
  `BLOCKERS.md` plus two more found on the way, both of the same kind: an image
  that could not import the module it exists to run, and a mounted model volume
  nothing pointed at. `BLOCKERS.md` now carries a status table and the result
  inline under each item.
- Two of the original eleven, 6 and 7, were **already addressed** by `fly.toml`
  and were stale rather than open: each had been written from a single file, and
  neither accounted for what that file does.
- `tests/test_beam_deployment.py` is new and is what keeps the fixed ones fixed.
  It reads `engine/beam_app.py` with `ast` instead of importing it — importing it
  needs beam-client, which is what made every one of these invisible to CI — and
  each check was verified by reintroducing the blocker it covers.

- **All thirteen blockers are closed.** The last three were decisions rather
  than repairs and were taken by the owner: the revision gate relaxed to "at
  least this revision" (expand/contract, documented in `deploy/fly/README.md`),
  `/internal/*` kept off the public hostname, and the allowed origin made
  explicit through `ADVERSARIAL_VIDEO_ALLOWED_ORIGINS`. `0e473c7` and the edge.
- **`deploy/cloudflare/` exists**: a Worker serving the static export with
  `/api/*` and `/ws/*` proxied to Fly, `wrangler.toml`, a runbook, an `edge` job
  in `.github/workflows/deploy.yml`, and `tests/test_cloudflare_edge.py` holding
  the route list against the routes the Go server actually registers.

- **The local stack has been run, and `local-dev` has had its review pass.** Docker
  was up for the first time since the handoff, so `make dev` was executed rather
  than read: it failed on its first step for everyone (a duplicate `cwd` keyword
  in `scripts/dev.py::run`), and with that fixed it brings all nine containers up
  and reports every tier ready. The whole user loop was then exercised against it
  — sign-in, chunked upload, a `hide_video_2` job run by `scripts/local_worker.py`
  on CPU, live SSE progress, and a presigned export download. One further defect
  came out of it: the media-task routes were registered only where a Beam
  dispatcher existed, so compress, rescale and reference-face answered 404 on
  every local stack. Both fixed, both with tests verified against the mutation.
  The plan's progress log carries the detail.

## Not done

- **The Fly hostname still answers from the internet**, and the decision about it
  was taken on 29 August: the Worker injects `X-HideVideo-Edge-Auth` and the Go
  app refuses anything on `/api/` or `/ws/` without it, so the WAF, the login
  rate limit and the custom rules can no longer be skipped by addressing the
  origin by name. Two secrets, set the Worker's first.

  **What that does not close, and this is the part to keep reading:** the eight
  `/internal/*` callbacks are exempt from the check and `HIDEVIDEO_INTERNAL_API_TOKEN`
  is still the only thing in front of them. The Beam workers reach them at the Fly
  hostname without passing through Cloudflare, so an edge header cannot apply
  there — and handing the workers the header would put it in a Beam container and
  destroy what it asserts. Closing that needs Fly private networking, which is a
  design change and is now the one open item at this boundary.
- **`PYTHON_ORIGIN` is empty and stays empty.** Decided on 29 August: desktop
  pairing and Hubla billing are out of scope for the first release, so the 503 on
  `/api/desktop/` and the Hubla webhook is the intended answer rather than an
  unfinished one. `fly.toml` already has `HIDEVIDEO_DESKTOP_PAIRING=0` and
  `HIDEVIDEO_BILLING_SHADOW=1` and the SPA links to neither surface. The cost is
  written down in `deploy/cloudflare/README.md`: no desktop pairing in the first
  release, and Hubla entitlement changes stay with whatever handles them today.
- Nothing that does not need a deployment. All three groups have had their review
  pass; the SPA's is in the plan's progress log, and the one finding it left open
  is that the SPA has no linter — a tool decision rather than a defect.

Six items that stood here are done and were removed rather than left to read as
open: `deploy/beam/` and `docs/deployment.md` both exist, the browser suite is
`webapp/e2e/` and is 50 passing cases, the root `README.md` names head `0011`,
the plan's progress log carries every piece of this work, and both documents the
plan asked for are written — `docs/architecture/architecture-of-record.md` (v2.0)
and `docs/validation-2026-08-29.md`, each linked from the one it replaces.

## The decision that was left, and what was decided

`config.ExpectedRevision` was compared with exact equality, so a schema move made
every running binary of the previous revision report unready and 503 all traffic,
in both directions — a deadlock on rollback and a forced lockstep deploy.

Relaxed to "at least this revision". What it gives up is the guarantee that a
build never meets a schema it does not know, so it holds only while migrations
are additive, and that condition is now written down in `deploy/fly/README.md`
under "Migrations are additive" rather than living in a commit message. Both
stacks changed together; `BLOCKERS.md` item 10 has the detail.
