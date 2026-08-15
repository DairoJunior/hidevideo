# PostgreSQL and Supabase Persistence Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace JSON/in-memory identity and upload lookup with mandatory PostgreSQL persistence that runs against local PostgreSQL and Supabase without exposing database credentials to the browser.

**Architecture:** SQLAlchemy 2.0 and psycopg provide pooled synchronous database access behind focused repositories. Alembic owns a private `hidevideo` schema and migration history. Runtime fails closed into the approved maintenance response; legacy users are imported only by an explicit one-time command that checks the database before opening `users.json`.

**Tech Stack:** Python 3.9, FastAPI, SQLAlchemy 2.0, psycopg 3, Alembic, PostgreSQL 16, Supabase Database, Docker Compose, unittest.

**Spec:** `docs/superpowers/specs/2026-08-13-postgresql-persistence-container-architecture-design.md`

## Global Constraints

- Local PostgreSQL and Supabase are separate databases with identical Alembic revisions.
- Supabase Database only; do not add Supabase Auth, Storage, Realtime, browser SDKs, publishable keys, or service-role keys.
- Runtime requires PostgreSQL and never falls back to JSON or process memory.
- Application tables live in private schema `hidevideo`, outside the Supabase Data API.
- Runtime and migration connection strings are separate server-side secrets and require TLS on Supabase.
- The normal server never opens `users.json`; only the explicit legacy-import command may read it.
- Media remains on disk/volumes; PostgreSQL stores metadata and relative paths only.
- Existing authentication cookies, PBKDF2 hashes, authorization, TOTP behavior, upload streaming, and IDOR protections must remain compatible.
- Use full UUID values for new database records.
- Do not stage the unrelated deletion of `docs/HV4_Relatorio_Tecnico.pdf` or `.superpowers/` files.

---

### Task 1: Database Settings, Engine, and Health Contract

**Files:**
- Modify: `backend/requirements.txt`
- Modify: `requirements.txt`
- Create: `backend/persistence/__init__.py`
- Create: `backend/persistence/settings.py`
- Create: `backend/persistence/database.py`
- Create: `tests/test_database_settings.py`
- Create: `tests/test_database_health.py`

**Interfaces:**
- Produces: `DatabaseSettings.from_env() -> DatabaseSettings`
- Produces: `Database.get_session() -> ContextManager[Session]`
- Produces: `Database.check_ready() -> DatabaseReadiness`
- Produces: `get_database() -> Database`

- [ ] **Step 1: Write failing settings tests**

```python
def test_runtime_database_url_is_required(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with self.assertRaisesRegex(RuntimeError, "DATABASE_URL"):
        DatabaseSettings.from_env()

def test_migration_url_is_separate(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://app:pw@db/app")
    monkeypatch.setenv("MIGRATION_DATABASE_URL", "postgresql+psycopg://migrate:pw@db/app")
    settings = DatabaseSettings.from_env()
    self.assertNotEqual(settings.database_url, settings.migration_database_url)
```

- [ ] **Step 2: Run the settings tests and verify RED**

Run: `PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc venv/bin/python -m unittest tests.test_database_settings`

Expected: import failure because `backend.persistence.settings` does not exist.

- [ ] **Step 3: Add pinned database dependencies**

Add identical pins to both requirements files:

```text
SQLAlchemy==2.0.43
psycopg[binary]==3.2.9
psycopg-pool==3.2.6
alembic==1.16.4
cryptography==45.0.6
```

- [ ] **Step 4: Implement immutable settings and database readiness**

`DatabaseSettings` must read `DATABASE_URL`, optional `MIGRATION_DATABASE_URL`, pool size default `5`, overflow default `2`, timeout default `10`, and expected schema `hidevideo`. Reject missing runtime URL. `Database.check_ready()` must execute `select 1` and verify that `alembic_version` exists and matches the packaged Alembic head; return a value object instead of throwing to HTTP callers.

- [ ] **Step 5: Write and run readiness tests with a fake SQLAlchemy connection**

Cover reachable/current, unreachable, and revision-mismatch results. Run:

`PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc venv/bin/python -m unittest tests.test_database_settings tests.test_database_health`

Expected: PASS.

- [ ] **Step 6: Commit Task 1**

```bash
git add backend/requirements.txt requirements.txt backend/persistence tests/test_database_settings.py tests/test_database_health.py
git commit -m "feat: add mandatory database foundation"
```

### Task 2: Alembic Baseline and Private Schema

**Files:**
- Create: `alembic.ini`
- Create: `backend/persistence/migrations/env.py`
- Create: `backend/persistence/migrations/script.py.mako`
- Create: `backend/persistence/migrations/versions/0001_persistence_baseline.py`
- Create: `backend/persistence/models.py`
- Create: `tests/test_migration_contract.py`

**Interfaces:**
- Produces tables: `hidevideo.users`, `user_module_permissions`, `sessions`, `login_attempts`, `uploads`, `jobs`, `job_events`, `job_results`, `schema_imports`
- Consumes: `MIGRATION_DATABASE_URL` from Task 1

- [ ] **Step 1: Write a failing migration contract test**

The test imports the revision module and asserts revision `0001`, down revision `None`, schema name `hidevideo`, UUID primary keys, foreign keys, JSONB columns with schema-version checks, and indexes for queue state, ownership, and expiry.

- [ ] **Step 2: Verify RED**

Run: `PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc venv/bin/python -m unittest tests.test_migration_contract`

Expected: import failure because migration `0001` does not exist.

- [ ] **Step 3: Define SQLAlchemy metadata**

Create explicit tables in schema `hidevideo`. Use PostgreSQL UUID, JSONB, timezone-aware timestamps, `bigint` event identifiers, named constraints, and lowercase text lifecycle states constrained to the values approved in the spec. Do not create objects in `public` except Alembic's own version table if required by configuration.

- [ ] **Step 4: Implement baseline upgrade/downgrade**

`upgrade()` creates schema, tables, constraints, and partial indexes. It revokes schema/table privileges from `PUBLIC`, `anon`, and `authenticated`; grants no Data API access. `downgrade()` drops tables in dependency order and then drops the private schema.

- [ ] **Step 5: Validate SQL offline and on PostgreSQL 16**

Run:

```bash
MIGRATION_DATABASE_URL="$LOCAL_MIGRATION_DATABASE_URL" venv/bin/alembic upgrade head
MIGRATION_DATABASE_URL="$LOCAL_MIGRATION_DATABASE_URL" venv/bin/alembic current
MIGRATION_DATABASE_URL="$LOCAL_MIGRATION_DATABASE_URL" venv/bin/alembic downgrade base
MIGRATION_DATABASE_URL="$LOCAL_MIGRATION_DATABASE_URL" venv/bin/alembic upgrade head
```

Expected: current revision `0001`; downgrade and second upgrade succeed.

- [ ] **Step 6: Commit Task 2**

```bash
git add alembic.ini backend/persistence/migrations backend/persistence/models.py tests/test_migration_contract.py
git commit -m "feat: add PostgreSQL persistence schema"
```

### Task 3: PostgreSQL Users, Permissions, Sessions, and Lockouts

**Files:**
- Replace: `backend/auth/postgres_user_repository.py`
- Modify: `backend/auth/dependencies.py`
- Create: `backend/auth/postgres_session_repository.py`
- Create: `backend/auth/postgres_login_attempt_repository.py`
- Modify: `backend/auth/security.py`
- Modify: `backend/auth/token_denylist.py`
- Modify: `backend/auth/rate_limit.py`
- Create: `tests/test_postgres_auth_repositories.py`
- Create: `tests/test_auth_has_no_json_fallback.py`

**Interfaces:**
- `PostgresUserRepository(database: Database)` implements `UserRepository`
- `SessionRepository.revoke(jti: str, user_id: str, expires_at: datetime) -> None`
- `SessionRepository.is_revoked(jti: str) -> bool`
- `LoginAttemptRepository.is_locked(username: str, ip: str) -> float`
- `record_failure(...)` and `record_success(...)`

- [ ] **Step 1: Write failing repository contract tests**

