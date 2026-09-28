# HV4 Dual-ASR Pipeline and UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild HV4 so Text B is planned across audio windows, Whisper Base optimizes bounded candidates, Whisper/XLS-R validate the final encoded artifact, HV2 audio controls are shared, and results are compact and honest.

**Architecture:** A dedicated HV4 pipeline coordinates streaming audio extraction, deterministic shared transforms, target segmentation, bounded adaptive optimization, final mux/metadata processing and post-encode ASR evaluation. Recognizers are provided by the registry from the companion ASR plan and loaded sequentially. The legacy frontend sends a closed HV4 contract and renders a two-row public result with admin-only evidence.

**Tech Stack:** Python, NumPy, PyTorch, OpenAI Whisper Base, Transformers XLS-R CTC, FFmpeg/ffprobe, FastAPI/Pydantic, vanilla JavaScript, pytest, Node.

**Spec:** `docs/superpowers/specs/2026-08-29-hv4-dual-asr-metadata-audio-design.md`

## Global Constraints

- Complete `2026-08-30-asr-language-catalog-and-model-readiness.md` first.
- Complete `2026-08-30-unified-media-metadata.md` before integrating Task 3 so HV4 uses the final shared metadata service.
- Preserve unrelated working-tree changes; do not commit/push without authorization.
- Never run two local HV4 pipelines simultaneously or keep Whisper and XLS-R resident together.
- Keep human-audible A predominant; server-owned epsilon/time/step/attempt ceilings remain mandatory.
- Exact success is based only on post-encode normalized transcription; similarity never sets exact success.
- Missing XLS-R may be reported as unavailable but may not silently substitute another model.
- Output must be MP4/H.264/AAC, `yuv420p` when re-encoded, `faststart`, positive-duration and preserve audio.

---

## File Structure

- `backend/audio/asr_target_plan.py`: speech-aware B segmentation and exact aggregation.
- `backend/audio/asr_attack.py`: bounded single-window Whisper optimization primitives.
- `backend/pipeline/hv4_pipeline.py`: HV4 orchestration and structured result schema.
- `backend/core/audio_media_io.py`: reused streaming extraction/mux/probe utilities.
- `backend/pipeline/orchestrator.py`: thin dispatch into the dedicated pipeline.
- `backend/api/routes_process.py`: closed HV4 request contract.
- `frontend/js/hv4.js`: request/result mapping.
- `frontend/js/app.js`: HV4 state wiring and result rendering.
- `frontend/index.html`: shared audio controls inside HV4 and compact results shell.
- `frontend/css/styles.css`: compact table/admin disclosure styling.
- Focused tests under `tests/test_hv4_*` plus a real-media acceptance test.

### Task 1: Target planner and exact aggregation

**Files:**
- Create: `backend/audio/asr_target_plan.py`
- Create: `tests/test_hv4_target_plan.py`

**Interfaces:**
- Produces: `AudioWindow(index, start_sample, end_sample, speech_seconds)`.
- Produces: `TargetAssignment(window_index, target_text, target_tokens)`.
- Produces: `plan_target(text_b, windows, tokenizer) -> tuple[TargetAssignment, ...]`.
- Produces: `evaluate_target(assignments, transcripts) -> TargetEvaluation(exact, similarity, normalized_target, normalized_transcript, windows)`.

- [ ] **Step 1: Write failing segmentation tests**

```python
def test_target_segments_concatenate_to_b_and_skip_silence(tokenizer):
    windows = [AudioWindow(0, 0, 480000, 20.0), AudioWindow(1, 480000, 960000, 0.0), AudioWindow(2, 960000, 1440000, 10.0)]
    plan = plan_target("primeira frase. segunda frase curta", windows, tokenizer)
    assert [item.window_index for item in plan] == [0, 2]
    assert normalize_transcript(" ".join(item.target_text for item in plan)) == normalize_transcript("primeira frase. segunda frase curta")
```

- [ ] **Step 2: Run and verify failure**

Run: `python3 -m pytest tests/test_hv4_target_plan.py -q`

Expected: FAIL because the module does not exist.

- [ ] **Step 3: Implement proportional allocation with sentence preference**

Split normalized B into sentence units, then words; distribute words by each non-silent window's share of total speech duration. Never split a word and never assign text to a window with less than one second of detected speech.

- [ ] **Step 4: Implement conservative final evaluation**

