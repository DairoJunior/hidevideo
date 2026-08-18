# Isolated Local Environment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run HideVideo locally with its own database, object storage, users, sessions, queue, media, results, and model cache without using or affecting production.

**Architecture:** Add a fail-closed environment policy that rejects production resources whenever `HIDEVIDEO_ENVIRONMENT=local`, then provide a dedicated Compose stack with PostgreSQL and an S3-compatible local object store bound only through the internal Docker network. A deterministic bootstrap creates local-only secrets and verified model seeding populates a persistent local cache; production Compose and deployed services remain unchanged.

**Tech Stack:** Python 3.12, FastAPI, pytest/unittest, Docker Compose, PostgreSQL 16, MinIO S3-compatible storage, existing SHA-256 model manifest.

**Spec:** `docs/superpowers/specs/2026-08-18-isolamento-ambiente-local-design.md`

## Global Constraints

- Production continues using Supabase/PostgreSQL, Cloudflare R2, Cloudflare Tunnel, and the remote GPU worker.
- Local publishes only `127.0.0.1:8000`; PostgreSQL and object storage have no host ports.
- Local never imports `users.json` and never falls back to production resources.
- No secret value is logged, committed, or included in an exception.
- Local upload, result, model, database, auth, and queue data use local persistent volumes only.
- Production services are not restarted or modified by implementation or verification.

---

### Task 1: Fail-closed local environment policy

**Files:**
- Create: `backend/environment_policy.py`
- Modify: `backend/main.py`
- Modify: `backend/workers/cli.py`
- Test: `tests/test_local_environment_policy.py`

**Interfaces:**
- Produces: `validate_environment(environ: Mapping[str, str] | None = None) -> None`
- Raises: `EnvironmentIsolationError` containing variable names but never values.
- Consumed by: API import/startup and worker CLI before database or storage initialization.

- [ ] **Step 1: Write failing policy tests**

```python
def test_local_environment_accepts_only_local_resources():
    validate_environment(local_environment())

def test_local_environment_rejects_supabase_without_leaking_value():
    env = local_environment(DATABASE_URL="postgresql://secret@aws.pooler.supabase.com/db")
    with pytest.raises(EnvironmentIsolationError) as exc:
        validate_environment(env)
    assert "DATABASE_URL" in str(exc.value)
    assert "secret" not in str(exc.value)

@pytest.mark.parametrize("name,value", [
    ("R2_ENDPOINT_URL", "https://account.r2.cloudflarestorage.com"),
    ("PUBLIC_BASE_URL", "https://hidevideo.pro"),
    ("HIDEVIDEO_DISTRIBUTED_WORKERS", "1"),
    ("HIDEVIDEO_DIRECT_R2_UPLOAD", "1"),
])
def test_local_environment_rejects_production_capabilities(name, value):
    env = local_environment(**{name: value})
    with pytest.raises(EnvironmentIsolationError, match=name):
        validate_environment(env)
```

- [ ] **Step 2: Run tests and verify RED**

Run: `pytest -q tests/test_local_environment_policy.py`
Expected: FAIL because `backend.environment_policy` does not exist.

- [ ] **Step 3: Implement the policy and startup calls**

Implement a pure validator using `urlsplit`: local DB hosts are only `db`,
`localhost`, `127.0.0.1`, and `::1`; object-store hosts are only
`object-store`, `localhost`, `127.0.0.1`, and `::1`; public base URL and allowed
origins must be loopback. Call it before creating the FastAPI app and at worker
CLI entry.

- [ ] **Step 4: Run focused and startup tests**

Run: `pytest -q tests/test_local_environment_policy.py tests/test_database_settings.py tests/test_worker_runner.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/environment_policy.py backend/main.py backend/workers/cli.py tests/test_local_environment_policy.py
git commit -m "feat: fail closed when local environment references production"
```

### Task 2: Dedicated local Compose stack

**Files:**
- Create: `compose.local.yml`
- Create: `.env.local.example`
- Create: `tests/test_local_compose_contract.py`
- Modify: `.env.example`

