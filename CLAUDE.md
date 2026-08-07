# CLAUDE.md

Guidance for Claude Code when working in this repository. See `README.md` (pt-BR)
for the full project documentation; this file covers only what an agent needs to
avoid breaking things.

## What this is

A local adversarial-perturbation lab for video and audio: it perturbs media so
automated analysis models (object detection, VLM, OCR, face recognition, NSFW
classification, ASR) misread it while human perception is preserved. FastAPI
backend + vanilla-JS frontend + a full-featured CLI + a packaged desktop app.
Educational/research framing throughout — keep it.

**Naming:** "Hide Video" (canonical, docs), "Hide Ads" (CLI banner, desktop app,
PyInstaller bundle) and "Adversarial Video Perturbation Tool" (FastAPI title) are
the same product. Don't "fix" the inconsistency unless asked.

## Commands

```bash
./scripts/setup.sh                          # create ./venv, install backend/requirements.txt
./scripts/run.sh                            # uvicorn backend.main:app on 0.0.0.0:8000
python -m unittest discover tests -v        # full Python suite
python -m unittest tests.test_hv4_asr_attack -v   # one module
node tests/test_hv4_frontend.js             # browser-side HV4 validation
python cli.py --help                        # CLI (backend imports are lazy — works without torch)
```

There is no linter, formatter, type checker, or CI configured. Tests are stdlib
`unittest` only — don't introduce pytest.

## Architecture invariants

These are deliberate design decisions. Breaking one is a regression even if tests
still pass.

**One pipeline entrypoint.** `run_pipeline()` at `backend/pipeline/orchestrator.py:20`
handles all four modes, dispatched on `config["hide_mode"]`:
- HV4 short-circuits at line 57 into `_run_hv4_pipeline()` — audio only, never
  touches the frame pipeline. `tests/test_hv4_orchestrator.py` asserts this.
- HV3 has **no pipeline of its own**. It rewrites its config into an HV1 config at
  lines 122-138 (zeroes `lambda_yolo`/`lambda_clip`, forces `ocr_attack`, forces
  audio perturbation) and stashes the real mode in `_original_hide_mode` so results
  report `hide_video_3`. If you touch HV1's config keys, check this block.
- UAP mode branches to `_run_uap_pipeline()` at line 495.

**Web and CLI must produce the same config dict.** `ProcessRequest.model_dump()`
(`backend/api/routes_process.py`) and `build_config()` (`cli.py:269`) feed the
identical dict into `run_pipeline`. Adding a knob means touching *three* places:
the pydantic model, `build_config()` + its `argparse` flag, and the frontend
(`frontend/js/app.js`). Changing only one silently diverges the two front ends.

**HV4 bounds are duplicated in three layers and must stay in sync:**
- `backend/api/routes_process.py:207-215` (pydantic `ge`/`le`/`pattern` + a
  `field_validator` that only fires when `hide_mode == "hide_video_4"`)
- `cli.py`, inline validation right after `parse_args()`
- `frontend/js/hv4.js` → `validateHV4Config()`

Current bounds: model ∈ {tiny, base, small}, epsilon ∈ [0.003, 0.05],
steps ∈ [20, 500], language = 2 lowercase letters, target text non-empty.

**Non-owner access returns 404, not 403.** Every job and upload carries `owner_id`.
`routes_results.py:13-23`, `routes_export.py:48-56`, `routes_upload.py:103`,
`routes_process.py:151` and `websocket_progress.py:33-38` all report another user's
resource as "not found" so ids can't be probed. This is anti-IDOR, not a bug —
never change it to 403.

**Non-admins never see real model names.** All results pass through
`sanitize_for_user()` (`backend/auth/labels.py`), which recursively rewrites
YOLO→"Modelo A", CLIP→"Modelo B", Whisper→"Modelo F", PGD→"Método 1", etc. HTML is
filtered server-side by `page_filter.py` using `<!--A-->…<!--/A-->` (admin) and
`<!--U-->…<!--/U-->` (user) markers in `frontend/index.html` — the non-admin
browser never receives the admin markup at all. When adding a response field that
could leak a model name, route it through `sanitize_for_user()`.

