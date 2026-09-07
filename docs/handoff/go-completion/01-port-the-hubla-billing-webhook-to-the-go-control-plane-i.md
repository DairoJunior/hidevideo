# port the Hubla billing webhook to the Go control plane, in SHADOW MODE

- **Group:** `go-completion` (workflow run `wf_ca2e781d-294`)
- **Agent id:** `a74d366526039bbc7`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 93
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_ca2e781d-294/agent-a74d366526039bbc7.jsonl`
- **Superseded attempts** (same task, retried): `a4cf772e2e53c9067`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `go/internal/billing/hubla.go`
- `internal/billing/hubla.go`
- `go/internal/billing/store.go`
- `internal/config/config.go`
- `go/internal/httpapi/billing.go`
- `internal/httpapi/billing.go`
- `internal/httpapi/server.go`
- `cmd/hidevideo-api/main.go`
- `go/internal/billing/hubla_test.go`
- `go/internal/httpapi/billing_test.go`
- `internal/config/config_test.go`
- `tests/test_hubla_webhook_go_contract.py`

## Verification it actually ran

```
cd /Users/user/hidevideo/go && python3 - <<'PY'
cd /Users/user/hidevideo/go && python3 - <<'PY'
cd /Users/user/hidevideo/go && gofmt -w internal/billing/hubla_test.go && go test ./internal/billing/ 2>&1 | head -40
cd /Users/user/hidevideo/go && gofmt -l . && go test ./internal/httpapi/ -run 'Billing|Shadow|Hubla|Webhook|Outcome|Flag|Token|Oversize|Declared|Store' 2>&1 | tail -30
cd /Users/user/hidevideo/go && go vet ./... && go test ./... 2>&1 | tail -30
cd /Users/user/hidevideo/go && cat >> internal/config/config_test.go <<'GO'
cd /Users/user/hidevideo/go && python3 - <<'PY'
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_hubla_webhook_go_contract.py -q 2>&1 | tail -40
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_hubla_webhook.py tests/test_billing_catalog.py tests/test_billing_entitlements.py tests/
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_hubla_webhook_api.py -q 2>&1 | tail -8
cd /Users/user/hidevideo/go && echo "--- gofmt ---" && gofmt -l . && echo "--- build ---" && go build ./... && echo "--- vet ---" && go vet ./... && echo "--- test ---" && go test ./... 2>&1 | grep -v "no test files"
cd /Users/user/hidevideo/go && python3 - <<'PY'
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_hubla_webhook_go_contract.py tests/test_hubla_webhook.py -q 2>&1 | tail -3
cd /Users/user/hidevideo/go && gofmt -l . ; go build ./... && go vet ./... && go test ./... 2>&1 | grep -Ev "no test files" | tail -20
```

## What it returned

```json
{
  "summary": "Ported the Hubla webhook to the Go control plane in shadow mode, with no migration.\n\n**No migration \u2014 the shadow row lives in `billing_events` under its own provider.** The task's premise was slightly off: `billing_events` has no JSONB payload column (id, provider, provider_event_id, event_type, payload_hash, occurred_at, received_at, processed_at, state, error_summary). What it does have is uniqueness on `(provider, provider_event_id)` and **no CHECK constraint on `provider`**, so `provider = 'hubla-shadow'` (12 chars, inside String(24)) is a whole second namespace: the shadow row for an event cannot collide with Python's row for the same event, and shadow-side duplicate detection still works because a retry carries the same idempotency key. The shadow row's `state` column carries the state Python's own row *would* have reached (`processed`/`ignored`/`failed`, all admitted by `ck_billing_events_state`), which makes the diff a one-line join; the full derivation (plan, transition insert/update/none, user id, status, provider_version vs the live one, period start/end, cancel_at_period_end, checkout-link state) is JSON in `error_summary`, which is unbounded Text with no constraint. Alembic head stays 0011 and neither revision gate moved.\n\n**Three decisions worth calling out.**\n1. *The flag is inverted on purpose.* `HIDEVIDEO_BILLING_SHADOW` is on unless the value is exactly `\"0\"` \u2014 every other flag in `config.go` is enabled by `\"1\"`, this one defaults to writing less, because \"meant to shadow and applied\" writes subscriptions from an undiffed port and \"meant to apply and shadowed\" leaves a row saying so. `config_test.go` pins that both ways.\n2. *Shadow reads the live tables but takes no locks and consumes nothing.* The projection is read without `FOR UPDATE` (a shadow pass must not be able to block the stack it is shadowing), and the checkout link is read **unfiltered** and recorded with its `consumed_at` as found. That last one matters: Python is taking the traffic, so it has usually already consumed the link \u2014 a shadow pass that filtered the way `_consume_link` does would report `unlinked` for every successful first payment and the diff would be full of differences of its own making. A link consumed at exactly the event's `occurred_at` is instead positive evidence the two agree.\n3. *Parity over improvement in the parser.* Python's `or` falls through on any falsy value, `str(status)` makes a numeric status harmless on the deactivate path, and `json.loads` yields an int only for an integer literal. So there's a `truthy()` helper mirroring Python truthiness, a `json.Number` decode (so `7.0`/`7e0`/`\"7\"` are refused as Python refuses them), a `utf8.Valid` check (encoding/json silently substitutes U+FFFD where Python raises), a trailing-value check (`decoder.More()`), and latin-1 header semantics for `isprintable` (Starlette decodes headers latin-1). Refusal reasons, statuses and detail strings are Python's exactly: 401 only for `invalid_authentication`, 400 for every other refusal, 413 for oversize (declared length *and* bytes), 200 for every decided outcome including `unlinked`, 500 on a store failure so the provider retries.\n\n**Edge routing \u2014 unchanged, as instructed.** Two lines in `deploy/local-edge/nginx.conf` matter:\n- **Line 127**, `location / { proxy_pass http://python_monolith; ... }` in the port-8080 server (the production-shaped split). `/api/billing/hubla/webhook` falls through to it today. The flip is inserting `location /api/billing/ { proxy_pass http://go_control_plane; include /etc/nginx/proxy.inc; }` above it. Before that: the shadow diff query in `store.go`'s doc comment returns no rows across a real billing week; `HIDEVIDEO_BILLING_SHADOW=0` is set deliberately (the boot log emits a `Warn` when it is); and Hubla's dashboard URL is moved in the same change, since Python keeps answering the old one.\n- **Line 144**, `location /api/ { proxy_pass http://go_control_plane; ... }` in the port-8081 (SPA) server, already sends the webhook path to Go as a catch-all. Harmless while shadow is on (a shadow row and a 200, no billing effect, but Python never sees that delivery either) \u2014 and it means anyone flipping the flag off gets a real applying webhook on that origin without touching line 127. Someone should decide whether 8081 needs an explicit `location /api/billing/ \u2192 python_monolith`; I did not add one because that is edge routing.",
  "files": [
    "/Users/user/hidevideo/go/internal/billing/hubla.go",
    "/Users/user/hidevideo/go/internal/billing/store.go",
    "/Users/user/hidevideo/go/internal/billing/hubla_test.go",
    "/Users/user/hidevideo/go/internal/httpapi/billing.go",
    "/Users/user/hidevideo/go/internal/httpapi/billing_test.go",
    "/Users/user/hidevideo/go/internal/httpapi/server.go",
    "/Users/user/hidevideo/go/internal/config/config.go",
    "/Users/user/hidevideo/go/internal/config/config_test.go",
    "/Users/user/hidevideo/go/cmd/hidevideo-api/main.go",
    "/Users/user/hidevideo/tests/test_hubla_webhook_go_contract.py"
  ],
  "verification": "All from /Users/user/hidevideo/go:\n- `gofmt -l .` \u2192 prints nothing.\n- `go build ./...` \u2192 clean.\n- `go vet ./...` \u2192 clean.\n- `go test ./...` \u2192 all packages ok, including the two new suites (`internal/billing`, `internal/httpapi`).\n\nFrom /Users/user/hidevideo with the provided venv:\n- `pyenv/bin/python -m pytest tests/test_hubla_webhook_go_contract.py tests/test_hubla_webhook.py -q` \u2192 20 passed.\n- `pyenv/bin/python -m pytest tests/test_hubla_webhook.py tests/test_billing_catalog.py tests/test_billing_entitlements.py tests/test_billing_usage.py tests/test_billing_migration_contract.py tests/test_billing_checkout_link_migration.py tests/test_migration_contract.py tests/test_media_tasks_migration.py tests/test_hubla_webhook_go_contract.py -q` \u2192 47 passed.\n\nCould not run: `tests/test_hubla_webhook_api.py` fails at import with `ModuleNotFoundError: No module named 'fastapi'` (it imports `backend.api.routes_billing`). That is the venv's stated limitation, not a regression \u2014 I changed no Python source. The Go store's SQL is likewise unexercised: this repo has no Postgres-backed store tests (`internal/mediatasks`, `internal/uploads` have none either), so `Apply`/`Shadow` are covered by the route tests through a fake and by unit tests of the pure pieces, not against a live database.\n\nThe golden vectors are real cross-language constants, not self-computed: `sha256` of the exact `json.dumps` bytes of the Python test payload (`3e1cebbd\u2026f548`) and of the 43-char reference `\"A\"*43` (`0f007385\u2026cd1a`) were computed with Python's hashlib and hard-coded in the Go tests.\n\nNote: `git status` shows unrelated modifications under `webapp/`, `frontend/` and other new files that appeared during this session from work outside my task. I did not touch them, and I did not commit, add or stash anything.",
  "open": [
    "No integration test against a real Postgres, so the SQL in go/internal/billing/store.go is unproven: the ON CONFLICT clause names, the `for update` placement, the `nullif($n,'')` casts and the `::uuid` casts have been reviewed against migrations 0006/0007 by eye only. Worth one run against the local compose database before the flag is ever flipped.",
    "parseTimestamp accepts six explicit ISO layouts; datetime.fromisoformat (3.11+) accepts more. A form Python accepts and Go does not is a 400 here against a 200 there. It is logged with its reason and the idempotency key so the pair is findable, but nothing records it in the database \u2014 a parse refusal never reaches billing_events on either stack.",
    "customer_email uses strings.ToLower where Python uses str.casefold(). They differ only for characters no deliverable address contains (\u00df, \ufb01); matching exactly would mean promoting golang.org/x/text to a direct dependency.",
    "The subscription write reproduces Python's read-then-write shape rather than an upsert, so two first-time events for one subscription still race into a unique violation and a 500 the provider retries. Left as-is deliberately: an ON CONFLICT DO UPDATE would let the losing writer bypass the should_apply_event comparison, which happens in application code on both stacks.",
    "An absurd `credits` value (millions of days) produces a period the database refuses, and both stacks answer 500 forever. Python has the same behaviour via OverflowError; I did not add a bound Go-side because that would itself be a divergence.",
    "deploy/local-edge/nginx.conf line 144 already routes /api/billing/ to Go on the port-8081 SPA origin via the /api/ catch-all. A human should decide whether to exclude it; changing it was out of scope.",
    "No docs entry. The repo has a habit of `docs: record \u2026` commits after each phase, and docs/plans/rebuild-spa-go-beam.md still lists billing as untouched \u2014 but the task named no docs file, so I left them alone."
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


TASK: port the Hubla billing webhook to the Go control plane, in SHADOW MODE.

The Python implementation is the specification. Read all of it:
  backend/api/routes_billing.py        (the route)
  backend/billing/hubla.py             (settings, authenticate_webhook, parse_webhook,
                                        checkout_reference_hash, should_apply_event)
  backend/billing/hubla_service.py     (handle)
  backend/billing/hubla_repository.py  (process, _consume_link, _finish - the DB effects)
  backend/billing/catalog.py, entitlements.py, service.py, repository.py
  backend/persistence/models.py        (billing_plans, subscriptions, billing_events,
                                        usage_periods, usage_ledger, billing_overrides,
                                        billing_checkout_links - migrations 0006 and 0007)
  tests/test_hubla_webhook.py, tests/test_hubla_webhook_api.py, tests/test_billing_*.py

Why shadow mode: docs/plans/rebuild-spa-go-beam.md says billing goes last and runs in shadow
mode, diffed against Python, before the real webhook URL is flipped. Money is the one surface
where a subtle port bug is not recoverable by re-running the job. So:

- POST /api/billing/hubla/webhook is registered in Go only when billing is configured.
- A config flag decides what it does. Name it HIDEVIDEO_BILLING_SHADOW, default ON (shadow)
  so a deployment cannot start applying billing effects by accident - it has to be turned off
  deliberately. Explain that default in a comment.
- In shadow mode the handler authenticates, parses and derives exactly what it WOULD do -
  the plan, the subscription transition, the period effect - and records that derivation
  where it can be compared against what Python actually did for the same event. It must not
  write a subscription, a period or a ledger row.
- With the flag off it applies for real, reproducing hubla_repository.process byte for byte:
  the same idempotency on provider_event_id, the same payload hash, the same version
  comparison (should_apply_event), the same checkout-link consumption, the same terminal
  states.
- The authentication is a constant-time token compare plus the idempotency key, exactly as
  authenticate_webhook does it. Reproduce Python's refusals and its status codes; a webhook
  provider retries on anything that is not a 2xx, so getting these wrong means a retry storm
  or a silently dropped payment.

Where to record the shadow derivation: strongly prefer NOT adding a migration. The
billing_events table already carries a JSONB payload and a state; look at whether a shadow
row can live there under its own state or marker without colliding with what Python writes,
and without breaking any CHECK constraint. Only if that is genuinely impossible, add
migration 0012 following the rules above. Say which you chose and why.

Build it as go/internal/billing/ (the crypto, parsing and the store) plus
go/internal/httpapi/billing.go (the route). Declare a narrow interface in httpapi and add it
to Deps and Server the way MediaTaskStore was added - read the diff of
go/internal/httpapi/server.go for the pattern. Wire it in go/cmd/hidevideo-api/main.go.

Golden vectors matter here as much as they did for auth. Write Go tests that use the SAME
example payloads and tokens the Python tests use, so a divergence in parsing or hashing shows
up as a failing test rather than as a wrong charge.

Also add a cross-language contract test in tests/ (Python) that reads the Go source or a
shared fixture and asserts the two agree on the pieces that must not drift: the accepted
event types, the plan mapping keys, the terminal states, and the status codes. Follow the
shape of tests/test_media_tasks_migration.py, which reads Go source with a regex and compares
it to the Python constants.

Do NOT change the edge routing - the webhook URL stays pointed at Python until a human flips
it, which is the whole point of shadow mode. Do note in your summary exactly which line of
deploy/local-edge/nginx.conf would need to change, and what has to be true before it does.
````