**Interfaces:**
- Consumes: `validate_environment` rules from Task 1.
- Produces: services `local-db`, `local-object-store`, `local-object-init`, and `local-web` plus named volumes prefixed `hidevideo_local_`.

- [ ] **Step 1: Write failing Compose contract tests**

Tests load YAML and assert:

```python
assert compose["services"]["local-web"]["ports"] == ["127.0.0.1:8000:8000"]
assert "ports" not in compose["services"]["local-db"]
assert "ports" not in compose["services"]["local-object-store"]
assert env["HIDEVIDEO_ENVIRONMENT"] == "local"
assert env["DATABASE_URL"].split("@")[1].startswith("local-db:5432/")
assert env["R2_ENDPOINT_URL"] == "http://local-object-store:9000"
assert env["HIDEVIDEO_DISTRIBUTED_WORKERS"] == "0"
assert env["HIDEVIDEO_DIRECT_R2_UPLOAD"] == "0"
```

- [ ] **Step 2: Run test and verify RED**

Run: `pytest -q tests/test_local_compose_contract.py`
Expected: FAIL because `compose.local.yml` does not exist.

- [ ] **Step 3: Add isolated services and health checks**

Use `postgres:16-alpine`, `minio/minio:RELEASE.2025-09-07T16-13-09Z`, and
`minio/mc:RELEASE.2025-08-13T08-35-41Z`. `local-web` depends on
healthy database and completed bucket initialization. Mount local-only volumes
for PostgreSQL, object storage, uploads, jobs, `/data/model_weights`, Torch,
Hugging Face, and cache directories. Set local cookie/origin/host values and
disable billing webhooks, distributed workers, desktop pairing, and direct R2
upload by default.

- [ ] **Step 4: Validate rendered Compose**

Run: `pytest -q tests/test_local_compose_contract.py && docker compose --env-file .env.local.example -f compose.local.yml config --quiet`
Expected: PASS and Compose exit 0.

- [ ] **Step 5: Commit**

```bash
git add compose.local.yml .env.local.example .env.example tests/test_local_compose_contract.py
git commit -m "feat: add self-contained local compose stack"
```

### Task 3: Secure and idempotent local bootstrap

**Files:**
- Create: `scripts/bootstrap_local.py`
- Create: `tests/test_local_bootstrap.py`
- Modify: `.gitignore`

**Interfaces:**
- Produces: `build_local_environment(existing: Mapping[str, str] | None) -> dict[str, str]`
- CLI writes `.env.local` with mode `0600`, preserving existing generated values.
- Never reads `.env`, production systemd secrets, browser storage, or `users.json`.

- [ ] **Step 1: Write failing bootstrap tests**

```python
def test_generates_distinct_required_local_secrets():
    env = build_local_environment(None)
    assert len(env["AUTH_SECRET_KEY"]) >= 43
    assert env["POSTGRES_PASSWORD"] != env["ADMIN_PASSWORD"]
    assert env["HIDEVIDEO_ENVIRONMENT"] == "local"

def test_preserves_existing_secrets_on_second_run():
    first = build_local_environment(None)
    assert build_local_environment(first) == first

def test_written_file_is_owner_only(tmp_path):
    write_local_environment(tmp_path / ".env.local", build_local_environment(None))
    assert stat.S_IMODE((tmp_path / ".env.local").stat().st_mode) == 0o600
```

- [ ] **Step 2: Run test and verify RED**

Run: `pytest -q tests/test_local_bootstrap.py`
Expected: FAIL because bootstrap module does not exist.

- [ ] **Step 3: Implement deterministic serialization and secret generation**

Use `secrets.token_urlsafe(48)` for auth/admin/database/object-store secrets.
Write through a same-directory temporary file, `fsync`, `chmod(0o600)`, and
`os.replace`. Output only the destination path and next command.

- [ ] **Step 4: Run focused tests**

Run: `pytest -q tests/test_local_bootstrap.py tests/test_auth_has_no_json_fallback.py tests/test_legacy_user_import.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/bootstrap_local.py tests/test_local_bootstrap.py .gitignore
git commit -m "feat: generate protected local-only configuration"
```

