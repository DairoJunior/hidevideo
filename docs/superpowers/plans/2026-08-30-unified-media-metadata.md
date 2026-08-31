# Unified Media Metadata Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give HV1-HV7 and Hide Image 1-2 one verified metadata contract for preserve, strip, simulated iPhone and simulated mobile profiles.

**Architecture:** A shared metadata service resolves one coherent profile per artifact, applies it through media-specific writers, and verifies the resulting metadata before success. Module-specific legacy fields are normalized at API boundaries. Public UI uses one shared control while administrator evidence records that simulated values are synthetic.

**Tech Stack:** Python, FFmpeg/ffprobe, Pillow, ExifTool when available, Pydantic, vanilla JavaScript, pytest, Node.

**Spec:** `docs/superpowers/specs/2026-08-29-hv4-dual-asr-metadata-audio-design.md`

## Global Constraints

- Preserve unrelated working-tree changes; do not commit/push without authorization.
- Simulation always strips original metadata first.
- Simulated GPS uses closed synthetic city coordinates and never user geolocation.
- Device, OS, encoder, date and location must form one coherent profile.
- Simulated origin is visible in administrator evidence.
- A metadata verification failure fails the artifact; it cannot silently return an unprocessed file.
- Existing `spoof` remains an input alias for `simulate_mobile` only during migration.

---

## File Structure

- `backend/core/metadata_profiles.py`: versioned modern device/location catalogue and deterministic resolver.
- `backend/core/media_metadata.py`: common contract, writers, verification and evidence.
- `backend/core/metadata_cleaner.py`: compatibility adapter for video callers.
- `backend/core/image_metadata.py`: compatibility adapter for image callers.
- `backend/api/routes_process.py`: one normalized request contract.
- `backend/pipeline/orchestrator.py`, `backend/pipeline/hv5_pipeline.py`, `backend/pipeline/hv6_pipeline.py`, `backend/pipeline/hv7_pipeline.py`: delegate only to the shared service.
- `frontend/js/metadata-controls.js`, `frontend/js/app.js`, `frontend/js/hv6.js`, `frontend/js/hv7.js`: shared request/presentation.
- Metadata unit/frontend/integration tests.

### Task 1: Versioned coherent profile catalogue

**Files:**
- Modify: `backend/core/metadata_profiles.py`
- Modify: `tests/test_metadata_profiles.py`

**Interfaces:**
- Produces: `MetadataProfile(profile_version, mode, origin, make, model, os_name, os_version, encoder, creation_time, city, latitude, longitude)` with optional device fields for preserve/strip dispositions.
- Produces: `resolve_metadata_profile(mode, seed=None, include_location=False, now=None) -> MetadataProfile`.

- [ ] **Step 1: Write failing coherence and coverage tests**

```python
def test_iphone_profile_uses_current_apple_family_and_coherent_os():
    profile = resolve_metadata_profile("simulate_iphone", seed=7, now=date(2026, 8, 30))
    assert profile.make == "Apple"
    assert profile.model in {"iPhone 17", "iPhone 17 Pro", "iPhone 17 Pro Max", "iPhone Air"}
    assert profile.os_name == "iOS"
    assert profile.profile_version == "2026.08"

def test_mobile_locations_are_from_closed_allowlist():
    allowed = {item.city for item in SIMULATED_LOCATIONS}
    for seed in range(100):
        assert resolve_metadata_profile("simulate_mobile", seed=seed, include_location=True).city in allowed
```

- [ ] **Step 2: Replace independent dictionaries with typed families**

Represent Apple, Google, Samsung and Xiaomi families with valid OS/encoder combinations. Include major-city anchors from the approved United States, Canada, United Kingdom, Western Europe, Japan, Australia, Singapore, Brazil, Chile, Uruguay, Argentina, Mexico, Panama and Costa Rica list.

- [ ] **Step 3: Resolve one seeded profile atomically**

Use `secrets.SystemRandom` without a seed and `random.Random(seed)` with a seed. Apply coordinate jitter within ±0.005 degrees only after selecting one allow-listed city.

- [ ] **Step 4: Run profile tests**

Run: `python3 -m pytest tests/test_metadata_profiles.py -q`

Expected: PASS.

### Task 2: Shared apply-and-verify service