```python
def evaluate_target(assignments, transcripts):
    rows = tuple(evaluate_window(a, transcripts.get(a.window_index, "")) for a in assignments)
    target = normalize_transcript(" ".join(row.target for row in rows))
    actual = normalize_transcript(" ".join(row.transcript for row in rows))
    return TargetEvaluation(exact=bool(target) and all(row.exact for row in rows) and actual == target, similarity=sequence_similarity(target, actual), normalized_target=target, normalized_transcript=actual, windows=rows)
```

- [ ] **Step 5: Run tests and diff check**

Run: `python3 -m pytest tests/test_hv4_target_plan.py tests/test_hv4_asr_attack.py -q && git diff --check -- backend/audio/asr_target_plan.py tests/test_hv4_target_plan.py`

Expected: PASS and no diff errors.

### Task 2: Adaptive Whisper optimization with early stopping

**Files:**
- Modify: `backend/audio/asr_attack.py`
- Create: `backend/audio/xlsr_refinement.py`
- Create: `tests/test_hv4_adaptive_attack.py`
- Create: `tests/test_hv4_xlsr_refinement.py`

**Interfaces:**
- Consumes: one `TargetAssignment` from Task 1.
- Produces: `AttackAttempt(epsilon, steps, loss, transcript, exact, similarity, waveform)`.
- Produces: `optimize_window(audio, assignment, adapter, schedule, ceilings, progress_callback) -> AttackAttempt`.
- Produces: `refine_window_ctc(audio, original, assignment, xlsr_adapter, whisper_baseline, ceilings) -> AttackAttempt`.

- [ ] **Step 1: Write failing schedule/early-stop tests using a fake optimizer**

```python
def test_adaptive_attack_stops_on_first_exact_decode():
    decoder = FakeDecoder(["quase", "texto b"])
    result = optimize_window(audio(), assignment("texto b"), decoder, schedule=[Attempt(0.01, 20, 0.002), Attempt(0.015, 40, 0.002)], ceilings=Ceilings(2, 60, 0.02))
    assert result.exact is True
    assert decoder.decode_calls == 2
```

- [ ] **Step 2: Refactor `run_asr_attack` into one bounded attempt**

Keep gradients only on `delta`, freeze model parameters, project into the attempt epsilon ball, decode every 20 steps and return best-by `(exact, similarity, -loss)`.

- [ ] **Step 3: Add the server-owned default schedule**

```python
DEFAULT_ADAPTIVE_SCHEDULE = (
    Attempt(epsilon=0.010, steps=80, learning_rate=0.002),
    Attempt(epsilon=0.015, steps=120, learning_rate=0.002),
    Attempt(epsilon=0.020, steps=180, learning_rate=0.0015),
)
DEFAULT_CEILINGS = Ceilings(max_attempts=3, max_elapsed_seconds=900, max_epsilon=0.020)
```

The request selects a named profile only; it cannot increase these values.

- [ ] **Step 4: Test exhaustion is a result, not a crash**

Assert an unmatched best candidate returns `exact=False`, attempt history and `budget_exhausted=True`.

- [ ] **Step 5: Add bounded optional XLS-R refinement**

`refine_window_ctc` runs only when XLS-R is installed, target characters encode successfully and the selected profile is `thorough`. Optimize delta with CTC loss plus an L2 distance penalty from the best Whisper waveform, clamp to the same server-owned epsilon ceiling, and stop early when XLS-R exactly decodes its assigned segment. Return the unmodified Whisper candidate with `skipped_reason` when prerequisites fail.

- [ ] **Step 6: Test that XLS-R refinement cannot regress outside ceilings**

Use fake differentiable CTC loss and assert the waveform shape is preserved, L-infinity stays at or below `0.020`, target-vocabulary failure returns `skipped_reason='target_unencodable'`, and the best Whisper candidate remains available for final comparison.

- [ ] **Step 7: Run focused tests**

Run: `python3 -m pytest tests/test_hv4_asr_attack.py tests/test_hv4_adaptive_attack.py tests/test_hv4_xlsr_refinement.py -q`

Expected: PASS.

### Task 3: Dedicated streaming HV4 pipeline and shared audio transforms

**Files:**
- Create: `backend/pipeline/hv4_pipeline.py`
- Modify: `backend/pipeline/orchestrator.py`
- Modify: `backend/core/audio_media_io.py`
- Modify: `backend/audio/audio_perturb.py`
- Create: `tests/test_hv4_pipeline.py`
- Modify: `tests/test_hv4_orchestrator.py`
- Modify: `tests/test_audio_signal_safety.py`

