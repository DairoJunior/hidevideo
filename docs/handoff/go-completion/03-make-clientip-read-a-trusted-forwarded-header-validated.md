# make clientIP read a trusted forwarded header, validated against the proxy's ranges

- **Group:** `go-completion` (workflow run `wf_ca2e781d-294`)
- **Agent id:** `a487f53b15b845490`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 63
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_ca2e781d-294/agent-a487f53b15b845490.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `internal/httpapi/session_test.go`
- `internal/config/config_test.go`

## Verification it actually ran

```
cd /Users/user/hidevideo/go && gofmt -l . && go build ./... && go vet ./... && echo BUILD-OK
cd /Users/user/hidevideo/go && cat > internal/httpapi/session_test.go <<'EOF'
cd /Users/user/hidevideo/go && cat >> internal/config/config_test.go <<'EOF'
cd /Users/user/hidevideo/go && gofmt -l . && echo "gofmt: clean" && go build ./... && echo "build: ok" && go vet ./... && echo "vet: ok" && go test ./... 2>&1 | tail -35
cd /Users/user/hidevideo/go && go test ./internal/httpapi/ ./internal/config/ -count=1 -run 'ClientIP|Lockout|TrustedProx|DirectPeer' -v 2>&1 | grep -E "^(=== RUN|--- (PASS|FAIL)|ok|FAIL|PASS)" | head -45
```

## What it returned