Cover case-insensitive username uniqueness, CRUD, permission replacement, TOTP fields, revocation across repository instances, and lockout across repository instances. Use transaction rollback per test against PostgreSQL 16.

- [ ] **Step 2: Write the no-fallback regression test**

Patch `pathlib.Path.open`, `read_text`, and `read_bytes` to raise when the filename is `users.json`; call repository construction, `ensure_initial_admin`, login, `/me`, and user listing. These operations must use PostgreSQL without touching JSON.

- [ ] **Step 3: Verify RED**

Run: `PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc TEST_DATABASE_URL="$LOCAL_TEST_DATABASE_URL" venv/bin/python -m unittest tests.test_postgres_auth_repositories tests.test_auth_has_no_json_fallback`

Expected: failure because the Postgres repository is a stub and dependencies select JSON.

- [ ] **Step 4: Implement repositories with short transactions**

Map rows to the existing `User` dataclass. Replace permission rows transactionally. Convert database integrity violations into existing `ValueError` behavior. Persist token revocations and lockout windows. Never keep a transaction open during password hashing or TOTP verification.

- [ ] **Step 5: Remove JSON runtime selection**

`get_user_repository()` must always construct `PostgresUserRepository(get_database())`. Remove imports and commented fallback branches for `FileUserRepository`. `token_denylist` and `rate_limit` become thin adapters over their PostgreSQL repositories.

- [ ] **Step 6: Run focused and existing auth tests**

Run: `PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc TEST_DATABASE_URL="$LOCAL_TEST_DATABASE_URL" venv/bin/python -m unittest tests.test_postgres_auth_repositories tests.test_auth_has_no_json_fallback`

Expected: PASS.

- [ ] **Step 7: Commit Task 3**

```bash
git add backend/auth tests/test_postgres_auth_repositories.py tests/test_auth_has_no_json_fallback.py
git commit -m "feat: persist authentication in PostgreSQL"
```

### Task 4: Strict One-Time Legacy User Import

**Files:**
- Create: `backend/persistence/import_legacy_users.py`
- Create: `tests/test_legacy_user_import.py`
- Modify: `.gitignore`

**Interfaces:**
- Produces CLI: `python -m backend.persistence.import_legacy_users --source PATH`
- Produces import key: `legacy-users-json-v1`

- [ ] **Step 1: Write failing importer tests**

Cover preservation of UUID, username, password hash, role, active state, permissions, and TOTP; transaction rollback on malformed input; idempotence; backup rename after commit; and completed-import guard.

- [ ] **Step 2: Prove the guard runs before file access**

Insert completed `schema_imports` row, pass a source object whose `open`, `read_text`, and `read_bytes` all raise `AssertionError`, execute importer, and assert it exits with “already imported” without triggering those methods.

- [ ] **Step 3: Verify RED**

Run: `PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc TEST_DATABASE_URL="$LOCAL_TEST_DATABASE_URL" venv/bin/python -m unittest tests.test_legacy_user_import`

Expected: import failure because the command does not exist.

- [ ] **Step 4: Implement transactional importer**

Check `schema_imports` by stable name before opening the source. Validate every record, encrypt TOTP secrets with `TOTP_ENCRYPTION_KEY`, insert users/permissions, record checksum/count, commit, verify counts, then rename to `users.imported.backup.json`. On failure, rollback and leave the source unchanged.

- [ ] **Step 5: Run importer tests twice**

Run the test command twice. Expected: PASS both times; no dependence on previous filesystem state.

- [ ] **Step 6: Commit Task 4**

```bash
git add backend/persistence/import_legacy_users.py tests/test_legacy_user_import.py .gitignore
git commit -m "feat: add guarded legacy user import"
```

### Task 5: Persistent Upload Catalog Without Buffering Media

**Files:**
- Create: `backend/storage/upload_repository.py`
- Modify: `backend/storage/file_store.py`
- Modify: `backend/api/routes_upload.py`
- Modify: `backend/api/routes_export.py`
- Create: `tests/test_postgres_upload_repository.py`
- Modify: `tests/test_streaming_upload.py`

