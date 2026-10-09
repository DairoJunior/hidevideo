# GPU-assisted HV2/HV7 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Route HV2/HV7 work to a capability-scoped GPU worker and use NVENC when available while preserving the Contabo CPU fallback and reporting what actually ran.

**Architecture:** The existing lease/claim protocol remains the control-plane contract. A new `gpu-video` capability class claims only HV2/HV7, while `cpu-video` remains a fallback. A small FFmpeg encoder-selection module probes the worker's encoder availability and keeps the current `libx264` behavior when NVENC cannot be used. Pipeline results carry the selected encoder and worker metadata.

**Tech Stack:** Python, SQLAlchemy/PostgreSQL lease repository, FFmpeg CLI, existing worker runner, pytest.

**Spec:** `docs/superpowers/specs/2026-10-08-gpu-assisted-media-design.md`

## Global Constraints

- GPU acceleration is capability-based and opt-in; never promise acceleration from a CPU-only VPS.
- `cpu-video` remains valid for HV2/HV7 and must retain the existing output behavior.
- NVENC is selected only after a real availability probe; otherwise use `libx264`.
- HV7 audio finalization continues to copy the already-rendered video stream and encode only the requested 5.1 AAC audio.
- No new third-party Python dependency.
- Preserve unrelated user-owned frontend and deployment changes in the working tree.

## Review Focus

- A GPU worker must never claim HV1/HV3/HV4/HV5 model jobs; pin this in capability tests (Task 1).
- A missing `h264_nvenc` encoder must deterministically fall back to `libx264` (Task 2).
- A GPU-selected job must not silently claim success while reporting CPU encoding (Task 2/3).
- HV7's final mux must still use video stream copy and retain the selected base encoder metadata (Task 3).
- Existing CPU worker CLI invocations and closed-class tests must remain compatible (Task 1/4).

---

### Task 1: Add the GPU video worker capability and CLI contract

**Files:**
- Modify: `backend/workers/runner.py` in `_WORKER_CLASSES` and worker environment setup.
- Modify: `backend/workers/cli.py` in the `--worker-class` choices.
- Test: `tests/test_worker_capability_claims.py` and `tests/test_worker_runner.py`.

**Interfaces:**
- Produces `resolve_worker_capabilities("gpu-video") -> WorkerCapabilities(worker_class="gpu-video", allowed_modules=("hide_video_2", "hide_video_7"), requires_gpu=True)`.
- Consumes the existing `claim_next(..., allowed_modules, worker_class)` contract; no database migration.

- [ ] **Step 1: Write the failing tests**

  Add tests asserting the new capability, GPU requirement, closed allowlist, CLI choice, and CUDA visibility behavior. The tests must also assert that `model-lab` still owns model modules and `cpu-video` still owns its existing fallback modules.

- [ ] **Step 2: Run the focused tests to verify they fail**

  Run: `venv/bin/pytest -q tests/test_worker_capability_claims.py tests/test_worker_runner.py`
  Expected: failures for the missing `gpu-video` capability/CLI contract.

- [ ] **Step 3: Implement the minimal capability change**

  Add `gpu-video` to `_WORKER_CLASSES` with only HV2/HV7 and `requires_gpu=True`; add it to CLI choices. Keep the existing environment setup and readiness behavior so the class receives `CUDA_VISIBLE_DEVICES` and model preparation only through the established GPU path.

- [ ] **Step 4: Run the focused tests to verify they pass**

  Run: `venv/bin/pytest -q tests/test_worker_capability_claims.py tests/test_worker_runner.py`
  Expected: PASS.

- [ ] **Step 5: Commit**

  ```bash
  git add backend/workers/runner.py backend/workers/cli.py tests/test_worker_capability_claims.py tests/test_worker_runner.py
  git commit -m "feat: add gpu video worker capability"
  ```

### Task 2: Add safe FFmpeg encoder selection with an NVENC path

**Files:**
- Create: `backend/core/ffmpeg_encoder.py` with `select_video_encoder(*, gpu_enabled: bool, runner=...) -> str` and `encoder_metadata(...) -> dict`.
- Modify: `backend/pipeline/hv2_delivery.py` at the FFmpeg command construction site.
- Modify: `backend/video_variations/static_cover.py` at its video-render command construction site if the same encode path is used for variations.
- Test: `tests/test_ffmpeg_encoder.py`, `tests/test_hv2_delivery.py`, and the relevant static-cover test.

**Interfaces:**
- `select_video_encoder` returns exactly `"h264_nvenc"` or `"libx264"`.
- The probe runner accepts an argv list and returns `(returncode, stdout, stderr)` so tests can inject deterministic FFmpeg output.
- Pipeline command builders call the selector only when a GPU worker is active; CPU execution remains `libx264`.

- [ ] **Step 1: Write the failing tests**

  Cover: GPU enabled + `h264_nvenc` listed returns NVENC; GPU enabled + missing encoder returns `libx264`; GPU disabled never probes/returns NVENC; and the HV2/static-cover command contains the chosen encoder. Assert the fallback is observable in returned metadata.

- [ ] **Step 2: Run focused tests to verify they fail**

  Run: `venv/bin/pytest -q tests/test_ffmpeg_encoder.py tests/test_hv2_delivery.py`
  Expected: import/behavior failures because no selector exists and commands are hard-coded.

