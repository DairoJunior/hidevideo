# CPU Media Lab HV6/HV7 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a platform-neutral local media laboratory with CPU-only HV6 video+audio, CPU-only HV7 audio processing, explicit simulated-device metadata profiles, observable A/B audio layouts, and capability-scoped workers.

**Architecture:** Central registries own audio transforms and metadata profiles. HV6 and HV7 expose narrow server-owned contracts and stream media through FFmpeg-backed pipelines without loading complete files into memory. Workers claim only compatible modules, while the legacy FastAPI-served frontend presents outcome-oriented controls and admin-only technical details.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, NumPy, OpenCV CPU, FFmpeg/ffprobe, PostgreSQL, vanilla JavaScript, Node test runner, pytest, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-08-28-cpu-media-lab-hv6-hv7-design.md`

## Global Constraints

- HV6 and HV7 must not require CUDA, MPS, VRAM, or GPU model artifacts.
- Media bytes stay on disk and move through bounded file streams; never retain uploaded media in application memory.
- The operational UI and code comments must not claim external-platform approval, evasion, or guaranteed model behavior.
- Simulated metadata must always be labeled `metadata_profile_origin: simulated`; it is not evidence of authentic capture.
- A/B audio layouts are explicit compatibility experiments, never hidden-channel guarantees.
- Unknown modern-module request fields fail closed.
- One worker handles one leased job at a time; multiple capability workers may process different jobs concurrently.
- Do not commit, push, or deploy until the user gives explicit current authorization for those Git operations.

---

### Task 1: Neutral Product Vocabulary and Simulated Metadata Profiles

**Files:**
- Create: `backend/core/metadata_profiles.py`
- Modify: `backend/core/metadata_cleaner.py`
- Modify: `backend/core/image_metadata.py`
- Modify: `backend/api/routes_process.py`
- Modify: `frontend/js/metadata-controls.js`
- Modify: `frontend/index.html`
- Test: `tests/test_metadata_profiles.py`
- Test: `tests/test_metadata_controls_frontend.js`
- Test: `tests/test_operational_vocabulary.py`

**Interfaces:**
- Produces: `resolve_metadata_profile(mode: str, seed: int | None = None, include_location: bool = False) -> dict`.
- Produces: `process_metadata(video_path: str, output_path: str, mode: str, seed: int | None = None, include_location: bool = False) -> dict` with `success`, `mode`, `profile_origin`, and redacted `profile`.
- Consumes: FFmpeg path helpers and existing ffprobe metadata inspection.

- [ ] **Step 1: Write failing profile tests**

```python
def test_simulated_iphone_is_coherent_reproducible_and_labeled():
    first = resolve_metadata_profile("simulate_iphone", seed=42)
    second = resolve_metadata_profile("simulate_iphone", seed=42)
    assert first == second
    assert first["make"] == "Apple"
    assert first["origin"] == "simulated"
    assert "latitude" not in first

def test_legacy_spoof_alias_maps_to_simulated_mobile():
    assert normalize_metadata_mode("spoof") == "simulate_mobile"
```

- [ ] **Step 2: Run the focused tests and observe missing interfaces**

Run: `pytest -q tests/test_metadata_profiles.py`

Expected: collection or import failure for `metadata_profiles`.

- [ ] **Step 3: Implement the closed metadata registry**

```python
METADATA_MODES = {"preserve", "strip", "simulate_iphone", "simulate_mobile"}

def normalize_metadata_mode(mode: str) -> str:
    normalized = "simulate_mobile" if mode == "spoof" else mode
    if normalized not in METADATA_MODES:
        raise ValueError("unsupported_metadata_mode")
    return normalized

def resolve_metadata_profile(mode: str, seed: int | None = None,
                             include_location: bool = False) -> dict:
    mode = normalize_metadata_mode(mode)
    if mode in {"preserve", "strip"}:
        return {"origin": "original" if mode == "preserve" else "removed"}
    rng = random.Random(seed) if seed is not None else secrets.SystemRandom()
    devices = IPHONE_DEVICES if mode == "simulate_iphone" else MOBILE_DEVICES
    profile = coherent_profile(rng.choice(devices), rng)
    profile["origin"] = "simulated"
    if not include_location:
        profile.pop("latitude", None)
        profile.pop("longitude", None)
        profile.pop("city", None)
    return profile
