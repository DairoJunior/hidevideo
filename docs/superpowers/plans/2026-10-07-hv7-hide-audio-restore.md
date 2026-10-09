# HV7 Hide Audio 5.1 Restore Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Restore the HV7 workflow that accepts one owned MP3 overlay, preserves the video soundtrack, and emits an AAC 5.1 result with the MP3 routed to LFE/subwoofer while retaining the current HV2 protection and editing controls.

**Architecture:** Keep `hide_video_7` as the public module id. Treat the video as the primary upload and the MP3 as a separately owned secondary upload. Validate both before queueing, stage the MP3 inside a bounded job workspace, run the existing HV2 protection/variation pipeline first, then atomically finalize each output with a dedicated FFmpeg 5.1 audio muxer.

**Tech Stack:** FastAPI/Pydantic, Python 3, FFmpeg/FFprobe, existing resumable uploads and worker storage, vanilla JavaScript, pytest, Node test runner.

**Spec:** Historical approved design in commit `f76f26f` (`docs/superpowers/specs/2026-10-06-hv7-hide-audio-design.md`). This plan restores that design while preserving the current branch’s HV2 editor, variation, download, and release-hash fixes.

## Global Constraints

- HV7 requires an owned, available, decodable `.mp3` secondary upload.
- One MP3 applies to every video and variation in the active batch.
- Output is one AAC 5.1 stream at 48 kHz: source stereo in FL/FR, silence in FC/SL/SR, filtered MP3 in LFE.
- MP3 is low-pass filtered at 120 Hz, looped or trimmed to video duration, and limited before encoding.
- `original` gain is 0 dB and administrator-only; normal users are forced to `attenuated` at -18 dB.
- Video is copied whenever possible; the final duration follows the video.
- Client requests contain upload ids only; public payloads never contain paths or object keys.
- A 5.1/LFE layer is never described as guaranteed inaudible or universally preserved by players.
- Existing HV2 protection and variation limits remain in force, including a maximum of five variations per input.

## Review Focus

- A renamed non-MP3 upload must be rejected by content facts, not only by its filename (Task 1).
- Cross-owner, unavailable, and deleted secondary uploads must fail before a job is queued (Task 1).
- A non-admin request attempting 0 dB must be normalized to -18 dB (Task 1).
- A video without source audio must still receive stereo silence plus the MP3 LFE layer (Task 3).
- A failed variation must not remove a validated base or successful variation from downloads (Task 4).

### Task 1: Closed request and secondary-upload contract

**Files:** `backend/api/routes_process.py`, `backend/api/routes_upload.py`, upload deletion/reference code, `tests/test_hv7_request.py`, `tests/test_upload_delete_api.py`.

- [ ] Add failing tests for required `hv7_audio_upload_id`, `hv7_lfe_gain_mode`, HV2 variation fields, owner/state/kind/MP3 validation, and admin gain normalization.
- [ ] Run the focused tests and confirm they fail for the missing contract.
- [ ] Add the closed HV7 fields and role-aware `build_job_config(request, *, is_admin=False)`; reject missing/unknown fields and normalize non-admin gain to `attenuated`.
- [ ] Resolve the secondary upload by owner, availability, `kind == "audio"`, `.mp3` filename, and validated audio facts; publish it with distributed jobs and include it in active-reference deletion checks.
- [ ] Run `venv/bin/pytest -q tests/test_hv7_request.py tests/test_upload_delete_api.py tests/test_audio_upload_contract.py`.

### Task 2: Stage both inputs locally and on workers

**Files:** `backend/workers/runner.py`, `backend/api/routes_process.py`, capability declarations, `tests/test_worker_runner.py`, `tests/test_worker_capability_claims.py`.

- [ ] Add failing tests proving HV7 downloads the primary and secondary objects into a fresh workspace and that `cpu-video` owns HV7 while `cpu-audio` does not.
- [ ] Stage the MP3 at a private workspace path such as `hide-audio.mp3`, inject it only into the in-memory job config, and remove it during cleanup.
- [ ] Ensure local execution resolves the owned MP3 before pipeline execution and distributed retries never reuse a stale path.
- [ ] Run worker, capability, and storage-flow tests.

### Task 3: Construct and validate AAC 5.1 audio

**Files:** create `backend/audio/hide_audio_51.py`; modify `backend/core/audio_media_io.py`; add `tests/test_hide_audio_51.py` and real-media HV7 integration tests.

- [ ] Add failing command-builder tests for source FL/FR, MP3 LFE, 120 Hz low-pass, 0/-18 dB gain, limiter, AAC, 48 kHz, six channels, and no `-shortest`.
- [ ] Implement `build_hide_audio_command`, `apply_hide_audio_51`, and `validate_hide_audio_51` with argument arrays and an atomic temporary output.
- [ ] Generate stereo silence when the source has no audio; loop/trim the MP3 to video duration; map channels explicitly to `5.1`.
- [ ] Add integration checks for duration, AAC codec, six channels, `5.1` layout, decodable video, and measurable LFE energy in both gain modes.
- [ ] Run the focused FFmpeg tests and keep the existing standard skip behavior when FFmpeg is unavailable.

### Task 4: Compose HV2 protection, edits, and Hide Audio

**Files:** `backend/pipeline/hv7_pipeline.py`, `backend/pipeline/orchestrator.py`, `backend/video_variations/pipeline.py`, `backend/workers/runner.py`, `tests/test_hv7_pipeline.py`, variation tests.

- [ ] Add failing ordering tests for protect base → create variations → reapply HV2 → apply Hide Audio to base and every successful variation.
- [ ] Replace the old audio-only HV7 pipeline with the Hide Audio composition while preserving partial-success semantics and artifact naming.
- [ ] Ensure the base is validated before job completion and failed variations are excluded from bundles without deleting successful artifacts.
- [ ] Run all HV2/HV7 pipeline and variation integration tests.

### Task 5: Restore the frontend MP3 flow and result view

**Files:** `frontend/index.html`, `frontend/js/hv7.js`, `frontend/js/app.js`, `frontend/js/upload.js`, `frontend/js/process-request.js`, `frontend/css/styles.css`, `frontend/service-worker.js`, frontend tests.

- [ ] Add failing tests for an MP3-only secondary dropzone, upload/replace/remove state, batch reuse, required-before-process validation, gain visibility by role, and request construction.
- [ ] Add the MP3 upload using the existing resumable transport and keep its id separate from the primary `video_id`.
- [ ] Replace the old HV7 laboratory controls with the Hide Audio panel, shared HV2 protection/editing controls, review summary, and accurate 5.1/LFE copy.
- [ ] Restore the compact HV7 success view with base/variation downloads and reduced-motion support, without promising inaudibility.
- [ ] Recompute asset hashes, update the service-worker cache, run the frontend contract matrix, Node tests, and release verifier.

### Task 6: Release and verify

- [ ] Run the complete Python suite and all Node tests.
- [ ] Sync backend and frontend to `/opt/hidevideo`, refresh the web container, and verify `/health/ready`.
- [ ] Verify the deployed container contains the MP3 upload contract, 5.1 muxer, HV2+Hide Audio ordering, and versioned frontend assets.
- [ ] Perform a browser smoke test with a short video containing audio plus an MP3, then inspect the result’s stream layout and download actions.
