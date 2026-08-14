# Secure Desktop Pairing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Authenticate HideVideo Desktop through the official web login with a fresh, single-use, replay-resistant and device-bound authorization ceremony on every login.

**Architecture:** FastAPI stores short-lived authorization transactions and revocable rotating desktop sessions in PostgreSQL. The desktop opens the system browser, receives only an opaque authorization code on a random loopback port, proves PKCE S256 and Ed25519 private-key possession over HTTPS, then stores only the rotating refresh credential in the OS credential vault. The embedded local service uses an independent per-launch loopback token and never receives the web password or browser cookie.

**Tech Stack:** FastAPI, SQLAlchemy/PostgreSQL, Alembic, `cryptography` Ed25519, Python `secrets`/`hashlib`, Keychain/Windows Credential Manager adapters, unittest.

**Spec:** `docs/superpowers/specs/2026-08-14-hidevideo-hybrid-local-cloud-design.md`

## Global Constraints

- Authorization codes expire in at most 60 seconds and are atomically single-use.
- PKCE accepts only S256 and uses at least 256 bits of randomness.
- Callbacks accept only exact `http://127.0.0.1:<ephemeral-port>/callback` or `http://[::1]:<ephemeral-port>/callback` URIs.
- Every exchange and refresh is bound to an Ed25519 proof-of-possession key generated for that desktop login.
- Refresh credentials rotate on every use; reuse revokes the whole credential family.
- Access tokens remain memory-only; refresh credentials use Keychain or Windows Credential Manager.
- Passwords, TOTP secrets, cookies, authorization codes, verifiers, private keys and tokens are never logged.
- No static secret is shared between web and desktop.

---

### Task 1: Persist authorization transactions and desktop sessions

**Files:**
- Create: `backend/persistence/migrations/versions/0005_desktop_pairing.py`
- Modify: `backend/persistence/models.py`
- Create: `backend/auth/desktop_session_repository.py`
- Test: `tests/test_desktop_pairing_repository.py`

**Interfaces:**
- Consumes: `Database.get_session()` and PostgreSQL schema `hidevideo`.
- Produces: `DesktopSessionRepository.create_authorization(...)`, `consume_authorization(...)`, `create_session(...)`, `rotate_refresh(...)`, `revoke_session(...)`, and `list_user_sessions(...)`.

- [x] **Step 1: Write failing schema and repository tests**

Assert that model metadata contains `desktop_authorizations` and `desktop_sessions`; authorization rows store only hashes/challenges/public keys and expiry; consume uses an atomic `UPDATE ... WHERE consumed_at IS NULL AND expires_at > now() RETURNING`; refresh rotation rejects an already-used hash and marks the credential family revoked.

- [x] **Step 2: Run the tests and verify RED**

Run: `../../venv/bin/python -m unittest tests.test_desktop_pairing_repository -v`

- [x] **Step 3: Implement migration, tables, constraints and repository**

Use UUID primary keys, SHA-256 token hashes, timezone-aware timestamps, a unique refresh hash, indexes on expiry/user, and check constraints for `pending/consumed/expired` and `active/revoked` states. Keep raw codes and refresh values outside PostgreSQL.

- [x] **Step 4: Run the tests and verify GREEN**

Run: `../../venv/bin/python -m unittest tests.test_desktop_pairing_repository -v`

- [x] **Step 5: Commit**

```bash
git add backend/persistence/models.py backend/persistence/migrations/versions/0005_desktop_pairing.py backend/auth/desktop_session_repository.py tests/test_desktop_pairing_repository.py
git commit -m "feat: persist secure desktop sessions"
```

### Task 2: Implement PKCE and proof-of-possession protocol

**Files:**
- Create: `backend/auth/desktop_pairing.py`
- Modify: `backend/auth/security.py`
- Test: `tests/test_desktop_pairing_protocol.py`