### Task 4: Generic local object storage semantics

**Files:**
- Modify: `backend/storage/file_store.py`
- Modify: `backend/config.py`
- Test: `tests/test_object_store.py`
- Test: `tests/test_local_environment_policy.py`

**Interfaces:**
- Produces: `OBJECT_STORAGE_BACKEND` with allowed values `disk`, `s3-local`, or `r2`.
- Local Compose sets `OBJECT_STORAGE_BACKEND=s3-local`; production remains `r2`.
- Upload catalog records `s3-local` instead of incorrectly labeling MinIO objects as R2.

- [ ] **Step 1: Add failing storage-label tests**

Create a real temporary upload and repository fixture with a recording object
store, set `OBJECT_STORAGE_BACKEND=s3-local`, and assert the persisted record
uses `storage_backend == "s3-local"`.

- [ ] **Step 2: Run test and verify RED**

Run: `pytest -q tests/test_object_store.py -k local_backend`
Expected: FAIL because the current implementation hard-codes `r2`.

- [ ] **Step 3: Implement validated backend naming**

Read the backend name once through a helper that rejects unknown values. Use it
for register, publish, and replace operations without changing existing R2
behavior.

- [ ] **Step 4: Run storage tests**

Run: `pytest -q tests/test_object_store.py tests/test_r2_media_flow.py tests/test_multipart_object_store.py tests/test_local_environment_policy.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/config.py backend/storage/file_store.py tests/test_object_store.py tests/test_local_environment_policy.py
git commit -m "fix: distinguish local s3 storage from production r2"
```

### Task 5: Verified offline local model cache

**Files:**
- Create: `scripts/seed_local_models.py`
- Create: `tests/test_seed_local_models.py`
- Modify: `compose.local.yml`
- Modify: `README.md`

**Interfaces:**
- Produces: `seed_models(manifest: Path, source: Path, destination: Path) -> int`.
- Copies only the 14 manifest artifacts after exact size and SHA-256 verification.
- Uses temporary files plus atomic replacement; never downloads and never copies credentials.

- [ ] **Step 1: Write failing model seed tests**

```python
def test_seed_copies_only_verified_manifest_artifacts(tmp_path):
    manifest, source = one_artifact_fixture(tmp_path, payload=b"verified")
    assert seed_models(manifest, source, tmp_path / "destination") == 1
    assert (tmp_path / "destination" / "model.bin").read_bytes() == b"verified"

def test_seed_rejects_wrong_size_without_replacing_active_file(tmp_path):
    manifest, source = one_artifact_fixture(tmp_path, payload=b"short", declared_size=99)
    destination = tmp_path / "destination" / "model.bin"
    destination.parent.mkdir()
    destination.write_bytes(b"active")
    with pytest.raises(ValueError, match="size"):
        seed_models(manifest, source, destination.parent)
    assert destination.read_bytes() == b"active"

def test_seed_rejects_wrong_sha_without_partial_destination(tmp_path):
    manifest, source = one_artifact_fixture(tmp_path, payload=b"tampered", sha256="0" * 64)
    destination = tmp_path / "destination"
    with pytest.raises(ValueError, match="SHA-256"):
        seed_models(manifest, source, destination)
    assert not list(destination.rglob("*.partial"))
```

- [ ] **Step 2: Run tests and verify RED**

Run: `pytest -q tests/test_seed_local_models.py`
Expected: FAIL because the seeding module does not exist.

- [ ] **Step 3: Implement streaming copy and verification**

Reuse manifest parsing from `backend.models.artifact_manifest`; stream in 1 MiB
chunks, verify byte count and digest, `fsync`, and atomically replace. Configure
local Compose with `MODEL_OFFLINE_REQUIRED=1` and the local model volume.

- [ ] **Step 4: Run model tests**

Run: `pytest -q tests/test_seed_local_models.py tests/test_model_artifact_manifest.py tests/test_offline_model_loading.py tests/test_worker_model_readiness.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/seed_local_models.py tests/test_seed_local_models.py compose.local.yml README.md
git commit -m "feat: seed verified offline models for local processing"
```