**Files:**
- Create: `backend/core/media_metadata.py`
- Modify: `backend/core/metadata_cleaner.py`
- Modify: `backend/core/image_metadata.py`
- Create: `tests/test_media_metadata_service.py`
- Modify: `tests/test_image_metadata.py`

**Interfaces:**
- Produces: `apply_metadata(source: Path, destination: Path, kind: Literal['video','image'], mode: str, seed: int | None, include_location: bool) -> MetadataEvidence`.
- Produces: `MetadataEvidence(success, mode, profile_origin, profile_version, injected_fields, removed_fields, verification)`.

- [ ] **Step 1: Write failing strip-first and verification tests**

```python
def test_simulation_strips_original_tags_before_injecting(tmp_path, tagged_video, runner):
    evidence = apply_metadata(tagged_video, tmp_path / "out.mp4", "video", "simulate_iphone", seed=1, include_location=False, runner=runner)
    assert "-map_metadata" in runner.commands[0]
    assert "-1" in runner.commands[0]
    assert "REAL-GPS" not in evidence.verification.serialized_tags
    assert evidence.profile_origin == "simulated"
```

- [ ] **Step 2: Implement video writers**

For `preserve`, map every stream and metadata. For `strip`, use `-map_metadata -1` and verify prohibited tags are absent. For simulation, combine strip and injection in one atomic temporary output, then verify make/model/software/date/optional location match the resolved profile.

- [ ] **Step 3: Implement image writers**

Use Pillow PNG/JPEG metadata APIs or ExifTool where necessary, preserving pixels. Strip removes original textual/EXIF/GPS fields; simulation writes the shared profile fields and a synthetic-origin tag that is kept out of ordinary user display.

- [ ] **Step 4: Make destination promotion atomic**

Write beside destination with a unique `.metadata-tmp` name; validate; use `os.replace` only after success. On failure remove only that temporary file and leave the prior destination intact.

- [ ] **Step 5: Keep old functions as adapters**

`process_metadata()` and image helpers call `apply_metadata()` and translate `MetadataEvidence` to their legacy dictionary shape until all callers migrate.

- [ ] **Step 6: Run service tests**

Run: `python3 -m pytest tests/test_media_metadata_service.py tests/test_metadata_profiles.py tests/test_image_metadata.py -q`

Expected: PASS.

### Task 3: Normalize every processing module onto the service

**Files:**
- Modify: `backend/api/routes_process.py`
- Modify: `backend/pipeline/orchestrator.py`
- Modify: `backend/pipeline/hv5_pipeline.py`
- Modify: `backend/pipeline/hv6_pipeline.py`
- Modify: `backend/pipeline/hv7_pipeline.py`
- Create: `tests/test_metadata_all_modules.py`
- Modify: `tests/test_hv5_pipeline.py`
- Modify: `tests/test_hv6_pipeline.py`
- Modify: `tests/test_hv7_pipeline.py`

**Interfaces:**
- Consumes: `apply_metadata()` from Task 2.
- Produces: `normalize_metadata_request(request: ProcessRequest) -> MetadataOptions` used by every pipeline.
- Produces one normalized `metadata` result object for all nine modules.

- [ ] **Step 1: Write a parameterized failing delegation test**

```python
@pytest.mark.parametrize("module", [f"hide_video_{n}" for n in range(1, 8)] + ["hide_image_1", "hide_image_2"])
def test_every_module_normalizes_to_the_shared_contract(module):
    request = ProcessRequest(video_id="v", hide_mode=module, metadata_clean=True, metadata_mode="simulate_mobile", metadata_seed=7)
    options = normalize_metadata_request(request)
    assert options == MetadataOptions(enabled=True, mode="simulate_mobile", seed=7, include_location=False)
```

- [ ] **Step 2: Normalize module-specific request fields**

At Pydantic validation, map HV6/HV7 legacy metadata fields into `metadata_clean`, `metadata_mode`, `metadata_seed`, `metadata_include_location`. Persist both only during migration; pipeline code reads only normalized fields.

- [ ] **Step 3: Replace direct metadata calls**

Each pipeline delegates after its final media encode and fails with a stage-specific error when evidence success is false. Remove duplicated temp-file/move logic from individual pipelines.