**Interfaces:**
- Consumes: `DesktopSessionRepository` and authenticated `User`.
- Produces: `DesktopPairingService.authorize(...)`, `challenge(...)`, `exchange(...)`, `refresh(...)`, `revoke(...)`, plus `create_scoped_token(..., client_type="desktop")`.

- [x] **Step 1: Write failing protocol tests**

Cover valid S256 exchange; wrong verifier; wrong state; wrong Ed25519 key/signature; expired, reused and non-loopback codes; exact callback mismatch; refresh rotation; old-refresh reuse family revocation; logout revocation; and token scopes.

- [x] **Step 2: Run the tests and verify RED**

Run: `../../venv/bin/python -m unittest tests.test_desktop_pairing_protocol -v`

- [x] **Step 3: Implement the minimal protocol**

Validate base64url without permissive fallbacks, calculate PKCE with `BASE64URL(SHA256(verifier))`, return a transaction-bound server nonce from `challenge()` without consuming the code, verify Ed25519 signatures over that nonce and a canonical exchange digest, atomically consume only after verification, compare all secrets in constant time, issue 15-minute desktop access tokens, and generate 32-byte authorization/refresh credentials with `secrets.token_urlsafe(32)`.

- [x] **Step 4: Run the tests and verify GREEN**

Run: `../../venv/bin/python -m unittest tests.test_desktop_pairing_protocol -v`

- [x] **Step 5: Commit**

```bash
git add backend/auth/desktop_pairing.py backend/auth/security.py tests/test_desktop_pairing_protocol.py
git commit -m "feat: add replay resistant desktop pairing"
```

### Task 3: Expose web authorization and token endpoints

**Files:**
- Create: `backend/api/routes_desktop_auth.py`
- Modify: `backend/main.py`
- Create: `frontend/desktop-authorize.html`
- Test: `tests/test_desktop_pairing_api.py`

**Interfaces:**
- Consumes: browser cookie authentication and `DesktopPairingService`.
- Produces: `GET/POST /desktop/authorize`, `POST /api/desktop/token/challenge`, `POST /api/desktop/token`, `POST /api/desktop/refresh`, `POST /api/desktop/logout`, and authenticated device-session list/revoke endpoints.

- [x] **Step 1: Write failing API tests**

Assert browser authorization requires the normal authenticated cookie/MFA-completed session, no token appears in redirect URLs, exchange accepts JSON only over the API, origins and callbacks are validated, errors are generic, and responses use `Cache-Control: no-store` and `Referrer-Policy: no-referrer`.

- [x] **Step 2: Run the tests and verify RED**

Run: `../../venv/bin/python -m unittest tests.test_desktop_pairing_api -v`

- [x] **Step 3: Implement routes and confirmation page**

Render the requested app name and callback host without unsafe HTML. Require an explicit user confirmation before issuing the opaque code. Apply rate limits and never include secrets in logs or HTML.

- [x] **Step 4: Run the tests and verify GREEN**

Run: `../../venv/bin/python -m unittest tests.test_desktop_pairing_api -v`

- [x] **Step 5: Commit**

```bash
git add backend/api/routes_desktop_auth.py backend/main.py frontend/desktop-authorize.html tests/test_desktop_pairing_api.py
git commit -m "feat: expose desktop authorization flow"
```

### Task 4: Build the secure desktop client and OS vault adapters

**Files:**
- Create: `desktop/auth_client.py`
- Create: `desktop/credential_store.py`
- Create: `desktop/loopback_callback.py`
- Test: `tests/test_desktop_auth_client.py`

**Interfaces:**
- Consumes: production base URL and Task 3 endpoints.
- Produces: `DesktopAuthClient.login()`, `refresh()`, `logout()`, an in-memory access token, and `CredentialStore` adapters.

- [x] **Step 1: Write failing desktop client tests**

Use fake HTTP/browser/vault adapters to assert random state/verifier/key per login, system-browser use, loopback-only binding, exact state verification, timeout cleanup, no access-token persistence, refresh persistence, rotation and logout deletion.

- [x] **Step 2: Run the tests and verify RED**

