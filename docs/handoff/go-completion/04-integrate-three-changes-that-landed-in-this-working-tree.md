# integrate three changes that landed in this working tree one after another, and make

- **Group:** `go-completion` (workflow run `wf_ca2e781d-294`)
- **Agent id:** `a510d16312ac2e7bb`
- **State when the workflow was stopped:** INTERRUPTED — did not return
- **Assistant turns:** 142
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_ca2e781d-294/agent-a510d16312ac2e7bb.jsonl`
- **Superseded attempts** (same task, retried): `a3291da9e29bda52f`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## Verification it actually ran

```
cd /Users/user/hidevideo/go && echo "=== gofmt ===" && gofmt -l . && echo "=== build ===" && go build ./... 2>&1 | head -50
cd /Users/user/hidevideo/go && echo "=== vet ===" && go vet ./... 2>&1 | head -50; echo "=== test ===" && go test ./... 2>&1 | tail -60
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_hubla_webhook_go_contract.py tests/test_worker_model_reporting.py -q 2>&1 | tail -40
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/ -q -p no:cacheprovider 2>&1 | tail -35
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/ -q -p no:cacheprovider --continue-on-collection-errors 2>&1 | grep -E '^(FAILED|ERROR)|passe
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/ -q -p no:cacheprovider --continue-on-collection-errors 2>&1 | grep -E '^\x1b\[31mFAILED' | s
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_load_test_harness.py -q -p no:cacheprovider 2>&1 | sed -e 's/\x1b\[[0-9;]*m//g' | head -
cd /Users/user/hidevideo/go && gofmt -l . ; go vet ./... 2>&1 | head -20
cd /Users/user/hidevideo/go && python3 - <<'PY'
cd /Users/user/hidevideo/go && go build ./... && go test ./internal/httpapi/ ./internal/config/ 2>&1 | tail -20
/private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pyenv/bin/python -m pytest tests/test_worker_model_reporting.py tests/test_hubla_webhook_go_contract.py tests/test_beam_app.py
python3 - <<'PY'
python3 - <<'PY'
```

## What it returned

_Nothing — interrupted before returning. Its work is whatever is in the files above plus its transcript._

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


TASK: integrate three changes that landed in this working tree one after another, and make
the whole thing green.

They are: the Hubla webhook ported to Go in shadow mode; a worker model-readiness reporting
endpoint plus the engine client for it; and a trusted-forwarded-header clientIP.

Run `git status` and `git diff` in /Users/user/hidevideo to see everything that changed. Then:

1. Make the tree build and pass. From /Users/user/hidevideo/go: gofmt -l . (must print nothing),
   go build ./..., go vet ./..., go test ./.... From /Users/user/hidevideo, run the Python tests that can
   run in the scratch venv named in the constraints above.
2. Look for the seams three separate authors leave behind: two narrow interfaces that should
   have been one, duplicated helpers, a Deps field added twice in different styles,
   inconsistent naming between the new /internal routes, config keys that do not follow the
   HIDEVIDEO_* convention already in config.go, two different ways of clamping the same
   string. Fix them.
3. Check go/README.md: its route table and its "What is still Python's" list must now be
   accurate. Add the new routes. Billing's webhook is still Python's in practice because the
   edge has not been flipped - say that precisely rather than moving it to the Go column.
4. Check that no new route is reachable through deploy/local-edge/nginx.conf that should not
   be, and that any route the edge now needs to know about is listed. The /internal/ prefix
   already routes to Go on the legacy origin - confirm the new internal route is covered and
   that it is NOT exposed on the SPA origin if that would be wrong.
5. Do NOT commit.

Report the real state. If a test fails and you could not fix it, say which and why.
````