- [ ] **Step 3: Implement the selector and integrate commands**

  Probe `ffmpeg -hide_banner -encoders` once per process with a short timeout, recognize a line containing `h264_nvenc`, and return `libx264` on any probe error. Use an environment/config signal set by the GPU worker (for example `HIDEVIDEO_GPU_ACCELERATION=1`) so a CPU worker never probes into a false-positive host configuration. Add NVENC-specific options only where compatible with the existing command; preserve quality/audio mapping and all current validation flags.

- [ ] **Step 4: Run focused tests to verify they pass**

  Run: `venv/bin/pytest -q tests/test_ffmpeg_encoder.py tests/test_hv2_delivery.py`
  Expected: PASS.

- [ ] **Step 5: Commit**

  ```bash
  git add backend/core/ffmpeg_encoder.py backend/pipeline/hv2_delivery.py backend/video_variations/static_cover.py tests/test_ffmpeg_encoder.py tests/test_hv2_delivery.py
  git commit -m "feat: select nvenc when gpu video worker supports it"
  ```

### Task 3: Propagate encoder and worker diagnostics through HV2/HV7 results

**Files:**
- Modify: `backend/workers/runner.py` to expose GPU encoder intent to the pipeline and preserve metadata in the result payload.
- Modify: `backend/pipeline/hv7_pipeline.py` and `backend/pipeline/orchestrator.py` only where result dictionaries are assembled.
- Test: `tests/test_hv7_pipeline.py`, `tests/test_hv7_local_staging.py`, and a new `tests/test_gpu_result_metadata.py`.

**Interfaces:**
- Results include `worker_class` and `video_encoder` with values from Task 1/2.
- HV7 preserves `video_stream_copy=True` (or the repository's equivalent validation field) for the final audio mux.

- [ ] **Step 1: Write the failing tests**

  Assert a GPU worker run reports `worker_class="gpu-video"` and the actual encoder; assert a CPU fallback reports `libx264`; assert HV7's final mux metadata still records video stream copy and AAC 5.1 audio.

- [ ] **Step 2: Run focused tests to verify they fail**

  Run: `venv/bin/pytest -q tests/test_hv7_pipeline.py tests/test_hv7_local_staging.py tests/test_gpu_result_metadata.py`
  Expected: missing metadata failures.

- [ ] **Step 3: Implement metadata propagation**

  Set a worker-scoped environment/config flag before pipeline execution, let the pipeline include encoder metadata in its result, and have the runner add the claimed worker class without overwriting an explicit pipeline value. Keep the existing artifact upload and validation contract unchanged.

- [ ] **Step 4: Run focused tests to verify they pass**

  Run: `venv/bin/pytest -q tests/test_hv7_pipeline.py tests/test_hv7_local_staging.py tests/test_gpu_result_metadata.py`
  Expected: PASS.

- [ ] **Step 5: Commit**

  ```bash
  git add backend/workers/runner.py backend/pipeline/hv7_pipeline.py backend/pipeline/orchestrator.py tests/test_hv7_pipeline.py tests/test_hv7_local_staging.py tests/test_gpu_result_metadata.py
  git commit -m "feat: report actual media acceleration"
  ```

### Task 4: Document and verify deployment without changing billing or external accounts

**Files:**
- Modify: `.env.example` with `WORKER_CLASS=gpu-video` and `HIDEVIDEO_GPU_ACCELERATION=1` examples plus CPU fallback notes.
- Modify: `docs/superpowers/specs/2026-10-08-gpu-assisted-media-design.md` only if implementation constraints require clarification.
- Modify: `scripts/gerar_guia_completo.py` and `scripts/gerar_doc_modelos.py` to describe GPU video as optional acceleration, not CPU-only.
- Test: `tests/test_worker_cli.py` (create if absent) and the full worker/pipeline test subset.

**Interfaces:**
- Operators can start a separate GPU worker with `python -m backend.workers.cli --worker-id <id> --worker-class gpu-video --device-index 0`.
- Contabo remains the API/control plane; the GPU host must share PostgreSQL and object storage credentials.

- [ ] **Step 1: Write the failing documentation/CLI tests**

  Assert the CLI help contains `gpu-video`, the environment example names the worker class and acceleration flag, and generated guide source no longer claims HV2/HV7 have no GPU-capable route.

- [ ] **Step 2: Run focused tests to verify they fail**

  Run: `venv/bin/pytest -q tests/test_worker_cli.py`
  Expected: failures for the missing documentation/CLI contract.

- [ ] **Step 3: Implement the operator documentation and examples**

  Add the non-secret environment examples and a short runbook explaining that a real NVIDIA runtime/FFmpeg NVENC build is required; do not add tokens, API keys, RunPod automation, or billing changes.

- [ ] **Step 4: Run focused and regression tests**

  Run: `venv/bin/pytest -q tests/test_worker_cli.py tests/test_worker_capability_claims.py tests/test_execution_policy.py tests/test_hv7_pipeline.py tests/test_hv2_variation_pipeline.py` and `node --test tests/*.js`.
  Expected: PASS.

- [ ] **Step 5: Commit**

  ```bash
  git add .env.example scripts/gerar_guia_completo.py scripts/gerar_doc_modelos.py tests/test_worker_cli.py docs/superpowers/specs/2026-10-08-gpu-assisted-media-design.md
  git commit -m "docs: document gpu video worker deployment"
  ```

### Final Verification

- [ ] Run `venv/bin/pytest -q` and `node --test tests/*.js`.
- [ ] Confirm `git diff --check` is clean for this feature's changes.
- [ ] Confirm no deployment or account mutation was performed without a separate explicit request to publish the new worker.