```

- [ ] **Step 4: Make metadata processing return evidence, not a boolean**

Update video and image metadata processors to accept the four modes, retain `spoof` only as an input alias, add synthetic QuickTime tags only for simulated profiles, and return a structured result. `preserve` performs a stream copy without deleting metadata. Persist no exact synthetic GPS values in user-facing output.

- [ ] **Step 5: Replace operational vocabulary and add regression scans**

The frontend labels must be exactly “Preservar informações”, “Remover informações”, “Perfil iPhone simulado”, and “Perfil de celular simulado”. Add a test scanning `frontend/index.html`, `frontend/js`, and active backend docstrings for the prohibited claims `Meta Ads`, `TikTok Ads`, `Google Ads`, `aprovado na plataforma`, and `engana a plataforma`.

- [ ] **Step 6: Run metadata and vocabulary tests**

Run: `pytest -q tests/test_metadata_profiles.py tests/test_operational_vocabulary.py && node tests/test_metadata_controls_frontend.js`

Expected: all pass.

---

### Task 2: Central CPU Audio Transform Registry

**Files:**
- Create: `backend/audio/transform_registry.py`
- Modify: `backend/audio/audio_perturb.py`
- Modify: `backend/audio/hv5_audio.py`
- Modify: `backend/audio/hv6_audio.py`
- Test: `tests/test_audio_transform_registry.py`
- Test: `tests/test_audio_signal_safety.py`

**Interfaces:**
- Produces: immutable `AudioTransformSpec` records.
- Produces: `resolve_audio_profile(profile: str, custom_modes: str = "", intensity: float | None = None) -> ResolvedAudioProfile`.
- Produces: `apply_audio_profile(input_wav: Path, output_wav: Path, profile: ResolvedAudioProfile, seed: int | None) -> AudioTransformReport`.
- Consumes: existing NumPy transform implementations through `AudioPerturber`.

- [ ] **Step 1: Write failing registry and signal-safety tests**

```python
def test_balanced_profile_resolves_to_stable_cpu_chain():
    profile = resolve_audio_profile("balanced")
    assert profile.cpu_only is True
    assert profile.modes == ("noise", "jitter", "psycho")
    assert 0.1 <= profile.intensity <= 1.0

def test_seed_makes_audio_output_reproducible(tmp_path):
    first = render_fixture(tmp_path, seed=17)
    second = render_fixture(tmp_path, seed=17)
    assert first.read_bytes() == second.read_bytes()
```

- [ ] **Step 2: Run tests and observe missing registry**

Run: `pytest -q tests/test_audio_transform_registry.py tests/test_audio_signal_safety.py`

Expected: import failure for `transform_registry`.

- [ ] **Step 3: Implement closed transform specifications and profiles**

```python
@dataclass(frozen=True)
class AudioTransformSpec:
    id: str
    admin_name: str
    user_name: str
    cpu_only: bool
    supports_multichannel: bool

PROFILE_MODES = {
    "gentle": ("psycho",),
    "balanced": ("noise", "jitter", "psycho"),
    "complete": ("noise", "jitter", "psycho", "pitch", "formant", "notch", "room"),
}
```

Reject unknown modes, deduplicate stable chains, and preserve `combined`/`all` as compatibility aliases only at the request boundary.

- [ ] **Step 4: Make existing audio modules consume the registry**

Replace local mode sets in HV5 and HV6 with calls to `resolve_audio_profile`. Keep their public contracts compatible while persisting the resolved profile, normalized modes, intensity, seed, and CPU-only flag.

- [ ] **Step 5: Add signal invariants**

Tests must verify finite samples, no values outside `[-1, 1]`, duration drift below one sample frame, channel-count preservation, and deterministic output for a supplied seed.

- [ ] **Step 6: Run audio tests**

Run: `pytest -q tests/test_audio_transform_registry.py tests/test_audio_signal_safety.py tests/test_audio_mode_normalization.py`

Expected: all pass.

---

### Task 3: Convert HV6 to CPU-Only Video and Audio

**Files:**
- Modify: `backend/core/execution_policy.py`
- Modify: `backend/attacks/hv6_attack.py`
- Modify: `backend/pipeline/hv6_pipeline.py`
- Modify: `backend/api/routes_process.py`
- Modify: `backend/pipeline/orchestrator.py`
- Modify: `packaging/model_manifest.json`
- Test: `tests/test_hv6_cpu_policy.py`
- Test: `tests/test_hv6_pipeline.py`
- Test: `tests/test_hv6_request.py`

**Interfaces:**
- Consumes: `resolve_audio_profile`, structured metadata processing, streaming reconstructor, CPU OpenCV detector.
- Produces: HV6 result payload with `execution.cpu_only`, `visual`, `audio`, `metadata`, `fallbacks`, and `validation` sections.

- [ ] **Step 1: Write failing CPU policy tests**

```python
def test_hv6_local_route_needs_no_accelerator_or_vram():
    report = {"client_type": "desktop", "memory_class_gib": 8,
              "disk_class_gib": 8, "ffmpeg": True,
              "accelerator": "none", "vram_class_gib": 0, "models": []}
    decision = recommend_route("hide_video_6", report, requested="local")
    assert decision["selected_route"] == "local"
    assert decision["local_supported"] is True