Run: `../../venv/bin/python -m unittest tests.test_desktop_auth_client -v`

- [x] **Step 3: Implement client, callback listener and vaults**

Use `webbrowser.open`, `ThreadingHTTPServer` bound to an OS-assigned loopback port, Ed25519 keys held only for the session, macOS `security` and Windows Credential Manager via argument arrays without shells, restrictive subprocess input, and explicit secret zeroization where Python permits.

- [x] **Step 4: Run the tests and verify GREEN**

Run: `../../venv/bin/python -m unittest tests.test_desktop_auth_client -v`

- [x] **Step 5: Commit**

```bash
git add desktop/auth_client.py desktop/credential_store.py desktop/loopback_callback.py tests/test_desktop_auth_client.py
git commit -m "feat: authenticate desktop through system browser"
```

### Task 5: Protect the embedded local service per launch

**Files:**
- Modify: `desktop/server.py`
- Modify: `desktop/launcher.py`
- Create: `backend/auth/loopback_guard.py`
- Test: `tests/test_desktop_loopback_security.py`

**Interfaces:**
- Consumes: authenticated `DesktopAuthClient` and embedded FastAPI app.
- Produces: a random per-launch local bearer token, host/origin guard, and launcher login lifecycle.

- [x] **Step 1: Write failing loopback security tests**

Assert non-loopback clients, foreign Host/Origin, missing token and stale token are rejected; a fresh token works only for the current launch; the token is not put in the page URL, disk or logs.

- [x] **Step 2: Run the tests and verify RED**

Run: `../../venv/bin/python -m unittest tests.test_desktop_loopback_security -v`

- [x] **Step 3: Implement the guard and launcher integration**

Generate 32 random bytes at launch and bind Uvicorn only to `127.0.0.1`. Open a dedicated bootstrap document with no external content; inject the launch secret from native memory using the webview bridge (never a URL), exchange it once for an HttpOnly SameSite=Strict cookie, erase the bootstrap document and native launch secret, then open the application. Destroy remaining access/session keys when the window closes.

- [x] **Step 4: Run the tests and verify GREEN**

Run: `../../venv/bin/python -m unittest tests.test_desktop_loopback_security tests.test_desktop_runtime -v`

- [x] **Step 5: Commit**

```bash
git add desktop/server.py desktop/launcher.py backend/auth/loopback_guard.py tests/test_desktop_loopback_security.py
git commit -m "feat: protect each local desktop launch"
```

### Task 6: Verify the paired release slice

**Files:**
- Modify: `docs/superpowers/plans/2026-08-14-secure-desktop-pairing.md`

**Interfaces:**
- Consumes: Tasks 1-5.
- Produces: a tested, migration-backed, feature-flagged desktop pairing slice.

- [x] **Step 1: Run focused security tests**

```bash
../../venv/bin/python -m unittest tests.test_desktop_pairing_repository tests.test_desktop_pairing_protocol tests.test_desktop_pairing_api tests.test_desktop_auth_client tests.test_desktop_loopback_security -v
```

- [x] **Step 2: Run the complete project suites**

```bash
../../venv/bin/python -m unittest discover -s tests -v
node --test tests/*.js
PYTHONPYCACHEPREFIX=/private/tmp/hidevideo-pycache ../../venv/bin/python -m compileall -q backend desktop
git diff --check
```

- [x] **Step 3: Verify migration and secret hygiene**

Check Alembic head is `0005`, search tracked files for credential patterns, verify no callback/token logging, and confirm the browser cookie never enters desktop storage.

- [x] **Step 4: Keep rollout disabled until production migration and HTTPS smoke pass**

Expose `HIDEVIDEO_DESKTOP_PAIRING=0` by default and enable only after applying migration `0005` and testing the official `https://hidevideo.pro` origin.

- [x] **Step 5: Commit verification metadata**

```bash
git add docs/superpowers/plans/2026-08-14-secure-desktop-pairing.md
git commit -m "docs: verify secure desktop pairing"
```