**Interfaces:**
- `UploadRepository.create_pending(...) -> UploadRecord`
- `mark_available(upload_id, relative_path, size, checksum, media_facts) -> UploadRecord`
- `get_owned(upload_id, owner_id, is_admin=False) -> Optional[UploadRecord]`
- `replace_content(...)`, `mark_deleted(...)`, `mark_missing(...)`, `total_available_bytes()`

- [ ] **Step 1: Write failing persistence and restart tests**

Create an upload with repository instance A, construct instance B, and prove B resolves ownership/path. Verify state transitions and storage totals. Verify disk paths are relative and path traversal is rejected.

- [ ] **Step 2: Extend streaming tests**

Assert a 500 MB logical chunk stream never calls `UploadFile.read()` without the one-megabyte size and never constructs a complete-content byte string. On invalid signature or media probe failure, the database record becomes deleted and the file is removed.

- [ ] **Step 3: Verify RED**

Run: `PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc TEST_DATABASE_URL="$LOCAL_TEST_DATABASE_URL" venv/bin/python -m unittest tests.test_postgres_upload_repository tests.test_streaming_upload`

- [ ] **Step 4: Implement repository-backed FileStore**

Keep disk streaming in `FileStore`; delegate identity, ownership, size, relative path, state, and media facts to `UploadRepository`. Generate full UUIDs. Resolve all paths beneath the configured upload root and reject escapes.

- [ ] **Step 5: Run upload, authorization, and export tests**

Expected: records survive repository reconstruction; existing route contracts remain compatible.

- [ ] **Step 6: Commit Task 5**

```bash
git add backend/storage backend/api/routes_upload.py backend/api/routes_export.py tests/test_postgres_upload_repository.py tests/test_streaming_upload.py
git commit -m "feat: persist upload catalog in PostgreSQL"
```

### Task 6: Maintenance Mode and Health Endpoints

**Files:**
- Create: `backend/api/routes_health.py`
- Create: `backend/persistence/maintenance.py`
- Create: `frontend/maintenance.html`
- Modify: `backend/main.py`
- Create: `tests/test_database_maintenance.py`

**Interfaces:**
- `/health/live` always returns process liveness
- `/health/ready` returns 200 only for reachable/current database
- Operational pages/APIs return maintenance page or HTTP 503 when not ready

- [ ] **Step 1: Write failing HTTP tests**

Test ready database, unavailable database, revision mismatch, static maintenance page, exact Portuguese copy, API JSON 503, and recovery without restart.

- [ ] **Step 2: Verify RED**

Run: `PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc venv/bin/python -m unittest tests.test_database_maintenance`

- [ ] **Step 3: Implement readiness cache and middleware**

Cache readiness for at most five seconds. Always allow `/health/live`, `/health/ready`, static maintenance assets, and internal docs only when configured. Return: `Estamos em manutenção de segurança. Tente novamente em alguns minutos.` Do not initialize fallback repositories.

- [ ] **Step 4: Verify recovery**

The test changes readiness from unavailable to ready, advances beyond cache TTL, and confirms login becomes available without process restart.

- [ ] **Step 5: Commit Task 6**

```bash
git add backend/api/routes_health.py backend/persistence/maintenance.py backend/main.py frontend/maintenance.html tests/test_database_maintenance.py
git commit -m "feat: add database maintenance mode"
```

### Task 7: Local/Supabase Container and Environment Foundation

**Files:**
- Create: `compose.yaml`
- Create: `compose.dev.yaml`
- Create: `compose.web.yaml`
- Create: `docker/Dockerfile.dependencies`
- Create: `docker/Dockerfile.app`
- Create: `docker/entrypoint-migrate.sh`
- Create: `Makefile`
- Modify: `.env.example`
- Modify: `.dockerignore`
- Create: `docs/deployment/SUPABASE_SETUP.md`
- Create: `tests/test_compose_contract.py`

**Interfaces:**
- `make dev`, `make migrate`, `make test`, `make logs`, `make down`
- Local profile includes `db`; web/Supabase profile omits it

