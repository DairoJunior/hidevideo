# HV7 Hide Audio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the old HV7 audio laboratory with a video workflow that applies HV2 protection and optional visual variations, then places one uploaded MP3 in the LFE channel of an AAC 5.1 track for the base video and every completed variation.

**Architecture:** Keep `hide_video_7` as the public module ID, but route its visual phase through the existing HV2 streaming and variation code. Treat the MP3 as a second owned upload, stage it inside each local or distributed job workspace, and apply an atomic FFmpeg 5.1 finalizer only after all visual transforms. Keep the browser contract narrow through a dedicated HV7 state module and render a compact HV7-only result view.

**Tech Stack:** Python 3, FastAPI, Pydantic v2, FFmpeg/FFprobe, PostgreSQL/R2 worker path, vanilla JavaScript, Node test runner, pytest.

**Spec:** `docs/superpowers/specs/2026-10-06-hv7-hide-audio-design.md`

## Global Constraints

- Preserve the public module identifier `hide_video_7` and the current visual design language.
- The processing order is HV2 protection → edits/variations → HV2 reapplication → Hide Audio 5.1 → validation.
- One owned MP3 is required and is reused across every video in the active batch.
- `original` means 0 dB and is administrator-only; ordinary users are forced to `attenuated`, which means -18 dB.
- Automatic and manual variations are limited to five per input video; ten inputs can yield at most sixty MP4 files including bases.
- Static Cover and Entry Blur stay in the same variation catalog as every other edit.
- The final audio stream is AAC 5.1 at 48 kHz with source stereo in FL/FR, uploaded MP3 in LFE, and silence in FC/SL/SR.
- The uploaded MP3 is low-pass filtered at 120 Hz, looped or trimmed to the video duration, and limited before encoding.
- An LFE track must never be described as guaranteed inaudible, invisible, or accepted by an external platform.
- Ordinary HV7 results hide comparison panels, model evidence, JSON export, and technical processing cards.
- All client fields are closed, all upload identifiers are owner-scoped, and no public payload may contain an object key or filesystem path.

## Review Focus

- A renamed non-MP3 file with MP3 extension must be rejected before a job is queued; Task 1 pins media-kind, extension, and probe facts.
- A non-admin who submits `hv7_lfe_gain_mode: "original"` must receive stored `attenuated`; Task 1 pins the server-side normalization.
- A distributed retry must download both inputs into the new bounded workspace and never reuse a stale secondary path; Task 2 pins workspace staging.
- A video with no source audio must still produce valid AAC 5.1 using stereo silence plus the uploaded LFE; Task 3 pins the silent-source FFmpeg graph.
- A partial variation failure must leave the validated base and successful variations downloadable while excluding failed files from the ZIP; Task 4 pins partial-success finalization.

---

### Task 1: Closed HV7 Request and Owned Secondary Upload

**Files:**
- Modify: `backend/api/routes_process.py`
- Modify: `backend/api/routes_upload.py`
- Test: `tests/test_hv7_request.py`
- Test: `tests/test_upload_delete_api.py`

**Interfaces:**
- Consumes: `file_store.get_file(upload_id) -> dict | None`, `User.is_admin`, and the existing HV2 variation catalog.
- Produces: `ProcessRequest.hv7_audio_upload_id: Optional[str]`, `ProcessRequest.hv7_lfe_gain_mode: Literal["original", "attenuated"]`, `resolve_hv7_audio_upload(upload_id, user) -> dict`, and `upload_is_referenced(upload_id) -> bool`.

- [ ] **Step 1: Replace the old HV7 request tests with failing closed-contract tests**

```python
def test_hv7_requires_mp3_and_accepts_hv2_variations():
    request = ProcessRequest(
        video_id="video-1", hide_mode="hide_video_7",
        hv7_audio_upload_id="audio-1", hv7_lfe_gain_mode="attenuated",
        hv2_variation_mode="automatic", hv2_variation_count=5,
    )
    config = build_job_config(request, is_admin=False)
    assert config["hv7_audio_upload_id"] == "audio-1"
    assert config["hv2_variation_count"] == 5


def test_non_admin_gain_is_forced_to_attenuated():
    request = ProcessRequest(
        video_id="video-1", hide_mode="hide_video_7",
        hv7_audio_upload_id="audio-1", hv7_lfe_gain_mode="original",
    )
    assert build_job_config(request, is_admin=False)["hv7_lfe_gain_mode"] == "attenuated"
    assert build_job_config(request, is_admin=True)["hv7_lfe_gain_mode"] == "original"
```