```

- [ ] **Step 2: Run focused HV6 tests and confirm the current GPU requirement fails**

Run: `pytest -q tests/test_hv6_cpu_policy.py tests/test_hv6_request.py`

Expected: local route is unavailable because the current profile requires an accelerator.

- [ ] **Step 3: Replace the HV6 execution profile**

Set HV6 requirements to 8 GiB memory, 8 GiB temporary disk, and FFmpeg. Remove accelerators, VRAM, and model artifacts. Increment `POLICY_VERSION` because routing semantics change.

- [ ] **Step 4: Make visual processing explicitly CPU-bound**

The HV6 attack factory must select OpenCV CPU backends only, expose `device: "cpu"` in diagnostics, and never call CUDA/MPS selection. Detector failure must set a structured fallback reason and apply the configured global fallback.

- [ ] **Step 5: Use structured audio and metadata results**

Resolve audio through the central registry, forward a deterministic seed, consume structured metadata output, and include validation evidence from ffprobe. Keep frame processing streaming.

- [ ] **Step 6: Remove HV6 GPU artifacts from packaging**

Remove HV6 membership from GPU model entries in `packaging/model_manifest.json`. Add a test asserting no manifest artifact lists HV6.

- [ ] **Step 7: Run HV6 regression tests**

Run: `pytest -q tests/test_hv6_cpu_policy.py tests/test_hv6_attack.py tests/test_hv6_pipeline.py tests/test_hv6_request.py tests/test_hv6_integration.py`

Expected: all pass on CPU with and without an audio stream.

---

### Task 4: Add CPU-Only HV7 Audio Pipeline and Explicit A/B Layouts

**Files:**
- Create: `backend/audio/hv7_audio.py`
- Create: `backend/pipeline/hv7_pipeline.py`
- Create: `backend/core/audio_media_io.py`
- Modify: `backend/api/routes_process.py`
- Modify: `backend/pipeline/orchestrator.py`
- Modify: `backend/core/execution_policy.py`
- Modify: `backend/auth/models.py`
- Modify: `backend/core/media_inspection.py`
- Test: `tests/test_hv7_request.py`
- Test: `tests/test_hv7_pipeline.py`
- Test: `tests/test_hv7_ab_layout.py`
- Test: `tests/test_hv7_integration.py`

**Interfaces:**
- Produces: `build_hv7_audio_config(config: dict) -> dict`.
- Produces: `build_ab_layout(reference_wav: Path, transformed_wav: Path, output_path: Path, layout: str) -> dict`.
- Produces: `run_hv7_pipeline(job, media_path: str, progress, manage_job_lifecycle=True) -> dict`.
- Consumes: central audio registry, structured metadata processing, FFmpeg/ffprobe.

- [ ] **Step 1: Write failing HV7 contract tests**

```python
def test_hv7_accepts_audio_contract_and_rejects_visual_fields():
    valid = ProcessRequest(video_id="audio-1", hide_mode="hide_video_7",
                           hv7_audio_profile="balanced")
    assert build_job_config(valid)["hide_mode"] == "hide_video_7"
    with pytest.raises(ValidationError):
        ProcessRequest(video_id="audio-1", hide_mode="hide_video_7",
                       hv7_audio_profile="balanced", hv6_visual_enabled=True)
