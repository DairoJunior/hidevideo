# PostgreSQL Persistence and Container Architecture

**Date:** 2026-08-13  
**Status:** Approved design, pending implementation plan

## 1. Objective

Replace process-local and JSON-backed operational state with durable PostgreSQL persistence while preserving the application's disk-streaming media architecture. The local installation uses containerized PostgreSQL; the web test deployment uses Supabase Database from the GPU Brasil application server. The databases remain separate but share the same schema, migrations, repository interfaces, and application behavior.

The design must provide durable users, sessions, uploads, processing history, queue state, results, audit events, retention state, and schema history. Media files and model weights remain outside PostgreSQL in persistent volumes.

## 2. Current State and Problems

The repository already declares PostgreSQL in `docker-compose.yml`, but the application does not use it:

- `PostgresUserRepository` is an unimplemented stub.
- Users are stored in `backend/auth/data/users.json`.
- Token revocations are stored in another JSON file.
- Login throttling is held in process memory.
- Upload records are held in `FileStore._files` and disappear on restart.
- Jobs, progress, queue state, configuration, errors, and results are held in `JobManager._jobs` and disappear on restart.
- Files survive in Docker volumes, but after a restart the application loses the records needed to find and authorize them.
- The single-worker queue is an in-process `ThreadPoolExecutor`, so queued work has no durable state.
- The Compose comments imply database support that does not exist.

## 3. Architectural Decision

Use PostgreSQL 16 with relational tables for stable entities and JSONB for versioned module configuration and variable result payloads.

Alternatives rejected:

- Fully normalized module configuration would create many sparse columns and frequent schema migrations when attack controls change.
- SQLite locally and PostgreSQL on the web would create two concurrency models, two operational behaviors, and duplicated migration risks.
- A document database would weaken relational ownership, queue locking, referential integrity, and migration consistency without providing a meaningful advantage over PostgreSQL JSONB.

PostgreSQL is mandatory in both environments. There is no automatic JSON or in-memory fallback.

## 4. Environment Separation

Local and web deployments use separate PostgreSQL instances:

- Local data stays on the user's machine in a Docker PostgreSQL volume and can operate without a remote database.
- Web data stays in a Supabase PostgreSQL project; GPU Brasil stores only application code, models, and 24-hour media artifacts.
- Both databases use identical Alembic migration files and application repository interfaces.
- Each database records its current revision in `alembic_version`.
- The GPU Brasil runtime uses the Supavisor session pooler when its network is IPv4-only. Direct PostgreSQL is used only when IPv6 connectivity is confirmed.
- Runtime and migration credentials are separate. Runtime uses a least-privilege application role; Alembic uses the migration role only in the explicit migrate service/command.
- All database connections require TLS. The Supabase project enables SSL enforcement.
- When GPU Brasil provides a stable public egress IP, Supabase Network Restrictions allow only that `/32` address plus explicitly approved administrative addresses.

Environment files provide distinct credentials and URLs. A local database is never automatically synchronized with the web database.

### Supabase product scope

This phase uses **Supabase Database only**. Supabase Auth, Storage, Realtime, Edge Functions, and browser SDKs are out of scope.

The existing application authentication remains authoritative because it already provides password hashing, HttpOnly/SameSite cookies, durable token revocation, login throttling, per-module authorization, administrator controls, and TOTP. The frontend never receives a Supabase publishable, secret, or service-role key. A future Supabase Auth migration requires its own security design and explicit user approval.

## 5. Data Ownership

PostgreSQL stores:

- identities, roles, permissions, password hashes, encrypted TOTP secrets;
- server-side session/revocation state and login lockouts;
- upload identity, ownership, media facts, hashes, relative paths, and lifecycle state;
- job configuration, queue state, progress, errors, timestamps, and lifecycle;
- chronological job events;
- result metrics, classifications, transcripts, and artifact references;
- migration/import history.

Persistent volumes store:

- original video and image uploads;
- face reference images and embeddings;
- processed media and temporary job artifacts;
- model weights and caches;
- PostgreSQL data files.

Media blobs up to 500 MB are never stored in PostgreSQL. Database paths are relative to a configured storage root so local and web mount points can differ.

## 6. Relational Model

### `users`

- UUID primary key
- normalized unique username
- password hash
- role
- active/deleted state
- encrypted TOTP secret and enabled flag
- created, updated, and soft-deleted timestamps

### `user_module_permissions`

- user foreign key
- module identifier
- unique `(user_id, module_id)` constraint

Admins continue receiving all modules through domain rules, but explicit permissions remain normalized for regular users.

### `sessions`

- token `jti` or hashed session identifier
- user foreign key
- created and expiry timestamps
- revoked timestamp and reason

Expired records are prunable. Logout must invalidate the active session durably across processes.

### `login_attempts`

- normalized username and client-address key
- failure count/window data
- locked-until timestamp
- updated timestamp

This replaces the process-local rate limiter and works consistently across web processes.

