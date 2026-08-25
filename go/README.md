# Go control plane

This is the control plane, and it now serves the whole user-facing product:
sign-in and 2FA, the direct-to-bucket upload, job admission and dispatch, live
progress, downloads, and the operator panel. The FastAPI app in `backend/` is
down to the surfaces that have not been rebuilt yet. Both stacks still run
against the same Postgres and the same Cloudflare R2, so whatever either writes
the other has to be able to read.

What is still Python's:

- The chunked upload path — `/api/uploads/*` and `/api/upload` — plus
  `/api/upload-image` and `/api/upload-reference-face`
  (`backend/api/routes_upload.py`). The direct-to-R2 route below replaces it
  for the SPA; the old one stays while the legacy UI does.
  `/api/upload-reference-face` in particular has no successor on this side:
  its replacement, `POST /api/reference-face`, takes an upload id rather than
  a multipart form, because the photo now goes through the ordinary upload
  path first.
- Billing (`/api/billing/hubla/webhook`).
- The legacy HTML pages `backend/main.py` serves out of `frontend/`.
- Alembic. The migrations live in `backend/persistence/migrations/` and the
  head is `0011`. This app reads the revision and refuses to serve traffic on
  one it does not agree with (see `/health/ready`), but never applies a
  migration itself.

`docs/plans/rebuild-spa-go-beam.md` has the intended end state and the log.

## Routes

Everything this build registers, from `internal/httpapi/*.go`:

    GET    /health/live                              public
    GET    /health/ready                             public

    POST   /api/auth/login                           public
    POST   /api/auth/logout                          public
    GET    /api/auth/me                              session
    POST   /api/auth/2fa/setup                       session
    POST   /api/auth/2fa/verify                      session
    POST   /api/auth/2fa/disable                     session
    GET    /api/auth/users                           admin
    POST   /api/auth/users                           admin
    PATCH  /api/auth/users/{user_id}/modules         admin
    DELETE /api/auth/users/{user_id}                 admin

    POST   /api/multipart/start                      session
    GET    /api/multipart/{upload_id}                session
    POST   /api/multipart/{upload_id}/parts/sign     session
    POST   /api/multipart/{upload_id}/complete       session
    DELETE /api/multipart/{upload_id}                session

    POST   /api/process                              session
    GET    /api/status/{job_id}                      session
    GET    /api/results/{job_id}                     session
    GET    /api/progress/{job_id}/events             session   (SSE)
    GET    /ws/progress/{job_id}                     session   (WebSocket)

    GET    /api/export/{job_id}                      session
    POST   /api/export/{job_id}/rescale              session
    GET    /api/stream/{job_id}                      session
    GET    /api/video/original/{video_id}            session

    POST   /api/compress/{video_id}                  session
    POST   /api/reference-face                       session
    GET    /api/media-tasks/{task_id}                session

    GET    /api/runtime/capabilities                 session
    POST   /api/runtime/recommend                    session
    GET    /api/config-schema                        session

    POST   /api/desktop/authorize                   session   (flag)
    POST   /api/desktop/token/challenge              public    (flag)
    POST   /api/desktop/token                        public    (flag)
    POST   /api/desktop/refresh                      public    (flag)
    POST   /api/desktop/logout                       session   (flag)
    GET    /api/desktop/sessions                     session   (flag)
    DELETE /api/desktop/sessions/{session_id}        session   (flag)

    GET    /api/admin/workers                        admin
    GET    /api/admin/models                         admin
    POST   /api/admin/models/promote                 admin + same-origin + typed confirmation
    POST   /api/admin/models/rollback                admin + same-origin + typed confirmation

    POST   /internal/jobs/{id}/progress              shared secret
    POST   /internal/jobs/{id}/complete              shared secret
    POST   /internal/jobs/{id}/fail                  shared secret
    POST   /internal/uploads/{id}/validated          shared secret
    POST   /internal/uploads/{id}/rejected           shared secret
    POST   /internal/media-tasks/{id}/complete       shared secret
    POST   /internal/media-tasks/{id}/fail           shared secret

Several groups are conditional, and deliberately: without a bucket configured
the multipart routes are not registered, without a database-backed admin store
the admin routes are not, without a validator the upload callbacks are not,
without `HIDEVIDEO_DESKTOP_PAIRING` the desktop routes are not, and without a
worker platform to dispatch to the media-task routes are not.
A route that is absent produces a 404 the edge can fall through on; a route
that is present and broken produces a 500 that looks like an outage.