```

- [ ] **Step 2: Run HV7 tests and confirm the module is unknown**

Run: `pytest -q tests/test_hv7_request.py tests/test_hv7_ab_layout.py`

Expected: validation/import failures.

- [ ] **Step 3: Add the narrow HV7 request contract**

Allow only `video_id`, `hide_mode`, execution fields, `hv7_audio_profile`, `hv7_audio_modes`, `hv7_audio_intensity`, `hv7_seed`, `hv7_ab_enabled`, `hv7_ab_layout`, `hv7_metadata_mode`, and `hv7_metadata_include_location`. Valid layouts are `dual_track`, `stereo_split`, and `discrete_4ch`.

- [ ] **Step 4: Implement file-bounded audio media I/O**

Use FFmpeg subprocesses and temporary files to inspect, extract, encode, remux, and validate audio. Inputs may be audio-only or video. For video inputs, copy the video stream and replace only audio. No subprocess may receive media bytes through Python memory buffers.

- [ ] **Step 5: Implement explicit A/B output**

`dual_track` writes two labeled audio streams; `stereo_split` maps reference to left and transformed to right; `discrete_4ch` writes duplicated A/B channel pairs. Reject layouts unsupported by the chosen output container. Generate a sidecar-compatible manifest dict containing stream indices, labels, channel layout, codec, seed, and checksums.

- [ ] **Step 6: Implement and route HV7**

Add HV7 to permissions, routing policy, request dispatch, result schema, and local pipeline. HV7 must never construct visual attacks or decode video frames.

- [ ] **Step 7: Run HV7 unit and integration tests**

Run: `pytest -q tests/test_hv7_request.py tests/test_hv7_pipeline.py tests/test_hv7_ab_layout.py tests/test_hv7_integration.py`

Expected: audio-only and video-with-audio fixtures pass ffprobe validation on CPU.

---

### Task 5: Capability-Scoped Worker Claims

**Files:**
- Modify: `backend/storage/job_repository.py`
- Modify: `backend/workers/runner.py`
- Modify: `backend/persistence/models.py`
- Modify: `backend/persistence/migrations/runner.py`
- Create: `backend/persistence/migrations/versions/0010_worker_capabilities.py`
- Modify: `deploy/systemd/hidevideo-worker@.service`
- Test: `tests/test_worker_capability_claims.py`
- Test: `tests/test_worker_runner.py`

**Interfaces:**
- Produces: `claim_next(worker_id: str, lease_seconds: int, allowed_modules: tuple[str, ...] | None = None)`.
- Produces: `WorkerCapabilities(worker_class: str, allowed_modules: tuple[str, ...], requires_gpu: bool)`.
- Consumes: persisted `jobs.config.hide_mode`, existing leases and heartbeat.

- [ ] **Step 1: Write failing claim isolation tests**

```python
def test_cpu_audio_worker_skips_video_job(database):
    create_job("video", "hide_video_6")
    create_job("audio", "hide_video_7")
    claimed = repository.claim_next("cpu-audio-1", 300,
                                    allowed_modules=("hide_video_7",))
    assert claimed.job_id == "audio"
