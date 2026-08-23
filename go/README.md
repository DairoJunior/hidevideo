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