### Task 6: Local lifecycle commands and acceptance verification

**Files:**
- Create: `scripts/hidevideo_local.py`
- Create: `tests/test_local_lifecycle.py`
- Modify: `README.md`

**Interfaces:**
- CLI subcommands: `init`, `start`, `stop`, `status`, and `verify`.
- All Docker calls use exactly `docker compose --env-file .env.local -f compose.local.yml`.
- `stop` preserves volumes; no command includes `down -v`.

- [ ] **Step 1: Write failing command-construction tests**

```python
def test_start_uses_only_local_compose_and_env():
    assert compose_command("up", "-d") == [
        "docker", "compose", "--env-file", ".env.local",
        "-f", "compose.local.yml", "up", "-d",
    ]

def test_stop_never_deletes_volumes():
    command = compose_command("down")
    assert "-v" not in command
    assert "--volumes" not in command

def test_verify_checks_local_health_and_rejects_public_url():
    with pytest.raises(ValueError, match="loopback"):
        validate_local_health_url("https://hidevideo.pro/health/ready")
    assert validate_local_health_url("http://127.0.0.1:8000/health/ready")
```

- [ ] **Step 2: Run test and verify RED**

Run: `pytest -q tests/test_local_lifecycle.py`
Expected: FAIL because lifecycle module does not exist.

- [ ] **Step 3: Implement lifecycle CLI**

Build subprocess arguments as lists, use `check=True`, never invoke a shell, and
redact environment values from errors. `verify` checks Compose services,
`http://127.0.0.1:8000/health/ready`, environment policy, and absence of host
ports for database/object storage.

- [ ] **Step 4: Run focused and complete automated verification**

Run: `pytest -q tests/test_local_lifecycle.py tests/test_local_compose_contract.py tests/test_local_environment_policy.py`

Run: `pytest -q`

Run each existing JavaScript test under `tests/*.js` with Node.

Expected: all commands PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/hidevideo_local.py tests/test_local_lifecycle.py README.md
git commit -m "feat: add safe local environment lifecycle"
```

### Task 7: Provision and prove local independence

**Files:**
- Runtime only: `.env.local`, `.local-data/` and Docker named volumes (Git-ignored)
- Modify only if verification discovers a defect: files from Tasks 1-6, with a new failing regression test first.

**Interfaces:**
- Consumes: lifecycle CLI and verified model seeder.
- Produces: a running local endpoint at `http://127.0.0.1:8000` independent from the healthy production endpoint.

- [ ] **Step 1: Generate local configuration**

Run: `python scripts/hidevideo_local.py init`
Expected: `.env.local` exists with mode `0600`; no secret is printed.

- [ ] **Step 2: Seed all verified models from the already verified GPU cache**

Transfer the active release into a temporary local source over authenticated
SSH without printing credentials, then run:

`python scripts/seed_local_models.py --source <temporary-source> --destination .local-data/model_weights`

Expected: `14` verified artifacts, no partial files, and no R2 credentials in
the local environment.

- [ ] **Step 3: Start and migrate the local stack**

Run: `python scripts/hidevideo_local.py start`
Expected: database and object store healthy, migrations at head, local web ready.

- [ ] **Step 4: Prove separation**

Run: `python scripts/hidevideo_local.py verify`

Run: `curl -fsS http://127.0.0.1:8000/health/ready`

Run: `curl -fsS https://hidevideo.pro/health/ready`

Inspect rendered Compose to prove PostgreSQL and MinIO have no host ports and
inspect sanitized service configuration to prove no Supabase/R2 production
hostnames are present.

Expected: both endpoints independently report ready; only local web is bound to
loopback; production stays unchanged.

- [ ] **Step 5: Review and commit any test-first corrections**

Run: `git diff --check && git status --short && git log --oneline codex/model-r2-admin..HEAD`
Expected: only intentional source/docs/tests changes; `.env.local`, media, model
weights, and runtime volumes remain untracked/ignored.