Add route tests that mock an owned available `track.mp3` with `kind="audio"` and decodable `media_facts`, then assert 404 for a foreign upload, 400 for `track.wav`, and 400 for a video-kind upload renamed to `.mp3`.

- [ ] **Step 2: Run the request and deletion tests to verify failure**

Run: `pytest -q tests/test_hv7_request.py tests/test_upload_delete_api.py`

Expected: FAIL because the new HV7 fields, role-aware config builder, and secondary-reference deletion guard do not exist.

- [ ] **Step 3: Implement the narrow request and ownership contract**

Replace the old `hv7_audio_profile`, A/B, seed, and metadata fields with:

```python
hv7_audio_upload_id: Optional[str] = None
hv7_lfe_gain_mode: Literal["original", "attenuated"] = "attenuated"
```

Require a non-empty `hv7_audio_upload_id` in an after-validator only when
`hide_mode == "hide_video_7"`. Allow the HV2 protection and variation fields
for both `hide_video_2` and `hide_video_7`, keep `_HV7_ALLOWED_FIELDS`
explicit, and make configuration construction role-aware:

```python
def build_job_config(request: ProcessRequest, *, is_admin: bool = False) -> dict:
    config = request.model_dump()
    if request.hide_mode == "hide_video_7" and not is_admin:
        config["hv7_lfe_gain_mode"] = "attenuated"
    if request.hv2_variation_mode != "none":
        config["_hv2_variation_seed"] = secrets.randbits(63)
    return normalize_profile_config(_narrow_module_config(request.hide_mode, config))
```

Resolve the secondary upload before creating a job. Require the same owner unless admin, `state == "available"`, `kind == "audio"`, `.mp3` filename, and probed audio facts. Publish both primary and secondary uploads when distributed workers are enabled. Extend resumable deletion reference checks to inspect active job configs for `hv7_audio_upload_id`.

- [ ] **Step 4: Run the focused tests to verify the contract passes**

Run: `pytest -q tests/test_hv7_request.py tests/test_upload_delete_api.py tests/test_audio_upload_contract.py`

Expected: PASS, including the renamed-file, cross-owner, unavailable-upload, and gain-escalation cases.

- [ ] **Step 5: Commit the contract**

```bash
git add backend/api/routes_process.py backend/api/routes_upload.py tests/test_hv7_request.py tests/test_upload_delete_api.py
git commit -m "feat: secure HV7 secondary audio contract"
```

### Task 2: Stage Both Inputs on Local and Distributed Workers

**Files:**
- Modify: `backend/api/routes_process.py`
- Modify: `backend/workers/runner.py`
- Test: `tests/test_worker_runner.py`
- Test: `tests/test_worker_capability_claims.py`

**Interfaces:**
- Consumes: persisted `job.config["hv7_audio_upload_id"]` from Task 1.
- Produces: private in-memory `job.config["_hv7_audio_path"]: str` pointing to `job.job_dir / "hide-audio.mp3"`; `cpu-video` claims HV7 and `cpu-audio` no longer does.

- [ ] **Step 1: Write failing staging and capability tests**

```python
def test_hv7_worker_downloads_secondary_audio_into_workspace(tmp_path):
    job = hv7_job(config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio-2"})
    observed = {}
    runner = build_runner(job, tmp_path, pipeline=lambda received, source, workspace: (
        observed.update(audio=received.config["_hv7_audio_path"]),
        write_output(workspace),
    )[1])
    assert runner.run_once() is True
    assert Path(observed["audio"]).name == "hide-audio.mp3"
    assert runner.store.downloaded_keys == ["primary.mp4", "secondary.mp3"]


def test_hv7_moves_from_cpu_audio_to_cpu_video():
    assert "hide_video_7" in resolve_worker_capabilities("cpu-video").allowed_modules
    assert "hide_video_7" not in resolve_worker_capabilities("cpu-audio").allowed_modules
```

