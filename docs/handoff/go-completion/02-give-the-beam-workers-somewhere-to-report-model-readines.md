# give the Beam workers somewhere to report model readiness, and close the

- **Group:** `go-completion` (workflow run `wf_ca2e781d-294`)
- **Agent id:** `a441daa8029580d6f`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 84
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_ca2e781d-294/agent-a441daa8029580d6f.jsonl`
- **Superseded attempts** (same task, retried): `afdf9f0988acb53a5`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/admin_insert.go`
- `go/internal/httpapi/internal_workers.go`
- `go/internal/httpapi/internal_workers_test.go`
- `engine/models/readiness_reporter.py`
- `tests/test_worker_model_reporting.py`

## Verification it actually ran

```
cat > /private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/admin_insert.go <<'EOF'
cat > /Users/user/hidevideo/go/internal/httpapi/internal_workers.go <<'EOF'
python3 - <<'PY'
cat > /Users/user/hidevideo/go/internal/httpapi/internal_workers_test.go <<'EOF'
python3 - <<'PY'
cat > /Users/user/hidevideo/tests/test_worker_model_reporting.py <<'EOF'
cd /Users/user/hidevideo/go && gofmt -l . && echo "gofmt: clean" && go build ./... && echo "build: ok" && go vet ./... && echo "vet: ok" && go test ./... 2>&1 | tail -30
python3 - <<'PY'
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_worker_model_reporting.py tests/test_beam_app.py tests/test_dependency_contract.py tests
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_worker_model_reporting.py tests/test_beam_app.py tests/test_dependency_contract.py tests
python3 - <<'PY'
git status --short && echo "=== python final ===" && /private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_worker_model_reporting.py tests/tes
```

## What it returned