This list and `deploy/local-edge/nginx.conf` have to move together. The edge is
what decides which stack answers a path, so a route added here that the edge
does not know about is dead code, and a path the edge sends here that this
build does not register is a 404 in front of a user. The nginx file is the
source of truth for the split; this list is the source of truth for what exists
to be split.

## Dependencies

Three direct ones, in `go.mod`; the rest is the standard library.

- `github.com/jackc/pgx/v5` — the Postgres driver and its pool. Go ships no
  Postgres driver, and this process is the only writer of job state. Two of
  those writes need more than a query runner: the transaction-scoped advisory
  lock that serialises admission against Python's, on the same lock number
  (`internal/jobs/create.go`), and a session-level one held on a single
  acquired connection so only one instance sweeps at a time
  (`internal/jobs/lease.go`).
- `github.com/gorilla/websocket` — the server half of
  `/ws/progress/{job_id}`. `net/http` does not implement the WebSocket
  protocol, and the frames have to match `backend/api/websocket_progress.py`
  exactly so `frontend/js/websocket.js` reads either stack's stream unchanged.
- `github.com/skip2/go-qrcode` — renders the enrolment QR that
  `POST /api/auth/2fa/setup` returns as a `data:image/png;base64` URL.

Note what is *not* a dependency: the auth primitives below are stdlib, Fernet
included, because they have to agree with Python byte-for-byte and a
third-party implementation is one more thing that can drift.

    go test ./...

## internal/authcrypto

Reimplements `backend/auth/{security,totp}.py` byte-for-byte: PBKDF2 password
hashes, HS256 session tokens, RFC 6238 TOTP, and the `sha256(jti)` key used by
`sessions.token_hash` for revocation.

This is the piece the cutover depends on. Both apps must accept each other's
cookies and password hashes for as long as both serve traffic, so a divergence
here logs every user out and locks anyone with 2FA out of their account. It is
pinned in both directions:

- **Python -> Go**, via golden vectors in `internal/authcrypto/testdata/`
  emitted by `generate.py` from the Python implementation. Covers hashes Go must
  verify, tokens Go must decode, the exact expiry boundary (`exp < now`), and
  malformed input that must fail closed.
- **Go -> Python**, via `crosscheck_test.go`, which mints a token and a hash in
  Go and shells out to the live Python code to confirm it accepts them. Skips
  where `python3` or the backend package is unavailable, so a Go-only checkout
  stays green.