Also assert that missing secondary object metadata fails before the pipeline callback and that a second run uses a different job workspace.

- [ ] **Step 2: Run worker tests to verify failure**

Run: `pytest -q tests/test_worker_runner.py tests/test_worker_capability_claims.py`

Expected: FAIL because the runner downloads only `job.video_id` and `cpu-audio` still owns HV7.

- [ ] **Step 3: Implement bounded secondary staging**

Add one closed helper in `WorkerRunner`:

```python
def _stage_hv7_audio(self, job, workspace: Path) -> None:
    if job.config.get("hide_mode") != "hide_video_7":
        return
    upload_id = str(job.config["hv7_audio_upload_id"])
    record = self.uploads.get(upload_id)
    if not record or not record.get("object_key"):
        raise FileNotFoundError("hv7_secondary_audio_missing")
    destination = workspace / "hide-audio.mp3"
    self.store.download_file(record["object_key"], destination)
    job.config["_hv7_audio_path"] = str(destination)
```

Call it after the primary download and before lease renewal/pipeline execution. For local execution, resolve the owned secondary upload inside `_run_pipeline_sync`, set `_hv7_audio_path` immediately before `run_pipeline`, and remove it in `finally`. Move `hide_video_7` into the `cpu-video` allowlist.

- [ ] **Step 4: Run the worker tests to verify staging and cleanup**

Run: `pytest -q tests/test_worker_runner.py tests/test_worker_capability_claims.py tests/test_r2_media_flow.py`

Expected: PASS with two downloads for HV7, one download for every other module, and no surviving workspace after completion.

- [ ] **Step 5: Commit worker routing**

```bash
git add backend/api/routes_process.py backend/workers/runner.py tests/test_worker_runner.py tests/test_worker_capability_claims.py
git commit -m "feat: stage HV7 audio on cpu video workers"
```

### Task 3: Build and Validate the AAC 5.1 Hide Audio Track

**Files:**
- Create: `backend/audio/hide_audio_51.py`
- Modify: `backend/core/audio_media_io.py`
- Test: `tests/test_hide_audio_51.py`
- Test: `tests/test_hv7_integration.py`

**Interfaces:**
- Consumes: `video_path: Path`, `mp3_path: Path`, `destination: Path`, and gain mode.
- Produces: `apply_hide_audio_51(video_path, mp3_path, destination, gain_mode) -> dict` and `validate_hide_audio_51(video_path, output_path) -> dict`.

- [ ] **Step 1: Write failing FFmpeg command and real-media tests**

```python
def test_command_maps_source_stereo_and_mp3_lfe():
    command = build_hide_audio_command(
        Path("video.mp4"), Path("layer.mp3"), Path("result.mp4"), "attenuated",
        source_has_audio=True,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert "lowpass=f=120" in graph
    assert "volume=-18dB" in graph
    assert "FL=" in graph and "FR=" in graph and "LFE=" in graph
    assert command[command.index("-c:a") + 1] == "aac"
    assert "-shortest" not in command


def test_silent_source_uses_generated_stereo_silence():
    command = build_hide_audio_command(
        Path("silent.mp4"), Path("layer.mp3"), Path("result.mp4"), "original",
        source_has_audio=False,
    )
    assert "anullsrc=channel_layout=stereo:sample_rate=48000" in " ".join(command)
```

The integration test generates two-second fixtures with FFmpeg, runs both gain modes and the silent-source case, then asserts one AAC stream, six channels, `5.1` layout, duration within 100 ms of the video, decodable video, and non-zero LFE energy.

- [ ] **Step 2: Run the audio tests to verify failure**

Run: `pytest -q tests/test_hide_audio_51.py tests/test_hv7_integration.py`

Expected: FAIL because the dedicated 5.1 builder and validator do not exist.

- [ ] **Step 3: Implement atomic FFmpeg processing and validation**

Define:

```python
GAIN_DB = {"original": 0, "attenuated": -18}


def apply_hide_audio_51(
    video_path: Path, mp3_path: Path, destination: Path, gain_mode: str,
) -> dict:
    gain_db = GAIN_DB[gain_mode]
    temporary = destination.with_name(f".{destination.name}.hide-audio.tmp.mp4")
    command = build_hide_audio_command(
        video_path, mp3_path, temporary, gain_mode,
        source_has_audio=probe_has_audio(video_path),
    )
    run_ffmpeg(command, timeout_seconds=7200)
    report = validate_hide_audio_51(video_path, temporary)
    temporary.replace(destination)
    return {"gain_mode": gain_mode, "gain_db": gain_db, **report}
```

Use argument arrays only. The filter graph must resample the source stereo and MP3 mono to 48 kHz, apply `volume`, `lowpass=f=120`, `aloop` plus exact trim, `alimiter`, six-channel `join`, `-map 0:v:0`, `-c:v copy`, `-c:a aac`, and explicit video duration. Delete the temporary file on every failure.

- [ ] **Step 4: Run unit and real-media verification**

Run: `pytest -q tests/test_hide_audio_51.py tests/test_hv7_integration.py`

Expected: PASS on systems with FFmpeg; the integration test may skip only when the repository's standard FFmpeg availability helper reports no binary.

- [ ] **Step 5: Commit the audio engine**

```bash
git add backend/audio/hide_audio_51.py backend/core/audio_media_io.py tests/test_hide_audio_51.py tests/test_hv7_integration.py
git commit -m "feat: construct validated HV7 5.1 audio"
```

### Task 4: Compose HV2 Protection, Variations, and Hide Audio

**Files:**
- Modify: `backend/pipeline/orchestrator.py`
- Replace: `backend/pipeline/hv7_pipeline.py`
- Modify: `backend/video_variations/pipeline.py`
- Test: `tests/test_hv7_pipeline.py`
- Test: `tests/test_hv2_variation_media.py`
- Test: `tests/test_hv2_variation_batch_capacity.py`

**Interfaces:**
- Consumes: `_hv7_audio_path` from Task 2 and `apply_hide_audio_51` from Task 3.
- Produces: `complete_hv7_job(job, base_results, progress, manage_job_lifecycle) -> dict`; generalized `run_hv2_variations(..., output_module="hv2", defer_packaging=False)` and `package_variation_artifacts(job, results, output_module) -> dict`.

- [ ] **Step 1: Write failing ordering, naming, and partial-success tests**

```python
def test_hv7_orders_visual_variations_before_audio(monkeypatch, tmp_path):
    events = []
    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", lambda *args, **kwargs: protected_base(events, tmp_path))
    monkeypatch.setattr(hv7_pipeline, "run_hv2_variations", lambda *args, **kwargs: varied_outputs(events, tmp_path))
    monkeypatch.setattr(hv7_pipeline, "apply_hide_audio_51", lambda source, audio, target, mode: finalize(events, source, target))
    result = orchestrator.run_pipeline(hv7_job(tmp_path), "input.mp4", manage_job_lifecycle=False)
    assert events == ["protect-base", "edit", "reprotect", "audio-base", "audio-var01"]
    assert result["variations"][0]["filename"].endswith("-hv7-var01.mp4")


def test_partial_variation_failure_excludes_failed_file_from_bundle():
    result = complete_fixture_with_one_success_and_one_failure()
    assert result["variation_summary"]["state"] == "partial_success"
    assert zip_names(result) == ["approved_sale-hv7.mp4", "approved_sale-hv7-var01.mp4"]
```

Also cover `hv2_variation_mode="none"` to prove the base still receives Hide Audio, and five variations to prove all six outputs are finalized once.

- [ ] **Step 2: Run pipeline tests to verify failure**

Run: `pytest -q tests/test_hv7_pipeline.py tests/test_hv2_variation_media.py tests/test_hv2_variation_batch_capacity.py`

Expected: FAIL because HV7 still bypasses visual processing and uses its old audio-only pipeline.

- [ ] **Step 3: Implement the composed completion path**

In `orchestrator.run_pipeline`, let HV7 enter the same streaming visual branch as HV2 with an effective attack mode of `hide_video_2`; retain `results["hide_mode"] = "hide_video_7"`. Replace the early HV7 return with:

```python
if hide_mode in {"hide_video_2", "hide_video_7"}:
    base_results = _run_hv2_streaming_pipeline(
        job, video_path, config, {**attack_config, "hide_mode": "hide_video_2"},
        text_prompts, batch_size, progress, manage_job_lifecycle=False,
    )
    if hide_mode == "hide_video_7":
        return complete_hv7_job(job, base_results, publish_progress, manage_job_lifecycle)
    return _complete_hv2_job(job, base_results, publish_progress, manage_job_lifecycle)
```

Generalize variation filenames and ZIP names with `output_module`. Split final
artifact records and ZIP creation into `package_variation_artifacts`; normal
HV2 calls it immediately, while HV7 calls `run_hv2_variations` with
`defer_packaging=True`. Make the HV7 completion render/reprotect all variations
first, atomically finalize the base and each successful variation with
`apply_hide_audio_51`, validate them, and only then call
`package_variation_artifacts` so checksums and ZIP bytes describe final 5.1
files. Preserve the existing failure item for each unsuccessful variation.

- [ ] **Step 4: Run composed pipeline regression tests**

Run: `pytest -q tests/test_hv7_pipeline.py tests/test_hv2_variation_media.py tests/test_hv2_variation_batch_capacity.py tests/test_hv2_variation_reprotect.py tests/test_hv2_variation_manifest.py`

Expected: PASS with unchanged HV2 behavior and HV7 ordering/naming exactly as specified.

- [ ] **Step 5: Commit the composed pipeline**

```bash
git add backend/pipeline/orchestrator.py backend/pipeline/hv7_pipeline.py backend/video_variations/pipeline.py tests/test_hv7_pipeline.py tests/test_hv2_variation_media.py tests/test_hv2_variation_batch_capacity.py
git commit -m "feat: compose HV2 variations with Hide Audio"
```

### Task 5: Replace the HV7 Frontend with Hide Audio and Shared HV2 Controls

**Files:**
- Replace: `frontend/js/hv7.js`
- Modify: `frontend/js/process-request.js`
- Modify: `frontend/js/app.js`
- Modify: `frontend/index.html`
- Modify: `frontend/css/styles.css`
- Test: `tests/test_hv7_frontend.js`
- Test: `tests/test_hv7_frontend.py`
- Test: `tests/test_process_request_frontend.js`
- Test: `tests/test_hv2_variations_ui.js`

**Interfaces:**
- Consumes: existing resumable upload transport, `window.CURRENT_USER.role`, `HV2Variations`, and the shared HV2 DOM controls.
- Produces: `HV7.createState()`, `HV7.setAudioUpload(state, upload)`, `HV7.buildHV7Fields(state, hv2Fields, isAdmin)`, `HV7.validate(state)`, and `HV7.buildHV7Request(videoId, route, fields)`.

- [ ] **Step 1: Write failing role, upload-state, batch, and request tests**

```javascript
test('ordinary users cannot submit original gain', () => {
  const state = HV7.createState();
  HV7.setAudioUpload(state, { uploadId: 'audio-1', filename: 'layer.mp3', status: 'available' });
  state.gainMode = 'original';
  const fields = HV7.buildHV7Fields(state, hv2Fields(), false);
  assert.equal(fields.hv7_lfe_gain_mode, 'attenuated');
});

test('HV7 request carries one MP3 and the shared HV2 variation snapshot', () => {
  const request = HV7.buildHV7Request('video-1', 'auto', {
    hv7_audio_upload_id: 'audio-1', hv7_lfe_gain_mode: 'attenuated',
    hv2_variation_mode: 'automatic', hv2_variation_count: 5,
  });
  assert.deepEqual(request.hv2_variation_template_ids, []);
  assert.equal(request.hv2_variation_count, 5);
});
```

Markup tests must assert one MP3 drop zone, an admin-filtered gain selector, the active filename/status card, the route `Mídia original → Proteção visual → Áudio 5.1`, no old A/B/profile controls, and Static Cover/Entry Blur in the same catalog. A batch test must assert the frozen config reuses the same `hv7_audio_upload_id` for ten process requests.

- [ ] **Step 2: Run frontend tests to verify failure**

Run: `node --test tests/test_hv7_frontend.js tests/test_process_request_frontend.js tests/test_hv2_variations_ui.js && pytest -q tests/test_hv7_frontend.py`