### `uploads`

- UUID primary key
- owner foreign key
- kind: video, image, or face reference
- original filename and normalized media type
- relative storage path
- byte size and content hash
- media facts JSONB for duration, dimensions, frame rate, and codec data
- state: `available`, `expired`, `deleted`, or `missing`
- created, updated, and expiry timestamps

### `jobs`

- UUID primary key
- owner and upload foreign keys
- module identifier
- state: `pending`, `processing`, `completed`, `failed`, `interrupted`, `expired`, or `cancelled`
- queue sequence/priority and worker lease fields
- progress percent, stage, frame counters, and message
- versioned configuration JSONB
- safe error summary
- created, queued, started, completed, interrupted, and updated timestamps

Configuration JSONB always includes a `schema_version` field. Secrets and file contents are forbidden in this payload.

### `job_events`

- job foreign key
- event type
- event payload JSONB
- creation timestamp

Events record meaningful state transitions and coarse progress milestones, not every frame. This prevents uncontrolled table growth while retaining an auditable timeline.

### `job_results`

- job foreign key with one result per job
- versioned result JSONB
- output relative path, byte size, and checksum
- artifact state: `available`, `expired`, `deleted`, or `missing`
- created and expiry timestamps

Historical metrics remain after artifact expiry.

### `schema_imports`

- stable unique import name
- source checksum
- imported row count
- started/completed timestamps
- result metadata

This table provides the database-side guard for the one-time legacy import.

## 7. Queue and Restart Semantics

The initial deployment uses one application server and one processing worker per machine. The database model is safe for additional workers later.

The worker claims one pending job in a transaction using row locking with skip-locked behavior. A claim records the worker/lease before processing begins, preventing duplicate execution.

On startup or worker recovery:

- all `processing` jobs without a valid live lease are marked `interrupted`;
- pending jobs from a previous application lifecycle are also marked `interrupted` under the approved conservative policy;
- no partial frames, checkpoints, or output files are used to resume processing;
- retry creates a new job from the beginning and links it to the previous job for history;
- retry is available only while the original upload remains `available`.

The existing batch limit remains ten files per submission. Each file has an independent durable upload and job record.

## 8. File Retention

The default artifact retention is 24 hours, configurable with:

```env
ADVERSARIAL_VIDEO_FILE_RETENTION_HOURS=24
```

The janitor:

1. selects expired records with a database lock;
2. removes physical files from uploads and jobs volumes;
3. updates upload/result state to `expired`;
4. preserves job configuration, results, metrics, events, errors, and timestamps;
5. records deletion failures for retry;
6. reconciles records whose physical files have disappeared and marks them `missing`.

Successful downloads no longer trigger immediate deletion. The artifact remains downloadable until its expiry time. Face references and embedding files follow the same retention and ownership rules.

## 9. Database Unavailability

The application fails closed for data operations. It never writes to JSON or memory as a fallback.

When PostgreSQL is unavailable or the schema is not at the expected revision:

- the process continues serving a maintenance page and health endpoints;
- login, upload, job, result, export, and admin APIs return HTTP 503;
- users see: **“Estamos em manutenção de segurança. Tente novamente em alguns minutos.”**
- `/health/live` reports whether the process is running;
- `/health/ready` reports database connectivity and migration readiness;
- connection pools retry/recover without requiring a data fallback.

GPU Brasil does not run or expose PostgreSQL. Its inbound firewall denies TCP 5432; the application only initiates an outbound TLS connection to Supabase. Supabase database credentials exist only in server-side secrets/environment configuration.

## 10. Legacy User Import: Strict One-Time Behavior

Legacy user import is an explicit administrative command, never an application startup hook:

```bash
python -m backend.persistence.import_legacy_users --source backend/auth/data/users.json
```

Hard guarantees:

- Runtime repositories never read `users.json` when PostgreSQL mode is enabled.
- Startup never scans, opens, or imports `users.json`.
- HTTP requests never scan, open, or import `users.json`.
- Only the explicit import command contains permission to read the supplied source file.
- Before reading the file, the command checks `schema_imports` for the stable import name. A completed record aborts the command without opening the JSON file.
- Import runs in one database transaction and is idempotent by user UUID and normalized username.
- IDs, password hashes, roles, permissions, active state, and 2FA state are preserved.
- TOTP values are encrypted before database insertion.
- After commit and verification, the command renames the source to `users.imported.backup.json`.
- The backup is not a runtime data source and is never reread automatically.
- Re-import requires a separate, explicit administrative recovery procedure; deleting or bypassing the guard is not part of normal operation.

The authentication repository factory must remove the commented/stub fallback logic and require a working PostgreSQL repository.

## 11. Migrations

Alembic owns all schema changes. The application does not create or alter tables during HTTP requests.