**Interfaces:**
- Consumes: target planner, adaptive optimizer, ASR adapters.
- Produces: `run_hv4(job, video_path, progress, manage_job_lifecycle=True) -> dict`.
- Produces result schema `hv4.schema_version=2` and `hv4.asr_evaluations` keyed by `whisper`/`xlsr`.

- [ ] **Step 1: Write a failing order-of-operations test**

```python
def test_shared_transform_precedes_optimizer_and_final_validation_follows_mux(events, fake_services):
    run_hv4(fake_job(audio_perturb=True), "input.mp4", progress=lambda *_: None, services=fake_services)
    assert events == ["extract", "shared_transform", "plan", "whisper_optimize", "unload_whisper", "xlsr_refine", "unload_xlsr", "mux", "probe", "whisper_validate", "unload_whisper", "xlsr_validate", "unload_xlsr"]
```

- [ ] **Step 2: Extract 16 kHz mono audio to a temporary file**

Use ffmpeg subprocess/file streaming; do not return media bytes. Probe input first and reject missing/zero-duration audio with `HV4StageError("inspect", "source_audio_missing")`.

- [ ] **Step 3: Apply the exact shared transform registry**

Read `audio_perturb`, `audio_mode`, `audio_intensity`, `audio_seed`; instantiate `AudioPerturber` once. Persist normalized modes and seed. The resulting waveform—not the original—is the optimizer input.

- [ ] **Step 4: Process windows sequentially and unload models**

Load Whisper Base for optimization, close it and invoke memory cleanup. If `thorough` refinement is ready, load XLS-R, refine and close it before mux. After mux, reload Whisper for final validation and close it before loading XLS-R for its final validation. Never retain both adapters in the same services object.

- [ ] **Step 5: Mux and validate the final artifact**

Use `-movflags +faststart`, AAC audio and source video stream-copy when H.264-compatible; otherwise H.264/yuv420p. `validate_output_media` must require file size > 0, positive duration, a decodable video stream and audio whenever the source had audio.

- [ ] **Step 6: Build versioned result evidence**

```python
result = {
  "schema_version": 2,
  "target_text": target_text,
  "language": language,
  "asr_evaluations": {
    "whisper": evaluation_to_payload(whisper_eval),
    "xlsr": evaluation_to_payload(xlsr_eval_or_unavailable),
  },
  "attempts": attempt_history,
  "audio_transform": transform_evidence,
  "media_validation": media_evidence,
}
```

- [ ] **Step 7: Run pipeline tests**

Run: `python3 -m pytest tests/test_hv4_pipeline.py tests/test_hv4_orchestrator.py tests/test_audio_signal_safety.py tests/test_media_safety.py -q`

Expected: PASS.

### Task 4: Closed HV4 API contract and persisted decisions

**Files:**
- Modify: `backend/api/routes_process.py`
- Modify: `backend/workers/runner.py`
- Modify: `backend/core/execution_policy.py`
- Modify: `tests/test_hv4_request.py`
- Modify: `tests/test_worker_runner.py`
- Modify: `tests/test_execution_policy.py`

**Interfaces:**
- Produces request fields: `hv4_target_text`, `hv4_language`, `hv4_primary_asr='whisper'`, `hv4_validation_asrs: list[str]`, `hv4_profile`, shared audio fields, normalized metadata fields.

- [ ] **Step 1: Add `_HV4_ALLOWED_FIELDS` and fail-closed tests**

Assert HV4 rejects `hv4_model='tiny'`, arbitrary repository/path fields, HV6/HV7 fields and client-supplied unbounded epsilon/step values.

- [ ] **Step 2: Replace legacy model/epsilon/steps fields**

```python
hv4_primary_asr: str = Field(default="whisper", pattern="^whisper$")
hv4_validation_asrs: list[str] = Field(default_factory=lambda: ["whisper", "xlsr"])
hv4_profile: str = Field(default="balanced", pattern="^(quick|balanced|thorough)$")
```

Validate language/model readiness before the job is catalogued. Target text is non-empty and bounded by the administrative byte setting, not the old 500-character browser limit.

- [ ] **Step 3: Preserve explicit local CPU routing**

Ensure HV4 can select `local` when cloud is unavailable and that worker capabilities advertise `whisper:base`/`xlsr:pt` only when verified artifacts exist.

