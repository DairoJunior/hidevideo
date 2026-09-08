# collapse the local stack into one command

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `a28de98af696f4c61`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 123
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-a28de98af696f4c61.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `compose.dev.yml`
- `scripts/dev.py`
- `tests/test_dev_compose_contract.py`
- `docs/local-development.md`
- `README.md`

## Verification it actually ran

```
cat > /Users/user/hidevideo/Makefile <<'MAKE'
cat > /Users/user/hidevideo/tests/test_dev_compose_contract.py <<'PY'
cat > /Users/user/hidevideo/docs/local-development.md <<'MD'
ls -d /Users/user/hidevideo/.venv /Users/user/hidevideo/venv 2>/dev/null; python3 -m pip --version 2>&1 | head -2; ls /Users/user/.local/bin | head -20; which pytest
ls /Users/user/hidevideo/conftest.py /Users/user/hidevideo/tests/conftest.py /Users/user/hidevideo/pytest.ini /Users/user/hidevideo/setup.cfg /Users/user/hidevideo/pyproject.toml 2>&1; echo "---"; cat /Users/user/hidevid
```

## What it returned

```json
{
  "summary": "Collapsed the local stack into `make dev`, which is `scripts/dev.py up` behind a one-line Makefile target, driving a new nine-service `compose.dev.yml`: Postgres, MinIO, the bucket-init job, an `hv-migrate` job running `alembic upgrade head`, the FastAPI monolith, the Go control plane as `hv-go-api`, `scripts/local_worker.py`, the nginx edge from `deploy/local-edge/` with `./webapp` mounted, and the loopback bucket forwarder. Ordering is compose's job, not the reader's: `hv-migrate` is a job with `restart: \"no\"` and every tier that gates on the Alembic revision depends on it with `service_completed_successfully`, the edge waits for Python `service_healthy` and Go `service_started`, and everything that stores an object waits for the bucket-init job to have completed.\n\nThree decisions shaped it. (1) **YAML, not JSON.** The other three compose files are JSON so tests can `json.loads` them, and the cost \u2014 no comments \u2014 is wrong for a file that is almost entirely ordering-and-why; YAML is a superset, so the new contract test reads it with one `yaml.safe_load`. YAML anchors also stop the twenty isolation-guard variables from drifting between four services, which is what makes a container refuse to boot for a reason that looks like an app bug. (2) **The isolation policy is respected, not routed around.** All three forbidden flags are `0`; `hv-go-api` gets a *narrower* `ADVERSARIAL_VIDEO_ALLOWED_HOSTS` (`127.0.0.1,localhost`) than the Python services, because Go's port of the guard does not accept `local-web` and copying Python's list there is a refusal at boot. Both tiers share one `AUTH_SECRET_KEY` (a cookie minted by Go is presented to Python on the next request behind one edge) and Go and the worker share one `HIDEVIDEO_INTERNAL_API_TOKEN`. (3) **Secret generation stays in `bootstrap_local.py`.** `dev.py` calls it for a missing file and *refuses* for an incomplete one, because that script deliberately drops keys it does not own (pinned by `tests/test_local_bootstrap.py`) and a silent re-run would delete someone's `TOTP_ENCRYPTION_KEY`. `HIDEVIDEO_INTERNAL_API_TOKEN` \u2014 the variable the runbook told you to export by hand \u2014 is *appended* to `.env.local` with a comment, the same precedent the file already carries, and is re-added on the next run if bootstrap strips it. `dev.py` also builds the SPA with `HIDEVIDEO_BUCKET_ORIGIN` (the CSP is generated at build time; without it previews are blocked by the app's own policy), reloads the edge's regenerated policy, then polls six readiness checks \u2014 `/health/ready` on both tiers, the SPA shell, both edge ports, the object store, the worker's container state \u2014 and names the check that failed instead of saying \"it did not come up\". Narration goes to stderr so stdout carries only the URLs and admin credentials. `make down/logs/status/reset/spa/test` round it out; `reset` needs the word `destroy` typed (or `YES=1`), and volumes are prefixed `hidevideo_dev_` so it can never destroy the isolated stack's data. `make test-webapp` sets `HIDEVIDEO_BUCKET_ORIGIN` too, because `npm run verify` performs a real `next build` and would otherwise cost a running stack its previews just for running the tests. I also added a short Portuguese pointer to `make dev` at the top of README.md's \"Rodando localmente\" (README.md is outside the forbidden trees).",
  "files_created": [
    "/Users/user/hidevideo/compose.dev.yml",
    "/Users/user/hidevideo/Makefile",
    "/Users/user/hidevideo/scripts/dev.py",
    "/Users/user/hidevideo/tests/test_dev_compose_contract.py",
    "/Users/user/hidevideo/docs/local-development.md"
  ],
  "verification": "Docker is installed but the DAEMON IS NOT RUNNING on this machine (\"Cannot connect to the Docker daemon at unix:///Users/user/.colima/default/docker.sock\"). The stack was never brought up; I did not start Colima, and I make no claim that it comes up. What I actually ran:\n\n1. `docker compose --env-file <scratchpad probe env> -f compose.dev.yml config` -> exit 0, then `--quiet` -> exit 0. This needs no daemon and is a full parse: it resolved every `${VAR}` / `:?` / `:-`, resolved the YAML anchors and multi-alias merge keys (`<<: [*a, *b]` \u2014 I checked the rendered env of hv-go-api, hv-migrate and local-web line by line), and rendered the port maps and every depends_on condition as intended. The probe env file was a copy of .env.local plus a fake token, in the scratchpad, and has been deleted. The real .env.local was NOT modified.\n2. `python3 -m unittest tests.test_dev_compose_contract -v` -> Ran 14 tests, OK.\n3. `python3 -m unittest tests.test_local_compose_contract tests.test_next_local_compose tests.test_local_lifecycle tests.test_local_bootstrap tests.test_local_environment_policy tests.test_dev_compose_contract` -> Ran 38 tests, OK (the neighbouring compose/bootstrap suites still pass).\n4. Mutation check on the new contract test: 12 deliberate mutations of a temp copy of compose.dev.yml (Go port drift, Postgres published, a non-loopback bind, migrate dependency downgraded to service_started, migrate turned into a restarting service, HIDEVIDEO_DESKTOP_PAIRING=1, `local-web` added to Go's allowed hosts, R2_PUBLIC_ENDPOINT_URL moved off the CSP origin, a hidevideo_local_* volume, the worker pointed at :8000, hv-go-api renamed, the edge mounting webapp/out) \u2014 all 12 were caught by the intended assertion. The first attempt reported 0 caught because setUpClass re-read the real file; re-run properly against a temp path.\n5. `ensure_environment_file` exercised in a scratchpad directory (never the real .env.local), four scenarios: missing file -> bootstrap writes it at mode 0600 and the token is appended (64 chars); second run appends nothing; a `bootstrap_local.py` re-run strips the token and the next call restores it; a file missing AUTH_SECRET_KEY etc. is refused with the exact keys named rather than repaired. All four behaved as described.\n6. `python3 scripts/dev.py --help`, `dev.py logs --help`, `make help`, `make -n dev`, `make -n reset`, `make -n reset YES=1`, `make -n logs SERVICE=hv-go-api`, `make -n test` -> all as expected.\n\nNOT run, and why: `python -m pytest -q` \u2014 pytest is not installed for the only interpreter here (/usr/bin/python3 is 3.9.6, no venv), so the full Python suite was not run; my new test is plain unittest + PyYAML (a declared dependency) and imports only stdlib modules plus engine.environment_policy, so it collects under pytest the same way the neighbouring tests do. `go test ./...` and `npm run verify` \u2014 go/ and webapp/ are being edited by other workflows right now (main.go, server.go, package.json and spa-headers.inc all changed under me mid-session), and `npm run build`/`verify` rewrites deploy/local-edge/spa-headers.inc, which is a tree I was told not to touch. Note that this is pre-existing behaviour of the SPA build, not something I introduced: `make dev` and `make spa` will regenerate that file, which is the build's own output.",
  "changes_needed_elsewhere": [
    "go/cmd/hidevideo-api/main.go (~line 231) \u2014 compress, rescale and reference-face are dead locally, and this is the one real gap in the stack. `mediaStore` is only built inside `if beam, ok := dispatcher.(*dispatch.Beam); ok`, so with no Beam credentials `httpapi.Deps.MediaTasks` is nil, `registerMediaTaskRoutes` and `registerInternalMediaTaskRoutes` both bail, and on the SPA origin POST /api/compress/{id}, POST /api/reference-face, GET /api/media-tasks/{id} and POST /api/export/{job}/rescale all 404 \u2014 while local_worker.py's `media` kind sits idle because no row is ever written for it to claim. Exact change: split the two variables. Always do `mediaStore = mediatasks.NewStore(pool.Pool())` (it needs only the pool, nothing about Beam), and keep `mediaDispatch` gated on the type assertion as it is.",
    "go/internal/httpapi/mediatasks.go (line 48) \u2014 the other half of the same change. `registerMediaTaskRoutes` currently requires `s.mediaDispatch != nil`; relax it to `s.mediaTasks == nil || s.uploads == nil` and have handleCompress, handleReferenceFace and handleRescale skip the dispatch call when `s.mediaDispatch == nil`, leaving the row `pending` for a lease worker. That is exactly what /api/process already does for jobs (`if s.dispatcher != nil && s.dispatchJob(...)` in process.go:190), so it introduces no new pattern \u2014 and once `s.mediaTasks` is non-nil, registerInternalMediaTaskRoutes mounts and the local worker's media verdicts finally have somewhere to land. I documented the gap honestly in docs/local-development.md rather than working around it.",
    "deploy/local-edge/README.md \u2014 its four-step manual sequence is now the fallback rather than the way in, and the token it tells the reader to `export` by hand is generated into .env.local by scripts/dev.py. Worth a two-line note at the top: point at `make dev` / docs/local-development.md for the ordinary case, and keep the rest of the file as what it is now \u2014 the reference for running a second, non-local control plane to exercise the direct-to-R2 path, which the local stack cannot and must not do."
  ],
  "open": [
    "Nothing has been brought up end to end. Reading the code says the core loop closes (Python's chunked upload writes uploads.state='available', which is exactly what Go's /api/process requires at process.go:144; the job goes to `pending`; local_worker.py claims it and reports over /internal/*, whose upload and job callbacks are registered unconditionally because Deps.Validator is always uploadStore), but with the daemon down I could not watch a job finish. First `make dev` on a live daemon is the real test.",
    "hv-go-api has no compose healthcheck and cannot have one: gcr.io/distroless/static-debian12 has no shell, no curl and no wget, and the binary has no health subcommand. The edge therefore waits on `service_started` for it, and scripts/dev.py polls /health/ready on :8090 from the host instead. If a container-side probe is ever wanted, the cheapest route is a `-health` flag on the Go binary \u2014 a change in go/, not made here.",
    "local-web's healthcheck allows ~190s (start_period 40s, then 30 x 5s). FastAPI startup calls get_device(), which on Apple silicon runs an MPS smoke test; if that turns out to be slower than the budget on some machine the edge will wait for a service that never reports healthy. Raising `retries` is the fix, not lowering the bar.",
    "compose.dev.yml publishes 8000, 8080, 8081, 8090 and 9000, and compose.local.yml also publishes 8000 \u2014 the two stacks cannot run at the same time. Project names and volumes are disjoint (hidevideo-dev / hidevideo_dev_* vs hidevideo-local / hidevideo_local_*), so nothing is destroyed, but the second `up` fails on a port bind. Said so in the docs; not enforced anywhere.",
    "The SPA build writes deploy/local-edge/spa-headers.inc, which is inside a tree I was told not to edit. That is the build's own output and predates this work \u2014 during this session another workflow rebuilt it *without* HIDEVIDEO_BUCKET_ORIGIN, so it currently carries `connect-src 'self'` with no bucket, which is precisely the silent failure `make dev` exists to prevent. The next `make dev` or `make spa` corrects it.",
    "I edited README.md (a short Portuguese pointer to `make dev` at the top of 'Rodando localmente'). It is outside the forbidden trees and was unmodified in git status when I started, but it is a high-traffic file \u2014 worth a glance for a conflict.",
    "The `uploads` kind of local_worker.py is idle in this stack by design: it looks for `uploaded_unverified` rows, which only the direct-to-bucket path creates, and that path is forbidden locally. It becomes useful with the second non-local control plane described in deploy/local-edge/README.md."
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


A local worker has just been added at scripts/local_worker.py - read it, it is part of what
you are wiring up.

TASK: collapse the local stack into one command.

Create a new compose file at the repository root - name it compose.dev.yml - that brings up
the WHOLE current architecture in one go:
  - Postgres and MinIO plus the bucket-creation job (copy the shape from compose.local.yml;
    you may not edit that file, but you may learn from it)
  - Alembic run to head BEFORE anything that gates on the revision starts. Both the Go control
    plane and the FastAPI app refuse to serve traffic on a revision they do not agree with, so
    a stack that starts them first comes up broken and looks like a bug in the app.
  - the FastAPI monolith
  - the Go control plane, named exactly hv-go-api because deploy/local-edge/nginx.conf resolves
    that name at startup and exits if it cannot
  - the local worker
  - the nginx edge from deploy/local-edge, with the SPA build mounted
Use healthchecks and depends_on conditions so the order is enforced by compose rather than by
the reader remembering it.

Then create ONE entry point. A Makefile at the repository root is the least surprising choice
for 'make dev'; if you prefer a script, put it at scripts/dev.py and give the Makefile one
line. Whichever you choose, one command must:
  1. generate .env.local if it is missing (scripts/bootstrap_local.py already does this - reuse
     it, do not reimplement secret generation), and generate the variables that file does not
     carry, including HIDEVIDEO_INTERNAL_API_TOKEN, which today the reader is told to export by
     hand
  2. build the SPA with HIDEVIDEO_BUCKET_ORIGIN set, because the strict CSP is generated at
     build time and without that variable the result previews are blocked by the app's own policy
  3. bring the stack up and WAIT for it to be genuinely ready, not merely started
  4. print, at the end, the URLs and the admin credentials a person needs, and nothing else

Also provide 'make down', 'make logs', 'make reset' (destroys the volumes - make it ask, or
require an explicit flag, because it deletes data), and 'make test' running all three suites.

Two things to respect rather than route around:
  - engine/environment_policy.py fails closed on HIDEVIDEO_ENVIRONMENT=local and FORBIDS
    certain flags. Read it and set only what it permits. If a feature genuinely cannot be
    exercised locally, say so in the docs rather than weakening the check.
  - tests/test_local_compose_contract.py constrains compose.local.yml. Read it and check
    whether it, or any sibling test, would also apply to a new compose file. If a contract
    test for compose.dev.yml would be valuable, write one at tests/test_dev_compose_contract.py
    - the published ports and the migration ordering are the two things most worth pinning.

Finally create docs/local-development.md: the whole thing on one page, in the repository's
voice. What one command does, what each service is for, what does NOT work locally and why
(Beam, desktop pairing, direct-to-R2 upload, billing), how to reach each URL, and how to get
back to a clean slate. Write it for someone who has never seen this repository.
````