```

- [ ] **Step 2: Run worker tests and observe signature failure**

Run: `pytest -q tests/test_worker_capability_claims.py tests/test_worker_runner.py`

Expected: `claim_next` rejects `allowed_modules`.

- [ ] **Step 3: Filter atomic claims by module capability**

Extend the existing `FOR UPDATE SKIP LOCKED` claim query with a JSON config `hide_mode` allowlist while preserving FIFO ordering, attempts, leases, and ownership guarantees. `None` retains legacy behavior for compatibility.

- [ ] **Step 4: Configure worker classes without forcing GPU**

Parse `WORKER_CLASS` into closed definitions: `cpu-video=(hide_video_2,hide_video_6)`, `cpu-audio=(hide_video_7)`, and `model-lab=(hide_video_1,hide_video_3,hide_video_4,hide_video_5,hide_image_1,hide_image_2)`. Configure `CUDA_VISIBLE_DEVICES` only for `model-lab` when a device index is supplied.

- [ ] **Step 5: Persist worker-class diagnostics**

Add `worker_class` to job result payloads and operational logs. The migration may add a nullable indexed `claimed_worker_class` column if query inspection shows JSON-only diagnostics cannot meet support needs; the migration must remain backward-compatible.

- [ ] **Step 6: Run worker and persistence tests**

Run: `pytest -q tests/test_worker_capability_claims.py tests/test_worker_runner.py tests/test_job_repository.py tests/test_migrations.py`

Expected: all pass, including two workers concurrently claiming different jobs.

---

### Task 6: Legacy Frontend HV6/HV7 Workflow

**Files:**
- Create: `frontend/js/audio-profiles.js`
- Create: `frontend/js/hv7.js`
- Create: `frontend/js/media-result-report.js`
- Modify: `frontend/js/hv6.js`
- Modify: `frontend/js/app.js`
- Modify: `frontend/js/admin-modules.js`
- Modify: `frontend/index.html`
- Modify: `frontend/css/styles.css`
- Modify: `frontend/service-worker.js`
- Test: `tests/test_hv6_frontend.js`
- Test: `tests/test_hv7_frontend.js`
- Test: `tests/test_media_result_report_frontend.js`
- Test: `tests/test_hv6_asset_versions.py`

**Interfaces:**
- Produces: `AudioProfiles.buildFields(values, prefix) -> object`.
- Produces: `HV7.buildHV7Fields(values) -> object` and `HV7.estimateHV7Time(input) -> object`.
- Produces: `MediaResultReport.render(result, role) -> string` with admin redaction boundaries.
- Consumes: runtime capabilities, authenticated role, backend result schema.

- [ ] **Step 1: Write failing frontend contract tests**

```javascript
test('HV7 exposes CPU-only audio fields and no visual fields', () => {
  const fields = HV7.buildHV7Fields({ profile: 'balanced', intensity: 35 });
  assert.equal(fields.hide_mode, 'hide_video_7');
  assert.equal(fields.execution_device, 'cpu');
  assert.equal(Object.keys(fields).some(key => key.includes('visual')), false);
});
```

- [ ] **Step 2: Run Node tests and confirm missing modules**

Run: `node tests/test_hv7_frontend.js && node tests/test_media_result_report_frontend.js`

Expected: module-not-found failures.

- [ ] **Step 3: Add HV6/HV7 cards and shared profile controls**

HV6 label: “Vídeo + áudio em CPU”. HV7 label: “Somente áudio em CPU”. Both expose Suave, Equilibrado, Completo, and Personalizado. User copy must describe observable transformations; admin-only blocks may show technical mode IDs, seed, codecs, fallbacks, and channel maps.

- [ ] **Step 4: Add metadata and A/B controls**

Use the four metadata labels from Task 1. HV7 optionally shows an “Experimento A/B de reprodução” disclosure with explicit layout descriptions and the downmix warning. No control claims different guaranteed perception by people and models.

- [ ] **Step 5: Add CPU estimates and result diagnostics**

Estimates use duration, resolution for HV6, sample rate/channels for HV7, profile multiplier, and A/B output cost. Result rendering lists validations and observed fallbacks. Technical names remain absent for non-admin users.

- [ ] **Step 6: Update cache versions and run frontend tests**

Run: `for f in tests/test_*frontend.js; do node "$f" || exit 1; done && node --check frontend/js/app.js && node --check frontend/js/hv6.js && node --check frontend/js/hv7.js && node --check frontend/service-worker.js`

Expected: all pass.

---

### Task 7: Integration, Security, and Local Runtime Verification

**Files:**
- Create: `tests/test_cpu_media_lab_integration.py`
- Modify: `docs/reports/2026-08-28-local-online-code-review.md`
- Modify: `requirements-dev.txt` only if test tooling is missing.

**Interfaces:**
- Consumes: complete HV6/HV7 APIs, worker capability routing, frontend assets, FFmpeg/ffprobe.
- Produces: verification evidence and an updated operational report.

- [ ] **Step 1: Add end-to-end fixtures and assertions**

Generate tiny deterministic fixtures through FFmpeg: video with audio, video without audio, mono WAV, stereo WAV, and 4-channel WAV. Assert positive duration, decodability, expected streams, metadata origin, stable seed behavior, and no GPU requirement.

- [ ] **Step 2: Run the complete Python suite in the production-like container**

Run:

```bash
docker run --rm \
  -e MODEL_OFFLINE_REQUIRED=0 \
  -e ADVERSARIAL_VIDEO_UPLOAD_DIR=/tmp/uploads \
  -e ADVERSARIAL_VIDEO_JOBS_DIR=/tmp/jobs \
  -e ADVERSARIAL_VIDEO_MODEL_DIR=/tmp/models \
  -v "$PWD:/work:ro" -w /work \
  --entrypoint sh hidevideo-local-local-web:latest \
  -lc 'pip install -q -r requirements-dev.txt && pytest -q -p no:cacheprovider'
```

Expected: zero failures.

- [ ] **Step 3: Run dependency and source integrity checks**

Run: `git diff --check`, Python `compileall` with a temporary pycache, Node syntax checks, and `pip-audit`. Expected: no syntax errors, whitespace errors, or known dependency vulnerabilities.

- [ ] **Step 4: Rebuild and verify the local backend**

Run: `docker-compose --env-file .env.local -f compose.local.yml up -d --build local-web`. Verify `/login`, authenticated `/`, `/js/hv6.js`, `/js/hv7.js`, and health endpoints return successful responses. Confirm no Next frontend container is running.

- [ ] **Step 5: Exercise the browser workflow**

Authenticate locally, upload one small fixture, select HV6 and HV7 in separate jobs, confirm estimates, process, download, and validate outputs with ffprobe. Record only filenames, sizes, durations, channels, and status; never credentials or media bytes.

- [ ] **Step 6: Audit the final diff and report limitations**

Search operational surfaces for prohibited platform claims, confirm output/tmp/backups/env files are excluded, and document any environment-dependent behavior. Do not create a commit, push, or deploy without explicit current authorization.