Add one spy assertion to each existing HV4/HV5/HV6/HV7/image pipeline test: patch that pipeline's imported `apply_metadata`, run its normal fake job, and assert it receives the final encoded path plus the same `MetadataOptions` object returned by `normalize_metadata_request`.

- [ ] **Step 4: Persist full evidence**

Job results include mode, success, origin, profile version, injected field names and verification summary. Values such as exact synthetic coordinates remain administrator-only.

- [ ] **Step 5: Run all module integration tests**

Run: `python3 -m pytest tests/test_metadata_all_modules.py tests/test_hv5_pipeline.py tests/test_hv6_pipeline.py tests/test_hv7_pipeline.py tests/test_image_metadata.py -q`

Expected: PASS.

### Task 4: One shared frontend metadata contract

**Files:**
- Modify: `frontend/js/metadata-controls.js`
- Modify: `frontend/js/app.js`
- Modify: `frontend/js/hv5.js`
- Modify: `frontend/js/hv6.js`
- Modify: `frontend/js/hv7.js`
- Modify: `frontend/index.html`
- Modify: `tests/test_metadata_controls_frontend.js`
- Modify: `tests/test_metadata_frontend.js`
- Modify: `tests/test_hv5_frontend.js`
- Modify: `tests/test_hv6_frontend.js`
- Modify: `tests/test_hv7_frontend.js`

**Interfaces:**
- Produces: `buildMetadataFields({enabled, mode, seed, includeLocation})`.
- Produces: `normalizeMetadataMode()` and `buildMetadataPresentation()` for all modules.

- [ ] **Step 1: Write failing request-consistency tests**

```javascript
for (const mode of ['hide_video_1','hide_video_2','hide_video_3','hide_video_4','hide_video_5','hide_video_6','hide_video_7','hide_image_1','hide_image_2']) {
  assert.deepStrictEqual(buildMetadataFields({ enabled: true, mode: 'simulate_iphone', seed: 7, includeLocation: false }), {
    metadata_clean: true, metadata_mode: 'simulate_iphone', metadata_seed: 7, metadata_include_location: false,
  });
}
```

- [ ] **Step 2: Use one shared control for all modules**

Render the four technical names with short parenthetical explanations. Simulation descriptions explicitly say that original metadata is removed first and inserted values are synthetic.

- [ ] **Step 3: Remove module-owned duplicate metadata serialization**

HV5/HV6/HV7 request builders call `MetadataControls.buildMetadataFields` and do not emit divergent `hv6_metadata_*`/`hv7_metadata_*` values in new requests.

- [ ] **Step 4: Restrict sensitive evidence to administrators**

Ordinary results show only mode and verified status. Administrator details may show device family, city, seed/reproducibility and synthetic-origin evidence.

- [ ] **Step 5: Run frontend tests**

Run: `node tests/test_metadata_controls_frontend.js && node tests/test_metadata_frontend.js && node tests/test_hv5_frontend.js && node tests/test_hv6_frontend.js && node tests/test_hv7_frontend.js`

Expected: PASS.

### Task 5: Final metadata verification and regression

**Files:**
- Modify: `scripts/real_media_acceptance.py`
- Create: `docs/reports/2026-08-30-unified-metadata-acceptance.md`

- [ ] **Step 1: Run the complete metadata suite**

Run: `python3 -m pytest tests/test_metadata_profiles.py tests/test_media_metadata_service.py tests/test_metadata_all_modules.py tests/test_image_metadata.py tests/test_metadata_randomization.py -q`

Run: `node tests/test_metadata_controls_frontend.js && node tests/test_metadata_frontend.js`

Expected: PASS.

- [ ] **Step 2: Validate one video and one image per mode**

For preserve/strip/simulate_iphone/simulate_mobile, record original and final tag names, pixel/video/audio integrity, profile origin and verifier status. Assert no original GPS/camera/software tag survives either simulation mode.

- [ ] **Step 3: Run broader regressions**

Run: `python3 -m pytest tests/test_hv4_orchestrator.py tests/test_hv5_pipeline.py tests/test_hv6_pipeline.py tests/test_hv7_pipeline.py tests/test_media_safety.py -q`

Expected: PASS.

- [ ] **Step 4: Review local changes without committing**

Run: `git diff --check && git status --short`

Expected: no diff errors; no commit/push performed.
