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

**Deployment** (`deploy-config` group, barely started): `tests/test_fly_config.py`
and possibly a partial `fly.toml`. Treat this group as **not done**.

## Not done

- **The eleven deployment blockers in `BLOCKERS.md`.** Five of them mean the Beam
  workers could never have started. Read that file first — two of the five are in
  `engine/beam_app.py` and have to be fixed together.
- The deployment configuration itself: `fly.toml`, `deploy/fly/`, `deploy/beam/`,
  `deploy/cloudflare/`, `docs/deployment.md`, `.github/workflows/deploy.yml`.
- The Playwright suite. The `spa-completion` group was stopped before writing it.
- The adversarial review passes for the Go, SPA and local-dev groups — the
  implementations are unreviewed.
- The docs pass: the root `README.md` still says the Alembic head is `0009` (it is
  `0011`) and that the SPA has six screens; the plan's progress log has no entry
  for any of this work; the plan still asks for an architecture-of-record in
  Markdown and a validation record.
- The HTML document that was the final deliverable.

## One decision left to you

`config.ExpectedRevision` is compared with exact equality, so a schema move makes
every running binary of the previous revision report unready and 503 all traffic —
in both directions. That makes rollback across a migration a deadlock and forces
lockstep deploys.

Relaxing it to "at least this revision" would allow expand/contract deploys, but
it weakens a fail-closed safety property, so I did not change it. `BLOCKERS.md`
item 10 has the detail.