- The initial migration creates enums/tables, constraints, indexes, and required extensions.
- Every subsequent schema change receives a new immutable migration.
- Local and web use the same revision chain.
- `alembic upgrade head` is explicit and observable.
- Web startup waits for a successful migrate service rather than applying migrations concurrently in each process.
- Downgrades are implemented when data-safe; irreversible changes fail with a clear explanation.
- CI tests creation from an empty database and upgrade through the complete history.

## 12. Container Architecture

Common local services:

- `db`: PostgreSQL 16 with a persistent data volume and healthcheck.
- `migrate`: runs `alembic upgrade head` and exits.
- `web`: FastAPI HTTP service.
- `worker`: claims and processes one job at a time.
- `janitor`: retention and storage reconciliation.

The web, worker, janitor, and migrate services use the same application image with different commands.

The GPU Brasil web-test deployment omits the `db` service and supplies Supabase runtime/migration connection strings as secrets. It still runs `migrate`, `web`, `worker`, and `janitor`, with persistent local volumes only for models and 24-hour media artifacts.

### Dependency isolation and development reload

Container build concerns are separated:

```text
compose.yaml
compose.dev.yaml
compose.web.yaml
docker/Dockerfile.dependencies
docker/Dockerfile.app
```

`Dockerfile.dependencies` contains Python, FFmpeg, system libraries, PyTorch, Whisper, OpenCV, and Python packages. It changes only when dependency inputs change.

Development behavior:

- backend and frontend source directories are bind-mounted;
- Uvicorn runs with reload enabled;
- HTML/CSS/JavaScript changes require only browser refresh;
- Python changes restart only the web/worker process as appropriate;
- dependency, model, database, upload, and job volumes are independent;
- editing source never reinstalls heavy dependencies.

Production behavior:

- source is copied into an immutable application image;
- no bind mounts or reload mode are used;
- the same versioned image runs every application service;
- dependency layers remain cacheable and reproducible.

Operator commands are exposed through a Makefile or equivalent scripts:

```text
make dev
make migrate
make test
make logs
make down
```

## 13. Repository Boundaries

Introduce explicit interfaces for:

- users and permissions;
- sessions/login attempts;
- uploads;
- jobs/events/results.

API routes and processing code depend on these interfaces instead of global dictionaries. PostgreSQL implementations use pooled connections and short transactions. Media processing never holds a database transaction while FFmpeg or model inference runs.

Progress updates are throttled/coalesced before persistence so per-frame work does not flood PostgreSQL. State transitions remain transactional and always create the corresponding job event.

## 14. Security and Integrity

- Passwords remain one-way hashes.
- TOTP secrets are encrypted with an application key supplied through secrets/environment configuration.
- Secrets never enter logs, JSONB configuration, job results, or migration history.
- Full UUIDs replace eight-character operational identifiers.
- Foreign keys and unique/check constraints enforce ownership and valid lifecycle states.
- User deletion is soft by default to preserve audit history.
- Paths are normalized relative paths and checked against configured storage roots.
- PostgreSQL credentials and encryption keys differ between local and web environments.
- The Supabase runtime role has access only to the private application schema and cannot create schemas, roles, or extensions.
- Application tables live in a private, non-Data-API schema. No `anon` or `authenticated` grants are created.
- Supabase Auth and service-role keys are not used by this deployment.
- Backup and restore procedures use `pg_dump`/`pg_restore` and include migration revision verification.

## 15. Testing and Acceptance Criteria

Implementation is accepted when automated tests prove:

- PostgreSQL repositories satisfy their domain contracts against a real test container;
- migration from an empty database reaches `head`;
- migration history upgrades in order and supported downgrades work;
- the legacy importer preserves users and is idempotent;
- after a completed import, rerunning the command does not open/read the JSON source;
- normal startup and requests never access `users.json`;
- jobs survive process restarts as records and are conservatively marked interrupted;
- interrupted jobs never resume partial work;
- one worker claims a job exactly once;
- ten-file batch submissions create independent durable records;
- retention expires physical artifacts after 24 hours while retaining textual history;
- missing files are reconciled without deleting history;
- database loss activates the maintenance response and never activates fallback storage;
- local PostgreSQL and Supabase run the same migration/schema version;
- GPU Brasil can connect through Supavisor session mode with TLS while TCP 5432 remains blocked inbound;
- the browser bundle contains no Supabase database credentials or privileged API keys;
- development source reload does not rebuild or reinstall dependency layers;
- authentication, authorization, IDOR protection, streaming uploads, image/video metadata, and current module tests remain green.

## 16. Delivery Sequence

Implementation should proceed in dependency order:

1. persistence package, PostgreSQL connection management, and Alembic baseline;
2. user/session/security repositories and one-time import command;
3. upload repository and disk reconciliation;
4. durable jobs, events, results, and worker claim protocol;
5. worker and janitor service extraction;
6. maintenance middleware and health endpoints;
7. dependency/application container split and Compose variants;
8. history APIs/UI and retry-from-zero workflow;
9. backup, restore, and operator documentation;
10. complete integration, restart, retention, and failure testing.