**Single-process state.** `JobManager` (`backend/core/job_manager.py:70`),
`FileStore` (`backend/storage/file_store.py`), `LoginRateLimiter`
(`backend/auth/rate_limit.py`) and `FileUserRepository` are in-memory per process.
Never propose `--workers N`, gunicorn with multiple workers, or anything that
assumes shared state across processes. Job execution runs in the default
threadpool (`routes_process.py:128`) specifically so `job_manager` stays shared —
don't convert it to a process pool.

**No database.** No ORM, no migrations, no broker, no queue. Persistence is JSON
files plus the filesystem. `AUTH_DB_URL` is read but unused; `PostgresUserRepository`
raises `NotImplementedError` in `__init__`.

## Conventions

- **Language split:** user-facing strings (UI, CLI help, error `detail` fields,
  comments in `.env.example`) are **pt-BR**; code identifiers, docstrings and
  internal comments are **English**. Match whatever the surrounding file does.
- **Frontend has no build step.** Vanilla HTML/CSS/JS, no `package.json`, no
  bundler. Edit `frontend/js/*.js` directly. `hv4.js` is a UMD module so
  `tests/test_hv4_frontend.js` can `require()` it — keep that wrapper.
- **ffmpeg always via `get_ffmpeg()`** (`backend/core/ffmpeg_path.py`), never a
  bare `"ffmpeg"` string. All `subprocess.run` calls use list form with an explicit
  `timeout`; `shell=True` appears nowhere and must stay that way.
- **Model paths via `backend/core/model_paths.py`**, so `ADVERSARIAL_VIDEO_MODEL_DIR`
  and the packaged desktop app keep working. Don't hardcode `~/.cache`.
- New attack objectives belong in `backend/attacks/` with a matching
  `_compute_*_gradient` method on `CombinedAttack` (`backend/attacks/combined_attack.py:55`)
  and a `lambda_*` weight in the config.

## Gotchas

- **`.env` is never loaded.** No `python-dotenv`, no `load_dotenv()` anywhere.
  `.env.example` is documentation; it only takes effect through Compose's
  `env_file:` or systemd's `EnvironmentFile=`. Don't tell a user to "create a .env"
  and expect `scripts/run.sh` to pick it up.
- **First run downloads ~14 model files** (Azure, GitHub, pytorch.org). Manifest
  with SHA-256 in `packaging/model_manifest.json`.
- **`GET /api/export/{job_id}` is destructive** — it deletes the job and the upload
  after the response is sent (`routes_export.py:138`). Downloads are not repeatable.
- **Uploads are buffered entirely in RAM** before the size check
  (`routes_upload.py:45-52`).
- **The storage quota ignores `JOBS_DIR`** despite the comment at `config.py:24`.
- **`MAX_VIDEO_DURATION_SEC` (`config.py:19`) is dead code** — declared, never used.
- Runtime dirs are gitignored and recreated on import: `backend/uploads/`,
  `backend/jobs/`, `backend/auth/data/`, `backend/model_weights/`. Never commit them.
- `backend/audio/hv4_mix.py` is the superseded HV4 v0 (TTS mixing). The real HV4 is
  `backend/audio/asr_attack.py`. Don't confuse the two.

## Where things live

| Concern | Path |
|---|---|
| FastAPI app, CORS, security headers, page routes, janitor | `backend/main.py` |
| Limits, quality presets, attack defaults | `backend/config.py` |
| HTTP + WebSocket routers | `backend/api/` |
| Gradient attacks (HV1/HV3 objectives) | `backend/attacks/` |
| HV4 ASR attack / HV3 audio perturbation | `backend/audio/asr_attack.py`, `audio_perturb.py` |
| Auth, 2FA, RBAC, label masking | `backend/auth/` |
| Pipeline orchestration and reconstruction | `backend/pipeline/` |
| Deploy artifacts | `Dockerfile`, `docker-compose.yml`, `deploy/` |