- [ ] **Step 4: Run request/routing tests**

Run: `python3 -m pytest tests/test_hv4_request.py tests/test_execution_policy.py tests/test_worker_runner.py tests/test_execution_routing_api.py -q`

Expected: PASS.

### Task 5: HV4 frontend controls and compact two-model results

**Files:**
- Modify: `frontend/index.html`
- Modify: `frontend/js/hv4.js`
- Modify: `frontend/js/app.js`
- Modify: `frontend/css/styles.css`
- Modify: `frontend/service-worker.js`
- Modify: `tests/test_hv4_frontend.js`
- Modify: `tests/test_hv4_frontend.py`
- Modify: `tests/test_progress_visibility.py`

**Interfaces:**
- Consumes: language combobox from the ASR plan and result schema v2 from Task 3.
- Produces: `buildHV4Rows(result, isAdmin) -> {rows, technicalDetails}`.

- [ ] **Step 1: Write failing tests for shared audio and result removal**

Assert the HV4 section exposes all nine shared modes and intensity, the old six-card labels are absent, and the public rows are exactly Whisper and XLS-R.

- [ ] **Step 2: Move the shared audio panel into reusable markup/state**

HV4 uses the same `audio_perturb`, `audio_mode`, `audio_intensity` and seed semantics as HV2. Do not duplicate a second set of divergent mode buttons.

- [ ] **Step 3: Build the closed request**

```javascript
return {
  video_id: String(videoId), hide_mode: 'hide_video_4', execution_route: String(route || 'auto'),
  hv4_target_text: String(config.hv4_target_text).trim(), hv4_language: config.hv4_language,
  hv4_primary_asr: 'whisper', hv4_validation_asrs: config.hv4_validation_asrs,
  hv4_profile: config.hv4_profile, audio_perturb: Boolean(config.audio_perturb),
  audio_mode: config.audio_mode, audio_intensity: Number(config.audio_intensity),
  metadata_clean: Boolean(config.metadata_clean), metadata_mode: config.metadata_mode,
};
```

- [ ] **Step 4: Render the compact result table**

Rows show public model label, exact yes/no, integer similarity percent and status. Full transcript, SNR, L-infinity, timings, attempts, revisions and window rows live in `<details>` rendered only when `APP_STATE.user.role === 'admin'`.

- [ ] **Step 5: Keep progress/estimate responsive**

Show stage-specific progress and derive the estimate from duration, selected profile and installed validators. Label it as an estimate and recompute after upload metadata arrives.

- [ ] **Step 6: Run frontend tests**

Run: `node tests/test_hv4_frontend.js && node tests/test_service_worker_cache.js && python3 -m pytest tests/test_hv4_frontend.py tests/test_progress_visibility.py -q`

Expected: PASS.

### Task 6: Final encoded-artifact regression and acceptance

**Files:**
- Create: `tests/test_hv4_final_artifact.py`
- Modify: `scripts/real_media_acceptance.py`
- Create: `docs/reports/2026-08-30-hv4-dual-asr-acceptance.md`

- [ ] **Step 1: Add an ffmpeg-generated short fixture test**

Generate a two-second H.264/AAC MP4, run the pipeline with fake optimizer/adapters, then assert ffprobe reports positive duration, `video` and `audio` streams, H.264/AAC and `target_matched` derived from the final adapter transcript.

- [ ] **Step 2: Prove pre-encode match cannot become public success**

Use a fake adapter that returns B before mux and A after mux; assert public exact is false.

- [ ] **Step 3: Run complete affected suites**

Run: `python3 -m pytest tests/test_hv4_asr_attack.py tests/test_hv4_target_plan.py tests/test_hv4_adaptive_attack.py tests/test_hv4_pipeline.py tests/test_hv4_final_artifact.py tests/test_hv4_request.py tests/test_hv4_orchestrator.py -q`

Run: `node tests/test_hv4_frontend.js`

Expected: PASS.

- [ ] **Step 4: Run one user-owned short real-media acceptance job**

Use local CPU, Whisper Base and Portuguese XLS-R if installed. Record file, duration, route, audio transform, per-model transcript/exact/similarity, elapsed time, output probe and metadata evidence. Do not call partial similarity “success”.

- [ ] **Step 5: Review the local diff without committing**

Run: `git diff --check && git status --short`

Expected: clean diff syntax; no commit/push performed.