Expected: FAIL because the old CPU audio-lab controls and contract remain.

- [ ] **Step 3: Implement the shared frontend flow**

Replace the HV7 panel with Step 3 Hide Audio upload/status and Step 4 visual protection/edit controls. Move the existing HV2 control block into a single shared section whose heading and process button are switched by active module rather than duplicating IDs. Keep the existing variation catalog unchanged, including `capa_estatica` and `blur_entrada`.

Use the existing resumable uploader with `accept="audio/mpeg,.mp3"`. Keep the process button disabled while status is `idle`, `uploading`, `failed`, or `removed`. Render the requested copy only after a successful upload, escape the filename, and show replace/remove actions. Place the gain selector inside the existing `<!--ADMIN-ONLY:START-->` boundary and still normalize it in JavaScript as defense in depth.

Update `ProcessRequest.buildLegacyRequest` so HV2-only fields are retained for HV7. During `_syncModeConfig`, read shared HV2 fields for both modules and merge the HV7 state. During batch processing, freeze one complete config before iterating through uploaded videos.

- [ ] **Step 4: Run frontend contract tests**

Run: `node --test tests/test_hv7_frontend.js tests/test_process_request_frontend.js tests/test_hv2_variations_ui.js tests/test_upload_validation_frontend.js && pytest -q tests/test_hv7_frontend.py tests/test_frontend_boundaries.py tests/test_batch_limit_frontend.py`

Expected: PASS for admin and ordinary rendered pages, upload replacement/removal, five-variation limit, and ten-video reuse.

- [ ] **Step 5: Commit the Hide Audio interface**

```bash
git add frontend/js/hv7.js frontend/js/process-request.js frontend/js/app.js frontend/index.html frontend/css/styles.css tests/test_hv7_frontend.js tests/test_hv7_frontend.py tests/test_process_request_frontend.js tests/test_hv2_variations_ui.js
git commit -m "feat: add HV7 Hide Audio workflow"
```

### Task 6: Deliver Compact HV7 Results and Stable Download Names

**Files:**
- Modify: `frontend/js/app.js`
- Modify: `frontend/index.html`
- Modify: `frontend/css/styles.css`
- Modify: `backend/api/routes_export.py`
- Test: `tests/test_hv7_frontend.js`
- Test: `tests/test_batch_card_download_frontend.py`
- Test: `tests/test_export_filename.py`

**Interfaces:**
- Consumes: `results.hide_mode`, `results.variations`, `variation_summary`, and existing export endpoints.
- Produces: `renderHV7Result(jobId, results) -> string` and filenames `approved_<stem>-hv7.mp4`, `approved_<stem>-hv7-varNN.mp4`, and `approved_<stem>-hv7-variations.zip`.

- [ ] **Step 1: Write failing compact-result and filename tests**

```javascript
test('HV7 result shows success and downloads without comparison clutter', () => {
  const html = HV7.renderResult('job-1', {
    hide_mode: 'hide_video_7',
    variations: [{ artifact_id: 'var01', state: 'completed', filename: 'approved_sale-hv7-var01.mp4' }],
    variation_summary: { bundle_state: 'completed' },
  });
  assert.match(html, /Vídeo processado com sucesso/);
  assert.match(html, /Baixar vídeo/);
  assert.match(html, /Baixar todos/);
  assert.doesNotMatch(html, /Humano vs\. IA|JSON|original.*processado/i);
});
```

```python
def test_hv7_export_names_extend_original_stem():
    assert build_export_filename("78", "hide_video_7") == "approved_78-hv7.mp4"
    assert build_export_filename("78", "hide_video_7", variation_index=1) == "approved_78-hv7-var01.mp4"
```

- [ ] **Step 2: Run result and export tests to verify failure**

Run: `node --test tests/test_hv7_frontend.js && pytest -q tests/test_batch_card_download_frontend.py tests/test_export_filename.py`

Expected: FAIL because HV7 still uses the generic comparison result and old laboratory badge.

- [ ] **Step 3: Implement the HV7-only result branch**

Branch before generic report/comparison rendering:

```javascript
if (resultMode === 'hide_video_7') {
  renderHV7Result(jobId, data.results);
  hideHV7TechnicalResultSections();
  return;
}
```