```json
{
  "summary": "`clientIP` is now a method on `*Server` that reads a forwarded header only when the direct peer sits inside a configured set of trusted CIDR ranges, and ignores it entirely otherwise.\n\nThree decisions shaped it:\n\n1. **Config: `HIDEVIDEO_TRUSTED_PROXIES`, empty by default, fatal on a typo.** Parsed into `[]netip.Prefix` in `config.load` via `trustedProxies`/`parseTrustedRange`. Empty means \"trust nothing, use RemoteAddr\" \u2014 byte-identical to the old behaviour, so nobody's lockout keys move on upgrade. A malformed entry aborts the boot, because a dropped range does not announce itself: the app keeps serving with the protection silently off. Bare addresses are accepted as single hosts (`10.0.0.7` \u2192 `/32`), prefixes are `Masked()` so `10.1.2.3/8` means the network described, and a mapped spelling is unmapped so it matches the form the peer is reduced to.\n\n2. **CF-Connecting-IP over X-Forwarded-For, rightmost non-proxy entry when using XFF.** Cloudflare *sets* CF-Connecting-IP but only *appends* to XFF, so XFF still carries whatever chain the client invented; when the edge's own header is present there is no list to reason about. For XFF, the walk goes right-to-left stepping over known proxies (each hop appends the address it accepted the connection from, so the leftmost is the client's invention). It stops at the first unreadable hop, since everything left of the garbage was written by whoever wrote the garbage. `X-Real-IP` is deliberately not read \u2014 it restates the rightmost XFF entry and would be a third spelling to keep in agreement.\n\n3. **Forwarded addresses are canonicalised through `net/netip`; the direct peer is not.** A port is tolerated (some proxies append one, and rejecting the hop would collapse every caller onto the edge's address), IPv4-mapped forms are unmapped, zones stripped \u2014 otherwise a client gets one lockout bucket per spelling of its own address. The peer stays verbatim because Python derives the same key from the same socket and both stacks read the same `login_attempts` rows. Every failure path falls back to the peer; never empty, never unparseable-but-header-derived.\n\nNothing else in the tree needed to be made consistent, and go/README.md says why: the login lockout is the only address-keyed thing. `internal/authstore` just truncates the key to `client_key`'s 128 chars; the desktop pairing flow authenticates a code, a PKCE verifier and an Ed25519 signature rather than an address (a native client's address is not stable enough to be a credential); the logs carry usernames and job ids, not callers. `deploy/local-edge/proxy.inc` already sends `X-Forwarded-For` as `$proxy_add_x_forwarded_for`, which is exactly the append semantics the right-to-left walk assumes.\n\nNo migration, no schema change, no Python change.",
  "files": [
    "/Users/user/hidevideo/go/internal/httpapi/session.go",
    "/Users/user/hidevideo/go/internal/httpapi/session_test.go",
    "/Users/user/hidevideo/go/internal/httpapi/auth.go",
    "/Users/user/hidevideo/go/internal/httpapi/auth_test.go",
    "/Users/user/hidevideo/go/internal/config/config.go",
    "/Users/user/hidevideo/go/internal/config/config_test.go",
    "/Users/user/hidevideo/.env.example",
    "/Users/user/hidevideo/go/README.md"
  ],
  "verification": "From /Users/user/hidevideo/go, all four gates run and clean:\n- `gofmt -l .` \u2014 prints nothing\n- `go build ./...` \u2014 ok\n- `go vet ./...` \u2014 ok\n- `go test ./...` \u2014 every package ok, no failures\n\nVerbose run of the new tests (`go test ./internal/httpapi/ ./internal/config/ -count=1 -run 'ClientIP|Lockout|TrustedProx|DirectPeer' -v`): all pass. 15 subtests under TestClientIPBelievesAForwardedHeaderOnlyFromAConfiguredProxy (untrusted peer with a spoofed header both with and without ranges configured; CF-Connecting-IP winning over a chain; rightmost-vs-leftmost; a client's own XFF header field appended to by the proxy; a chain naming a second trusted proxy; an all-trusted chain falling back to the peer; a trusted peer with no header; an unreadable last hop; a malformed CF-Connecting-IP not falling through to XFF; IPv6 client behind an IPv6 edge; a hop carrying a source port; a re-spelled IPv6 address collapsing to one bucket; an IPv4 proxy seen as ::ffff: through a dual-stack listener; an unparseable RemoteAddr). Plus two end-to-end tests through the login handler asserting the address the limiter is actually asked about, and three config tests (empty by default, malformed range refuses to boot over 7 bad spellings, bare address / host-bit normalisation).\n\nNo Python was added or changed, so pytest was not run.\n\nOne thing worth flagging: `git diff --stat` shows uncommitted changes in files I never opened (engine/beam_app.py, webapp/*, go/internal/admin/admin.go, go/cmd/hidevideo-api/main.go, go/internal/httpapi/server.go, README.md at the repo root, tests/test_beam_app.py). The tree was clean when I started, so something else is editing it concurrently. My gate runs above were against the tree in that state and were green; the eight files listed are the only ones I touched.",
  "open": [
    "docs/plans/rebuild-spa-go-beam.md still lists this as a known gap in two places (around lines 1296-1305: 'clientIP reads RemoteAddr and ignores X-Forwarded-For ... belongs there before launch'). I left it alone because the task named a specific file set and that document was not in it; it now reads as stale and wants a 'docs: record' pass.",
    "Nothing sets HIDEVIDEO_TRUSTED_PROXIES anywhere yet \u2014 not in deploy/local-edge, docker-compose.yml, or any Fly configuration. The feature is inert until an operator supplies Cloudflare's published ranges (or the local edge's container address), which is the intended default but does mean the production lockout key is still collapsed onto the edge's address until that variable is set.",
    "No test exercises the loader and the handler together (i.e. that a HIDEVIDEO_TRUSTED_PROXIES string parses into ranges the running server then honours). The two halves are covered separately: config tests over the parsing, httpapi tests over the decision with prefixes built in the test.",
    "The Python app is untouched, so while both stacks serve logins a request that Python answers still keys on Cloudflare's address even where Go would key on the caller. That is the pre-existing parity noted in the plan, not a regression, but the two stacks now disagree once a range is configured."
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


TASK: make clientIP read a trusted forwarded header, validated against the proxy's ranges.

Read first:
  go/internal/httpapi/session.go   - clientIP and the comment above it, which states the
                                     problem and says the fix belongs here
  go/internal/httpapi/auth.go      - line ~102, the login lockout keyed on it
  go/internal/authstore/           - the attempts store, to see what the key is used for
  go/internal/config/config.go     - how configuration is loaded and validated

The problem, stated in the existing comment and in docs/plans/rebuild-spa-go-beam.md: reading
RemoteAddr is correct today because nothing trustworthy sits in front, and trusting a
client-settable X-Forwarded-For would let an attacker rotate their own lockout key on every
attempt. But behind Cloudflare and Fly every caller shares the proxy's address, which collapses
the per-IP half of the login-lockout key - one attacker locks out the whole internet, or
nobody. Both failures are bad.

Build the middle option: a forwarded header is trusted ONLY when the direct peer is inside a
configured set of trusted CIDR ranges, and otherwise ignored entirely.

- Configuration: a list of trusted proxy CIDRs. Empty by default, and empty must mean "trust
  nothing, use RemoteAddr" - the current behaviour - so an existing deployment does not change
  under anyone's feet. Validate the CIDRs at load time and refuse to boot on a malformed one:
  a typo here silently disables the protection, which is the worst way to find out.
- Prefer Cloudflare's CF-Connecting-IP over X-Forwarded-For when both are present and the peer
  is trusted, and explain why in a comment. If you use X-Forwarded-For, take the RIGHTMOST
  entry that is not itself a trusted proxy, not the leftmost - the leftmost is the one the
  client wrote.
- Never return an unparseable or empty address; fall back to RemoteAddr.

Also read whether anything else in the codebase keys on an address (rate limits, logs, the
desktop pairing flow) and make them consistent, or say why they should not be.

Document the new setting in .env.example, in the same Portuguese-commented style as the
entries already there, and in go/README.md wherever configuration is described.

Tests: table tests over the decision - untrusted peer with a spoofed header, trusted peer with
a chain, trusted peer with no header, malformed header, IPv6, a header naming another trusted
proxy. Name each case for the attack or the outage it prevents.
````
