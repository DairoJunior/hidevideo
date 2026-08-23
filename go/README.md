# Go control plane

Phase 1 of the rebuild (see `docs/plans/rebuild-spa-go-beam.md`). Replaces the
FastAPI web tier route-group by route-group while the Python app keeps serving
the rest — so both stacks run against the same Postgres and Cloudflare R2
throughout the cutover.

    go test ./...      # no external dependencies; stdlib only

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
deployable artifact.

`DATABASE_URL` accepts Python's SQLAlchemy spelling
(`postgresql+psycopg://…`) and normalises it, because both stacks read the same
variable during the cutover and pgx cannot parse the driver suffix. Keeping one
variable avoids two that must never drift apart.

## Worker callbacks

`engine/beam_app.py` holds no database credentials, so it reports job state
over HTTP to these endpoints, authenticated by `HIDEVIDEO_INTERNAL_API_TOKEN`:

    POST /internal/jobs/{id}/progress   {worker_id, percent, stage}
    POST /internal/jobs/{id}/complete   {worker_id, object_key, byte_size, checksum, payload}
    POST /internal/jobs/{id}/fail       {worker_id, error}

They are private to the worker platform and must never be published through
the edge router. With no token configured they refuse every request rather
than allowing an unauthenticated write path into job state.

Retries are expected — Beam retries tasks — so a callback for an
already-finished job answers `200 {"applied": false}` rather than an error the
worker would keep retrying. `applied: false` means "recognised and ignored".

Everything here targets Alembic revision 0008. There is no `queued` state and
no lease for a Beam worker to hold, so transitions are guarded on the current
state (`pending -> processing -> completed|failed`) and nothing moves a job out
of a terminal state. The first progress callback is what promotes a job to
`processing` and stamps `started_at` — the Beam equivalent of the old lease
claim.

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
  app's own feature state, so they read false until those surfaces are cut
  over. The Python app reports its own flags.