```json
{
  "summary": "Beam workers can now report model readiness to the Go control plane, and `_StaticModelRepository` is gone.\n\nGo side: `POST /internal/workers/{worker_id}/models` (new `go/internal/httpapi/internal_workers.go`), behind the same `requireInternalToken` shared-secret gate as the job/upload/media-task callbacks and, like them, never routed at the edge (`/internal/` is deliberately absent from the edge's location list, so no edge change was needed). The handler reproduces `PostgresModelRepository.record_worker_state`'s clamps \u2014 worker_id 128, model_key 96, version 64, message 500 \u2014 and its state validation, with a comment saying why: the operator panel reads `worker_model_inventory` without knowing which stack wrote a row. Two deliberate departures, both commented: the clamp counts runes rather than bytes (Python slices characters, and a byte cut can leave invalid UTF-8 that Postgres refuses), and `observed_sha256` is rejected rather than clamped (a truncated digest looks like a real observation and never matches). The store method lives in `go/internal/admin` as asked \u2014 it already owns this table and its reader \u2014 as one statement: a single `insert \u2026 select from unnest(...) on conflict (worker_id, model_key) do update`, so a restarted container or a re-run `on_start` moves its own row instead of adding a second, and a whole warming pass lands or does not.\n\nThree decisions shaped the rest. (1) The release arrives by name, not id: a worker has never seen a release's uuid. (2) A report against a release the control plane has retired is **recorded anyway** and answered `release_active: false` \u2014 refusing the write would leave the panel unable to tell the wrong-weights container from one that never reported, which is the blindness the table exists to remove. (3) That flag is what closes the other half of the gap: the container still makes its own local claim (`active_release()` compares the baked manifest against `HIDEVIDEO_MODEL_RELEASE`), but the control plane now vetoes it, so the docstring's \"trusts its own locally configured manifest\" is no longer true either.\n\nPython side: `engine/models/readiness_reporter.py` holds `HttpModelRepository` (stdlib only), a drop-in for `PostgresModelRepository` down to the keyword arguments. It lives outside `beam_app.py` on purpose \u2014 that module cannot be imported without deploy-only `beam-client`, so a class defined there is a class the suite skips, which is not acceptable for a fail-closed gate. The raise-or-log question is split along \"was the report understood\": an undeliverable report (refused connection, timeout, 5xx) is logged and the verified container keeps serving, because a panel outage must not become a fleet outage; anything the control plane understood and refused (any 4xx, or `release_active: false`) raises `ModelReleaseRejected`, which `prepare_worker_models` turns into blocked readiness and `on_start` turns into a container that never claims a task \u2014 including a rejected shared secret, since such a container could not report a job's completion either. `verified_at` becomes a `verified` flag so the row's clock stays on the writing tier.\n\nThe KNOWN GAP paragraph was removed from `engine/beam_app.py`'s module docstring, replaced by a short factual paragraph on where readiness now goes; the sentence that referred back to it (\"the same kind of gap\") was rewritten so the docstring still reads. `/health/ready`'s payload is untouched \u2014 the new route changes nothing it reports. No migration: this writes migration 0008's table, and the 0011 gates are unchanged.",
  "files": [
    "/Users/user/hidevideo/go/internal/httpapi/internal_workers.go",
    "/Users/user/hidevideo/go/internal/httpapi/internal_workers_test.go",
    "/Users/user/hidevideo/go/internal/admin/admin.go",
    "/Users/user/hidevideo/go/internal/httpapi/server.go",
    "/Users/user/hidevideo/go/cmd/hidevideo-api/main.go",
    "/Users/user/hidevideo/engine/models/readiness_reporter.py",
    "/Users/user/hidevideo/engine/beam_app.py",
    "/Users/user/hidevideo/tests/test_worker_model_reporting.py",
    "/Users/user/hidevideo/tests/test_beam_app.py"
  ],
  "verification": "From /Users/user/hidevideo/go: `gofmt -l .` printed nothing; `go build ./...`, `go vet ./...` and `go test ./...` all passed (internal/httpapi ok, 12 new behaviour tests in internal_workers_test.go).\n\nFrom /Users/user/hidevideo, with the task's venv: `python -m pytest tests/test_worker_model_reporting.py tests/test_beam_app.py tests/test_dependency_contract.py tests/test_docker_context.py tests/test_migration_contract.py tests/test_model_router.py -q` -> 53 passed, 14 skipped. The 14 skips are all of tests/test_beam_app.py, which skips without beam-client \u2014 including the two OnStartTests I had to edit (the old one asserted `beam_app._StaticModelRepository`), so my change to that file is verified by reading only, not by execution. tests/test_hv5_model_lifecycle.py could not be run at all: it imports torch, which this venv does not have.\n\nTwo things nothing here can execute: admin.RecordWorkerModels' SQL never touched a Postgres (this repo has no DB-backed Go tests), and the httpapi tests exercise it through a fake keyed exactly as uq_worker_model_inventory is. The upsert clause and the shared vocabulary are pinned instead by source-reading assertions in tests/test_worker_model_reporting.py's GoContractTests, in the style of tests/test_hubla_webhook_go_contract.py \u2014 those did run.",
  "open": [
    "The unnest/on-conflict insert in admin.RecordWorkerModels has not run against a real Postgres. Worth one manual `curl` against the local-edge stack in deploy/local-edge/README.md's style before trusting it in production \u2014 the shapes I would check are the text[]/bool[] casts and that RowsAffected counts updates as well as inserts.",
    "Docs still describe the gap as open: docs/plans/rebuild-spa-go-beam.md lines 104 and ~1294, and docs/architecture/phase0-queue-and-dispatch.html line ~1045 all name `_StaticModelRepository`. Left untouched because docs were not in the task's file list and this repo records docs in their own commit.",
    "Nothing in deploy/ or packaging/ sets HIDEVIDEO_MODEL_RELEASE (only MODEL_MANIFEST_PATH, in the systemd unit). That means the gated cuda/whisper pools already fail closed today on active_release_mismatch, before and after this change; with the route in place they additionally need that release seeded in model_releases, or every report comes back 404 and the container stays out of the queue. A deploy step, not a code one.",
    "tests/test_beam_app.py's OnStartTests now needs HIDEVIDEO_API_BASE_URL and HIDEVIDEO_INTERNAL_API_TOKEN in the environment (patched in), and I added a third case asserting a missing callback environment stops the container. None of the three can run without beam-client installed."
  ]
}
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
You are working in /Users/user/hidevideo, on branch feat/deploy-tools. Read before you write.

THE HOUSE STYLE IS NOT OPTIONAL. This repository has a very distinctive voice and a
reviewer will reject code that does not match it. Study these files first and imitate them:
  go/internal/httpapi/mediatasks.go
  go/internal/mediatasks/mediatasks.go
  go/internal/uploads/validation.go
  engine/media_tasks.py

Rules distilled from them:
- Comments explain WHY, in flowing prose sentences, not what the line does. The best comments
  name the alternative that was rejected and the failure it would have caused. Example of the
  register: "Guarded on the key it was asked to replace, not just on the id: a second
  compression, or a re-dispatched one that raced the first, must not move the row onto an
  object derived from bytes that are no longer the upload's."
- Every package and every exported type carries a doc comment in that voice.
- Never write a comment that restates the code ("// increment the counter").
- Go: narrow interfaces declared in the consuming package (see httpapi.Deps); SQL state
  transitions guarded in the WHERE clause rather than checked first; helpers writeJSON,
  writeDetail, writeError, decodeBody, decodeJSONInto, requireUser, requireInternalToken,
  currentUser already exist in internal/httpapi - use them.
- User-facing strings are Brazilian Portuguese, matching what the FastAPI app returns.
- Tests are behaviour tests with prose names that state the invariant, e.g.
  TestARepeatedVerdictDoesNotRepointTwice. Each test carries a comment saying why the
  behaviour matters. Look at go/internal/httpapi/mediatasks_test.go for the shape and reuse
  its harness (newAuthHarness, testUser, withCookie, withBearer, h.call).

HARD CONSTRAINTS
- Do NOT git commit, git add, or git stash. Leave your work in the working tree.
- Do NOT touch files outside the ones your task names, except where the task says to wire.
- Before you finish you MUST run, from /Users/user/hidevideo/go:
      gofmt -l .     (must print nothing)
      go build ./...
      go vet ./...
      go test ./...
  and fix anything you broke. Report honestly if something still fails.
- If you add or change Python, run the relevant tests with
  /private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest <files> -q
  from /Users/user/hidevideo. That venv has pytest, sqlalchemy, alembic, opencv-python-headless and numpy
  only - no fastapi, no torch. Tests that need those cannot be run here; say so rather than
  pretending.
- The Alembic head is 0011 and both stacks gate on it
  (go/internal/config/config.go ExpectedRevision, backend/persistence/database.py). If you add
  a migration it is 0012, it goes in backend/persistence/migrations/versions/, you must mirror
  the table in backend/persistence/models.py, add it to the expected-table set in
  tests/test_migration_contract.py, and bump BOTH revision gates. Prefer not needing one.


TASK: give the Beam workers somewhere to report model readiness, and close the
_StaticModelRepository placeholder.

Read first:
  engine/beam_app.py                       - the KNOWN GAP note in the module docstring and
                                             the _StaticModelRepository class
  engine/models/worker_readiness.py        - prepare_worker_models and what it wants from a
                                             model_repository
  backend/models/artifact_repository.py    - record_worker_state, the shape Go must persist
  backend/persistence/models.py            - worker_model_inventory, model_releases,
                                             model_artifacts (migration 0008)
  go/internal/admin/                       - ModelStatus already reads this table
  go/internal/httpapi/internal_jobs.go     - the shared-secret gate the worker callbacks use
  go/internal/httpapi/internal_uploads.go  - the closest existing example of a worker callback

The gap, in the worker's own words: a DB-less Beam worker must never open a Postgres
connection, so record_worker_state cannot be called there; the container currently trusts its
own locally configured manifest as "the active release" and drops the readiness writes on the
floor. That means the operator panel's worker inventory is empty for every Beam worker, and
nothing can tell a container that synced the wrong weights from one that synced none.

Build:
1. Go: POST /internal/workers/{worker_id}/models - shared-secret gated like the other
   /internal routes, never reachable through the edge. It takes the release, the per-artifact
   states and messages, and writes worker_model_inventory the way record_worker_state does:
   the same bounds on worker_id, model_key, version and message, the same state validation.
   Reproduce Python's clamping rather than inventing your own, and say in a comment that the
   two write the same rows because the operator panel reads them without knowing which stack
   produced them.
   Idempotency matters: a container restarts and reports again, and Beam retries a task whose
   on_start already ran. A repeated report must be an upsert, not a second row.
2. Go: a store method in go/internal/admin/ (it already owns this table) rather than a new
   package, unless reading the code shows that is the wrong home - say which and why.
3. Python: replace _StaticModelRepository in engine/beam_app.py with an HTTP-backed
   implementation that posts to that endpoint, using the same HIDEVIDEO_API_BASE_URL and
   HIDEVIDEO_INTERNAL_API_TOKEN the other callbacks use. Follow the shape of
   UploadValidationCallback in engine/beam_app.py. Decide deliberately whether a failed report
   should raise (blocking the container) or be logged - a container that is ready but could
   not say so is a different failure from one that is not ready, and the readiness GATE must
   still fail closed. Explain the choice in the docstring.
4. Remove the KNOWN GAP paragraph from engine/beam_app.py's module docstring, since it will no
   longer be true, and say in your summary that it was removed.
5. /health/ready currently reports direct_r2_upload and desktop_pairing off the mounted
   surface. Leave that payload alone - other probes read it - unless adding the route changes
   what is true.

Tests: Go behaviour tests for the callback (auth refused without the secret, a repeated report
is an upsert, a malformed body is a 400, the bounds are applied). A Python test for the new
repository class that stands up a tiny HTTP server and asserts what it posts - see
tests/test_beam_app.py for that pattern, but note that file skips without beam-client
installed, so put your test somewhere it will actually run: a new tests/ file that imports
only the class you added, not the whole beam_app module, if that is possible without
contortions.
````