- [ ] **Step 1: Write failing Compose contract tests**

Parse merged Compose output and assert: local has PostgreSQL 16 healthcheck; web has no db service; no service publishes 5432; source bind mounts exist only in dev; web has no reload; web/worker/migrate share the app image; secrets are environment references, not literals.

- [ ] **Step 2: Verify RED**

Run: `PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc venv/bin/python -m unittest tests.test_compose_contract`

- [ ] **Step 3: Build dependency and application layers**

Dependencies image installs system libraries and pinned Python packages. Application image copies source only. Development bind-mounts `backend` and `frontend`; dependency changes rebuild the dependency layer, while source edits reload without reinstall.

- [ ] **Step 4: Define local and web Compose variants**

Local uses internal PostgreSQL and named volumes. Web uses `DATABASE_URL` and `MIGRATION_DATABASE_URL` supplied on GPU Brasil, publishes only application port `8000` to loopback for the reverse proxy, and never maps 5432.

- [ ] **Step 5: Document Supabase dashboard setup**

Document: create project; obtain Supavisor session string from Connect; create separate runtime role in private schema; enable SSL enforcement; configure Network Restrictions only after GPU egress IP is stable; store secrets only on GPU; run Alembic with migration credentials; run a `select 1` readiness check. Do not document copying secrets into chat or frontend files.

- [ ] **Step 6: Validate local containers**

Run:

```bash
docker compose -f compose.yaml -f compose.dev.yaml config
docker compose -f compose.yaml -f compose.dev.yaml up -d db
make migrate
make test
```

Expected: configuration valid, PostgreSQL healthy, migrations at head, all tests pass.

- [ ] **Step 7: Commit Task 7**

```bash
git add compose.yaml compose.dev.yaml compose.web.yaml docker Makefile .env.example .dockerignore docs/deployment/SUPABASE_SETUP.md tests/test_compose_contract.py
git commit -m "build: add local and Supabase container profiles"
```

### Task 8: Foundation Verification Gate

**Files:**
- Modify only files required by failures found in this gate

**Interfaces:**
- Produces a deployable persistence foundation for the queue/history plan

- [ ] **Step 1: Run the complete Python and JavaScript suites**

```bash
PYTHONPYCACHEPREFIX=/tmp/hidevideo-pyc TEST_DATABASE_URL="$LOCAL_TEST_DATABASE_URL" venv/bin/python -m unittest discover -s tests -p 'test_*.py'
for test_file in tests/test_*frontend.js; do node "$test_file" || exit 1; done
```

- [ ] **Step 2: Test migration history from an empty database**

Create an empty temporary PostgreSQL database, run `alembic upgrade head`, assert `alembic current`, run supported downgrade to base, and upgrade again.

- [ ] **Step 3: Test the actual legacy user import once**

Copy the current JSON to a temporary path, import into the local test database, authenticate with the preserved password hash, rerun import, and verify the second run does not open the temporary JSON.

- [ ] **Step 4: Inspect client assets for secrets**

Run:

```bash
rg -n 'postgres(ql)?://|service_role|SUPABASE|DATABASE_URL|MIGRATION_DATABASE_URL' frontend
```

Expected: no matches containing credentials or privileged key names.

- [ ] **Step 5: Run dependency and security checks**

Run `pip check`, `git diff --check`, inspect `docker compose ... config` for secret interpolation, and confirm no published 5432 port.

- [ ] **Step 6: Commit gate fixes if any**

```bash
git add <only-files-fixed-by-the-gate>
git commit -m "test: verify PostgreSQL persistence foundation"
```

## Follow-On Plans

After this foundation is green, write and execute:

1. `2026-08-13-durable-job-queue-history-retention.md` — PostgreSQL job manager, event timeline, result persistence, worker claim/lease, restart interruption, retry-from-zero, 24-hour janitor.
2. `2026-08-13-gpu-brasil-hidevideo-production-deployment.md` — NVIDIA runtime, reverse proxy, firewall, SSH hardening, Supabase network restriction, DNS for `hidevideo.pro`, Let's Encrypt, backups, smoke tests, rollback.