`EncodeToken` is byte-identical to Python's output, not merely compatible. That
depends on two things worth knowing before editing `Claims`: the struct field
order must match Python's dict insertion order (`sub, username, role, iat, exp,
client_type, jti`), and the JWT header is a fixed string rather than a
marshalled map, because Go randomises map iteration order.

`fernet.go` is the other half of the same problem. Python stores TOTP secrets
in `users.totp_secret_encrypted` with `cryptography.fernet.Fernet`, so a Go
login for a user with 2FA enrolled has to open that ciphertext or the account
is unreachable from this stack. Fernet is a small, fully specified format —
AES-128-CBC plus HMAC-SHA256 over the whole token — so it is reproduced from
`crypto/*` rather than taken as a dependency, and it decrypts existing rows in
place: no re-enrolment, no data migration. Its errors are deliberately coarse.
Nothing may branch on *why* a stored secret failed to open; the only safe
answer is to refuse.

Regenerate the vectors after any change to the Python auth primitives:

    python3 go/internal/authcrypto/testdata/generate.py \
      > go/internal/authcrypto/testdata/vectors.json

Salts, `jti` and timestamps are random, so a regenerated file always differs.
Review by running the tests, not by diffing.

## Running it

    docker build -t hidevideo-go-api go/          # tests run inside the build
    docker run --rm -p 8080:8080 --env-file ... hidevideo-go-api

The image is distroless/nonroot and around 20 MB: no Python, no CUDA, no model
weights. Tests run during the build, so a failing commit cannot produce a
deployable artifact. That guarantee is real only as of this session — the
`go test` line had been piped into `tail`, and a shell pipeline exits with the
status of its last command, so a failing suite was masked and the build carried
on producing an image. CI now runs the suite too (`go-tests` in
`.github/workflows/ci.yml`, alongside `gofmt` and `go vet`), because a gate
that lives only inside a Docker build is a gate nobody sees fail.

`DATABASE_URL` accepts Python's SQLAlchemy spelling
(`postgresql+psycopg://…`) and normalises it, because both stacks read the same
variable during the cutover and pgx cannot parse the driver suffix. Keeping one
variable avoids two that must never drift apart.

## Worker callbacks

`engine/beam_app.py` holds no database credentials, so it reports state over
HTTP to these endpoints, authenticated by `HIDEVIDEO_INTERNAL_API_TOKEN`:

    POST /internal/jobs/{id}/progress      {worker_id, percent, stage}
    POST /internal/jobs/{id}/complete      {worker_id, object_key, byte_size, checksum, payload}
    POST /internal/jobs/{id}/fail          {worker_id, error}
    POST /internal/uploads/{id}/validated  {worker_id, byte_size, checksum, media_facts}
    POST /internal/uploads/{id}/rejected   {worker_id, reason}

The first three are the job's lifecycle; the last two are `validate_upload`'s
verdict on an assembled upload, which is the only thing that moves it out of
`uploaded_unverified` and makes it usable by `/api/process`. They are private
to the worker platform and must never be published through the edge. With no
token configured they refuse every request rather than allowing an
unauthenticated write path into job state.

Retries are expected — Beam retries tasks — so a callback for an
already-finished job answers `200 {"applied": false}` rather than an error the
worker would keep retrying. `applied: false` means "recognised and ignored".

Everything here targets Alembic revision `0009`, which added the `queued` state
and the dispatch columns `external_task_id`, `dispatched_at` and `pool`. A job
runs `pending -> queued -> processing -> completed|failed`. `pending` means
admitted and quota-checked but not yet handed to anyone; `MarkDispatched` moves
it to `queued` and stamps the task id and `dispatched_at`; the first progress
callback promotes it to `processing` and stamps `started_at`, which is the Beam
equivalent of the lease claim the Postgres-polling worker used to perform.
Transitions are guarded on the current state rather than on a lease — a Beam
worker holds none — and nothing may move a job out of a terminal state. The
task id is allowed to be empty: an accepted task with no id is still accepted,
and the sweep works off `dispatched_at`, which is always set.

The gaps between those states are what `internal/reconciler` sweeps, on its own
timeout per state because they mean different things: a `pending` job with no
`dispatched_at` never reached the platform, a `queued` one is waiting on a
container that should have started in seconds, and a `processing` one has a
worker that went quiet mid-job. A stalled job is re-dispatched with its attempt
count bumped, and failed once the attempts run out; an upload whose verdict
never arrived is re-sent for validation. Only one instance sweeps at a time,
under an advisory lock, or two of them would dispatch the same job twice.

## Behaviour notes

- **Startup with an unreachable database.** The process boots, logs a warning,
  and serves maintenance (503 with `Retry-After`) on everything except
  `/health/live` and `/health/ready`, then starts serving as soon as the
  database returns — no restart needed. Matches the Python app rather than
  failing the deploy over a transient blip. Verified by pausing the database
  container: a fresh server still boots, and recovers on its own once it is
  unpaused.
- **Readiness is cached for 5s** (`MaintenanceController.cache_seconds` in
  Python), so a slow database cannot be turned into a per-request pile-up.
- **`direct_r2_upload` / `desktop_pairing`** in `/health/ready` report this
  process's own state, not the deployment's, which is what `routes_health.py`
  does too. `direct_r2_upload` is true whenever the multipart routes are
  actually mounted — that is, `HIDEVIDEO_DIRECT_R2_UPLOAD` is on *and* the
  `R2_*` configuration is complete — so it reads true in the normal
  deployment; a set flag with a half-configured bucket reads false rather than
  advertising a surface that would fail. `desktop_pairing` reads the same way:
  true when the routes are actually mounted, which needs
  `HIDEVIDEO_DESKTOP_PAIRING` on and a store behind them. It was a hardcoded
  false while pairing was FastAPI's, and stayed one for a slice after it was
  not — a literal cannot report anything, which is why both of these are read
  off the mounted surface.