Render a large orange base download, compact variation links, a ZIP action only when `bundle_state === "completed"`, and concise failed-variation rows. Add a short success pulse and disable it under `@media (prefers-reduced-motion: reduce)`. Keep administrator diagnostics inside the existing admin-only report boundary and below downloads. Use the same compact actions inside completed batch cards.

- [ ] **Step 4: Run result regressions**

Run: `node --test tests/test_hv7_frontend.js tests/test_media_result_report_frontend.js && pytest -q tests/test_batch_card_download_frontend.py tests/test_export_filename.py tests/test_hv2_variation_exports.py`

Expected: PASS without changing HV2, image, or media-tools results.

- [ ] **Step 5: Commit compact delivery**

```bash
git add frontend/js/app.js frontend/index.html frontend/css/styles.css backend/api/routes_export.py tests/test_hv7_frontend.js tests/test_batch_card_download_frontend.py tests/test_export_filename.py
git commit -m "feat: simplify HV7 result downloads"
```

### Task 7: Cleanup, Release Contracts, and End-to-End Verification

**Files:**
- Modify: `backend/core/job_manager.py`
- Modify: `frontend/service-worker.js`
- Modify: deployment files identified by `rg -l 'cpu-audio|hide_video_7' docker-compose*.yml deploy scripts .github 2>/dev/null`
- Modify: `docs/operations/runtime-compatibility.md`
- Test: `tests/test_hv7_integration.py`
- Test: `tests/test_local_compose_contract.py`
- Test: `tests/test_service_worker_cache.js`

**Interfaces:**
- Consumes: completed Task 1–6 contracts.
- Produces: secondary-upload cleanup that respects active references, synchronized web/CPU-video deployment ownership, and a cache version that serves the new frontend.

- [ ] **Step 1: Add failing lifecycle and release tests**

Add tests proving expired HV7 jobs delete the primary upload but retain a shared MP3 while another pending job references it; delete the MP3 after its last job expires; assert the production CPU-video service claims HV7 and CPU-audio does not; assert the service-worker cache version changes and includes the updated HV7 assets.

- [ ] **Step 2: Run lifecycle and release tests to verify failure**

Run: `pytest -q tests/test_hv7_integration.py tests/test_local_compose_contract.py && node --test tests/test_service_worker_cache.js`

Expected: FAIL until secondary-reference cleanup, deployment routing, and cache version are updated.

- [ ] **Step 3: Implement reference-aware cleanup and rollout configuration**

Before deleting `job.config["hv7_audio_upload_id"]`, scan pending/processing jobs and completed jobs that have not expired. Delete the secondary upload only when no remaining job references it. Update the CPU-video worker module allowlist and remove HV7 from CPU-audio configuration everywhere. Document that web and CPU-video images must deploy the same commit and that old HV7 draft payloads fail closed.

- [ ] **Step 4: Run the complete automated verification matrix**

Run:

```bash
pytest -q
node --test tests/*.js
python scripts/check_frontend_release.py
docker compose config
```

Expected: all tests PASS, the frontend release check exits 0, and Compose renders without an HV7 CPU-audio claim. If the repository uses a different existing frontend-release command, use the exact command reported by `rg -n "frontend.*release|release.*frontend" Makefile package.json scripts tests` and record it in the verification commit.

- [ ] **Step 5: Perform the local browser smoke test**

Open the local app as an administrator and as an ordinary user. Verify: ten-video upload remains available; selecting HV7 shows MP3 upload; admin sees Original/Atenuado while ordinary user does not; the same MP3 remains selected for the batch; automatic count stops at five; Static Cover and Entry Blur are ordinary catalog entries; processing yields a valid base plus variations; the result page shows only the pulsing success and orange downloads for an ordinary user; downloaded names include `-hv7` and `-hv7-varNN`.

- [ ] **Step 6: Commit release hardening**

```bash
git add backend/core/job_manager.py frontend/service-worker.js docs/operations/runtime-compatibility.md tests/test_hv7_integration.py tests/test_local_compose_contract.py tests/test_service_worker_cache.js
git add docker-compose*.yml deploy scripts .github 2>/dev/null || true
git commit -m "chore: verify HV7 Hide Audio release"
```
