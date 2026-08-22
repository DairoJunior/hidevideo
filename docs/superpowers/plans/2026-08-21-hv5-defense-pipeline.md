# HV5 Defensive Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a production-ready Hide Video 5 module that composes defensive content screening, lightweight embedding diversity, compression robustness, ensemble evaluation, and LSB post-processing without changing HV1–HV4 behavior.

**Architecture:** HV5 gets a strict request contract and a dedicated pipeline module. The pipeline samples the source for defensive content screening, creates the existing combined attack with conservative server-owned parameters, processes frames through a bounded streaming adapter, then applies the existing LSB implementation before reconstructing and validating the output. UI, authorization, routing, progress visibility, and admin grants use the existing module conventions.

**Tech Stack:** Python 3.9+, FastAPI, Pydantic v2, PyTorch, OpenCV, NumPy, FFmpeg, vanilla JavaScript, Node test runner, unittest/pytest.

**Spec:** `docs/superpowers/specs/2026-08-21-hv5-defense-pipeline-design.md`

## Global Constraints

- NSFW handling is defensive only: detect, warn, and block before transformation.
- Never invoke the existing NSFW suppression gradient from HV5.
- Process video through bounded frame batches or streaming; do not load the complete video into memory.
- User-facing progress is generic Portuguese; technical model/stage details remain admin-only and sanitized.
- HV1–HV4 request contracts and execution behavior remain unchanged.
- HV5 accepts only enumerated profiles and bounded numeric controls; no client-supplied paths, commands, or arbitrary model names.

---

### Task 1: HV5 request contract and authorization

**Files:**
- Modify: `backend/api/routes_process.py`
- Modify: `backend/auth/models.py`
- Test: `tests/test_hv5_request.py`

**Interfaces:**
- Produces: `ProcessRequest.hide_mode == "hide_video_5"` and normalized fields `hv5_diversity_intensity: float`, `hv5_compression_robust: bool`, `hv5_compression_quality_min: int`, `hv5_compression_quality_max: int`, `hv5_ensemble_enabled: bool`, `hv5_ensemble_profile: str`.
- Produces: `ALL_MODULES` containing `hide_video_5`.

- [ ] **Step 1: Write the failing request tests**

```python
import unittest
from pydantic import ValidationError
from backend.api.routes_process import ProcessRequest
from backend.auth.models import ALL_MODULES


class HV5RequestTests(unittest.TestCase):
    def test_hv5_is_a_grantable_module(self):
        self.assertIn("hide_video_5", ALL_MODULES)

    def test_hv5_accepts_bounded_configuration(self):
        request = ProcessRequest(
            video_id="video-1", hide_mode="hide_video_5",
            lsb_mode="cloak", lsb_intensity=0.6, lsb_affect_bits=1,
            hv5_diversity_intensity=0.35,
            hv5_compression_robust=True,
            hv5_compression_quality_min=65,
            hv5_compression_quality_max=90,
            hv5_ensemble_enabled=True,
            hv5_ensemble_profile="balanced",
        )
        self.assertEqual(request.hide_mode, "hide_video_5")

    def test_hv5_rejects_invalid_ranges_and_profiles(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(video_id="v", hide_mode="hide_video_5", hv5_diversity_intensity=1.1)
        with self.assertRaises(ValidationError):
            ProcessRequest(video_id="v", hide_mode="hide_video_5", hv5_ensemble_profile="arbitrary")

    def test_hv5_rejects_reversed_compression_range(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(
                video_id="v", hide_mode="hide_video_5",
                hv5_compression_quality_min=91,
                hv5_compression_quality_max=70,
            )
```

- [ ] **Step 2: Run the test and verify failure**

Run: `python -m unittest tests.test_hv5_request -v`

Expected: FAIL because `hide_video_5` and its fields are not accepted.

- [ ] **Step 3: Implement the strict request fields**

Extend the mode pattern to `^(hide_video_[1-5]|hide_image_[12])$`, append `hide_video_5` to `ALL_MODULES`, add the fields below, and add a model-level validator for the ordered quality range:

```python
hv5_diversity_intensity: float = Field(default=0.3, ge=0, le=0.6)
hv5_compression_robust: bool = Field(default=True)
hv5_compression_quality_min: int = Field(default=65, ge=40, le=95)
hv5_compression_quality_max: int = Field(default=90, ge=40, le=95)
hv5_ensemble_enabled: bool = Field(default=True)
hv5_ensemble_profile: str = Field(default="balanced", pattern="^(light|balanced)$")
```

The validator must raise `ValueError("hv5 compression quality range is invalid")` when minimum exceeds maximum.

- [ ] **Step 4: Run the focused tests**

Run: `python -m unittest tests.test_hv5_request tests.test_hv4_request -v`

Expected: PASS.

- [ ] **Step 5: Commit the contract**

```bash
git add backend/api/routes_process.py backend/auth/models.py tests/test_hv5_request.py
git commit -m "feat: add strict HV5 request contract"
```

### Task 2: Defensive content screening

**Files:**
- Create: `backend/core/content_safety.py`
- Modify: `backend/core/job_manager.py`
- Test: `tests/test_content_safety.py`

**Interfaces:**
- Produces: `ContentSafetyResult(blocked: bool, max_score: float, sampled_frames: int)`.
- Produces: `screen_video_content(video_path: str, *, threshold: float = 0.85, sample_count: int = 12, classifier=nsfw_classify) -> ContentSafetyResult`.
- Produces: `JobStatus.BLOCKED` and `JobManager.mark_blocked(job_id: str, reason_code: str)`.

- [ ] **Step 1: Write the failing screening tests**

```python
import unittest
from unittest.mock import patch
from backend.core.content_safety import screen_video_content


class ContentSafetyTests(unittest.TestCase):
    @patch("backend.core.content_safety.sample_video_frames", return_value=[object(), object()])
    def test_blocks_when_any_sample_crosses_threshold(self, _sample):
        result = screen_video_content(
            "input.mp4", threshold=0.85,
            classifier=lambda frames: [
                {"nsfw_score": 0.2}, {"nsfw_score": 0.91},
            ],
        )
        self.assertTrue(result.blocked)
        self.assertEqual(result.max_score, 0.91)

    @patch("backend.core.content_safety.sample_video_frames", return_value=[object()])
    def test_allows_safe_samples(self, _sample):
        result = screen_video_content(
            "input.mp4", classifier=lambda frames: [{"nsfw_score": 0.1}]
        )
        self.assertFalse(result.blocked)
```

- [ ] **Step 2: Run the test and verify failure**

Run: `python -m unittest tests.test_content_safety -v`

Expected: FAIL because `backend.core.content_safety` does not exist.

- [ ] **Step 3: Implement sampling and defensive classification**

Create an immutable dataclass, sample at most 12 evenly spaced frames with `cv2.VideoCapture`, classify samples with `backend.models.nsfw_wrapper.nsfw_classify`, and retain only the aggregate maximum score and sample count. Do not persist frames or labels.

```python
@dataclass(frozen=True)
class ContentSafetyResult:
    blocked: bool
    max_score: float
    sampled_frames: int


def screen_video_content(video_path, *, threshold=0.85, sample_count=12, classifier=nsfw_classify):
    frames = sample_video_frames(video_path, sample_count=sample_count)
    scores = [float(item["nsfw_score"]) for item in classifier(frames)]
    maximum = max(scores, default=0.0)
    return ContentSafetyResult(maximum >= threshold, maximum, len(frames))
```

Add `BLOCKED = "blocked"` and a manager method which sets `job.error` to the stable code `content_policy_blocked`, never to model output or content details.

- [ ] **Step 4: Run screening and lifecycle tests**

Run: `python -m unittest tests.test_content_safety tests.test_job_manager -v`

Expected: PASS.

- [ ] **Step 5: Commit defensive screening**

```bash
git add backend/core/content_safety.py backend/core/job_manager.py tests/test_content_safety.py
git commit -m "feat: add defensive content screening"
```

### Task 3: HV5 configuration mapper and composed attack

**Files:**
- Create: `backend/attacks/hv5_attack.py`
- Test: `tests/test_hv5_attack.py`

**Interfaces:**
- Consumes: existing `CombinedAttack` and `LSBAttack` classes.
- Produces: `build_hv5_attack_config(config: dict) -> dict` with server-owned ensemble model sets.
- Produces: `HV5Attack(adversarial_attack, lsb_attack)` implementing `perturb_frames(frames_bgr: list[np.ndarray]) -> list[np.ndarray]`.

- [ ] **Step 1: Write failing mapper/composition tests**

```python
import unittest
from backend.attacks.hv5_attack import HV5Attack, build_hv5_attack_config


class FakeAttack:
    def __init__(self, delta): self.delta = delta
    def perturb_frames(self, frames): return [frame + self.delta for frame in frames]


class HV5AttackTests(unittest.TestCase):
    def test_maps_diversity_to_conservative_weight(self):
        mapped = build_hv5_attack_config({
            "hv5_diversity_intensity": 0.6,
            "hv5_ensemble_profile": "light",
        })
        self.assertEqual(mapped["lambda_diversity"], 0.3)
        self.assertEqual(mapped["ensemble_models"], ["yolov8n", "ViT-B/32"])
        self.assertFalse(mapped["nsfw_attack"])

    def test_applies_adversarial_then_lsb(self):
        import numpy as np
        attack = HV5Attack(FakeAttack(1), FakeAttack(2))
        result = attack.perturb_frames([np.zeros((2, 2, 3), dtype=np.uint8)])
        self.assertTrue((result[0] == 3).all())
```

- [ ] **Step 2: Run the test and verify failure**

Run: `python -m unittest tests.test_hv5_attack -v`

Expected: FAIL because the HV5 composition does not exist.

- [ ] **Step 3: Implement the mapper and composition**

Map public intensity `[0, 0.6]` to internal diversity weight `[0, 0.3]`. Map `light` to `['yolov8n', 'ViT-B/32']` and `balanced` to `['yolov8n', 'ViT-B/32', 'resnet50']`. Force `embedding_diversity=True`, set compression values from the validated request, and force `nsfw_attack=False`.

`HV5Attack.perturb_frames` must pass the adversarial output directly into the LSB attack and return that result.

- [ ] **Step 4: Run the focused tests**

Run: `python -m unittest tests.test_hv5_attack tests.test_lsb_attack -v`

Expected: PASS.

- [ ] **Step 5: Commit the composed attack**

```bash
git add backend/attacks/hv5_attack.py tests/test_hv5_attack.py
git commit -m "feat: compose HV5 attack stages"
```

### Task 4: Streaming HV5 pipeline and output validation

**Files:**
- Create: `backend/pipeline/hv5_pipeline.py`
- Modify: `backend/pipeline/orchestrator.py`
- Test: `tests/test_hv5_pipeline.py`

**Interfaces:**
- Consumes: `screen_video_content`, `build_hv5_attack_config`, `HV5Attack`, `reconstruct_streaming`, and `get_video_info`.
- Produces: `run_hv5_pipeline(job, video_path, progress, manage_job_lifecycle=True) -> dict`.
- Returns results containing `output_path`, `content_screening: {status, sampled_frames}`, and `hv5: {lsb_mode, diversity_intensity, compression_robust, ensemble_profile}` without model names.

- [ ] **Step 1: Write failing pipeline dispatch tests**

```python
import unittest
from unittest.mock import patch
from backend.core.job_manager import Job
from backend.pipeline.orchestrator import run_pipeline


class HV5PipelineTests(unittest.TestCase):
    @patch("backend.pipeline.orchestrator._run_hv5_pipeline", return_value={"output_path": "out.mp4"})
    def test_orchestrator_dispatches_hv5_before_legacy_frame_extraction(self, run_hv5):
        job = Job(job_id="j", video_id="v", config={"hide_mode": "hide_video_5"})
        result = run_pipeline(job, "input.mp4", manage_job_lifecycle=False)
        self.assertEqual(result["output_path"], "out.mp4")
        run_hv5.assert_called_once()
```

Add tests in `tests/test_hv5_pipeline.py` that mock screening as blocked and assert no attack is created, then mock screening as safe and assert `reconstruct_streaming` receives an `apply_fn` that uses a one-frame list and returns one frame.

- [ ] **Step 2: Run the test and verify failure**

Run: `python -m unittest tests.test_hv5_pipeline -v`

Expected: FAIL because HV5 dispatch/pipeline does not exist.

- [ ] **Step 3: Implement the dedicated pipeline**

At the start of `run_pipeline`, dispatch `hide_video_5` before the legacy extraction path. In `run_hv5_pipeline`:

1. Emit generic progress `Validando o vídeo`.
2. Run defensive screening and mark blocked with `content_policy_blocked` when required.
3. Build `CombinedAttack` from the private mapped config and `LSBAttack` from validated LSB fields.
4. Invoke `reconstruct_streaming` with `apply_fn=lambda frame: attack.perturb_frames([frame])[0]` and the original source for audio remux.
5. Validate output existence, nonzero size, decodable frame count, duration tolerance (max 1 second), and audio presence parity through existing video probes.
6. Mark completed only after validation.

Use `try/finally` to release model/device caches and remove only HV5-owned partial outputs.

- [ ] **Step 4: Run pipeline regression tests**

Run: `python -m unittest tests.test_hv5_pipeline tests.test_hv4_orchestrator -v`

Expected: PASS.

- [ ] **Step 5: Commit the pipeline**

```bash
git add backend/pipeline/hv5_pipeline.py backend/pipeline/orchestrator.py tests/test_hv5_pipeline.py
git commit -m "feat: add streaming HV5 pipeline"
```

### Task 5: Local/cloud routing profile

**Files:**
- Modify: `backend/core/execution_policy.py`
- Test: `tests/test_execution_policy.py`

**Interfaces:**
- Consumes: capability reports containing accelerator, memory, disk, VRAM, FFmpeg, and installed model IDs.
- Produces: an HV5 profile requiring 16 GiB memory, 8 GiB disk, FFmpeg, CUDA/MPS, 8 GiB VRAM on CUDA, and `yolo:v8n`, `clip:vit-b-32`, `nsfw:mobilenetv2`.

- [ ] **Step 1: Add failing strong/weak hardware tests**

```python
def test_hv5_requires_defensive_and_ensemble_models(self):
    from backend.core.execution_policy import recommend_route
    strong = self._report(
        memory=32, disk=64, accelerator="cuda", vram=12, ffmpeg=True,
        models=["yolo:v8n", "clip:vit-b-32", "nsfw:mobilenetv2"],
    )
    self.assertEqual(recommend_route("hide_video_5", strong, "local")["selected_route"], "local")
    strong["models"].remove("nsfw:mobilenetv2")
    self.assertEqual(recommend_route("hide_video_5", strong, "local")["selected_route"], "unavailable")
```

- [ ] **Step 2: Run the test and verify failure**

Run: `python -m unittest tests.test_execution_policy.ExecutionPolicyTests.test_hv5_requires_defensive_and_ensemble_models -v`

Expected: ERROR `unknown_module`.

- [ ] **Step 3: Add the HV5 profile**

Add the exact resource profile specified in Interfaces. Keep policy version stable because this is an additive module; do not change existing profiles.

- [ ] **Step 4: Run execution policy tests**

Run: `python -m unittest tests.test_execution_policy -v`

Expected: PASS.

- [ ] **Step 5: Commit the routing profile**

```bash
git add backend/core/execution_policy.py tests/test_execution_policy.py
git commit -m "feat: route HV5 by hardware capability"
```

### Task 6: HV5 frontend controls and safe request builder

**Files:**
- Create: `frontend/js/hv5.js`
- Modify: `frontend/index.html`
- Modify: `frontend/js/app.js`
- Modify: `frontend/service-worker.js`
- Test: `tests/test_hv5_frontend.js`
- Test: `tests/test_hv5_frontend.py`

**Interfaces:**
- Produces browser/global and CommonJS functions `buildHV5Fields(source)`, `validateHV5Config(config)`, and `buildHV5Summary(config)`.
- Produces DOM IDs `mode-hv5`, `config-hv5`, `hv5-lsb-mode`, `hv5-lsb-intensity`, `hv5-lsb-bits`, `hv5-diversity-intensity`, `hv5-compression-toggle`, `hv5-ensemble-toggle`, `hv5-ensemble-profile`, and `btn-process-hv5`.

- [ ] **Step 1: Write failing JavaScript behavior tests**

```javascript
const assert = require('node:assert/strict');
const { buildHV5Fields, validateHV5Config } = require('../frontend/js/hv5.js');

const fields = buildHV5Fields({
  lsbMode: 'cloak', lsbIntensity: '60', lsbBits: '1',
  diversityIntensity: '30', compressionRobust: true,
  ensembleEnabled: true, ensembleProfile: 'balanced',
});
assert.equal(fields.lsb_intensity, 0.6);
assert.equal(fields.hv5_diversity_intensity, 0.3);
assert.equal(validateHV5Config(fields), null);
assert.match(validateHV5Config({ ...fields, lsb_affect_bits: 4 }), /bits/i);
```

Add Python markup assertions for every required ID and for the defensive copy “Conteúdo sensível é detectado e bloqueado antes do processamento.”

- [ ] **Step 2: Run tests and verify failure**

Run: `node tests/test_hv5_frontend.js && python -m unittest tests.test_hv5_frontend -v`

Expected: FAIL because the module and markup do not exist.

- [ ] **Step 3: Implement the isolated frontend module and markup**

Build a new card and panel following the HV4 accessibility conventions. Do not reuse the legacy `nsfw_attack` toggle. The panel exposes only the fields in Task 1 and fixed defensive screening copy. In `startProcessing`, merge `HV5.buildHV5Fields(...)` only for `hide_video_5` and reject invalid values before the POST.

Update service-worker assets and increment its cache version so installed clients receive `hv5.js`.

- [ ] **Step 4: Run frontend and existing markup regressions**

Run: `node tests/test_hv5_frontend.js && python -m unittest tests.test_hv5_frontend tests.test_hv4_frontend -v`

Expected: PASS.

- [ ] **Step 5: Commit the frontend**

```bash
git add frontend/js/hv5.js frontend/index.html frontend/js/app.js frontend/service-worker.js tests/test_hv5_frontend.js tests/test_hv5_frontend.py
git commit -m "feat: add HV5 user controls"
```

### Task 7: Admin grants and role-aware progress

**Files:**
- Modify: `frontend/js/admin-modules.js`
- Modify: `backend/api/routes_jobs.py`
- Modify: `frontend/js/app.js`
- Test: `tests/test_admin_modules_frontend.js`
- Test: `tests/test_progress_visibility.py`

**Interfaces:**
- Produces: admin grant entry `{id: 'hide_video_5', label: 'Hide Video 5', kind: 'video'}`.
- Produces: job serialization that returns exact technical stage only for `user.is_admin`; common users receive a mapped generic Portuguese stage.

- [ ] **Step 1: Add failing admin/progress tests**

Extend the expected admin module array/group with HV5. Add route tests asserting that technical stage `Perturbing keyframe 10/50` becomes `Inserindo elementos de proteção` for a normal user and remains unchanged for an administrator.

- [ ] **Step 2: Run tests and verify failure**

Run: `node tests/test_admin_modules_frontend.js && python -m unittest tests.test_progress_visibility -v`

Expected: FAIL because HV5 is absent and the role-aware mapping is incomplete.

- [ ] **Step 3: Implement grants and centralized stage mapping**

Map internal stages to this closed public sequence:

```python
PUBLIC_STAGES = {
    "validating": "Validando o vídeo",
    "screening": "Removendo informações sensíveis",
    "processing": "Inserindo elementos de proteção",
    "finalizing": "Finalizando o vídeo",
    "completed": "Vídeo pronto",
    "blocked": "Processamento bloqueado por conteúdo sensível",
}
```

Do not send model IDs, counters, tracebacks, paths, or raw exception objects to non-admin responses. Update the frontend renderer to display API strings without coercing objects into `[object Object]`.

- [ ] **Step 4: Run admin/auth/progress regressions**

Run: `node tests/test_admin_modules_frontend.js && python -m unittest tests.test_progress_visibility tests.test_auth_modules -v`

Expected: PASS.

- [ ] **Step 5: Commit admin and progress behavior**

```bash
git add frontend/js/admin-modules.js backend/api/routes_jobs.py frontend/js/app.js tests/test_admin_modules_frontend.js tests/test_progress_visibility.py
git commit -m "feat: expose HV5 with role-aware progress"
```

### Task 8: End-to-end verification and documentation

**Files:**
- Create: `tests/fixtures/hv5-safe-short.mp4` only if the repository already tracks binary fixtures; otherwise generate it in the test temp directory with FFmpeg.
- Create: `tests/test_hv5_integration.py`
- Modify: `docs/Guia_Completo_Modulos.md` if present; otherwise create `docs/hv5.md`.

**Interfaces:**
- Verifies the complete API-to-output path with a synthetic safe video and mocked deterministic safety classifier.
- Documents user controls, resource requirements, defensive blocking, and limitations without exposing internal model names to end users.

- [ ] **Step 1: Write the failing integration test**

Create a 2-second 320x240 H.264 color-bar video with sine-wave AAC audio in a temporary directory. Submit it as HV5 using the test client, run the pipeline synchronously with deterministic mocked attacks, and assert:

```python
self.assertEqual(job.status.value, "completed")
self.assertTrue(Path(job.results["output_path"]).is_file())
self.assertLess(abs(output_duration - input_duration), 1.0)
self.assertEqual(output_has_audio, input_has_audio)
self.assertNotIn("ensemble_models", response_for_regular_user)
```

- [ ] **Step 2: Run the integration test and verify failure**

Run: `python -m unittest tests.test_hv5_integration -v`

Expected: FAIL until the full route and output validation are connected.

- [ ] **Step 3: Fix only integration gaps and write operator documentation**

Document defaults, limits, the content-sensitive blocking behavior, local/cloud requirements, and troubleshooting codes `content_policy_blocked`, `output_validation_failed`, and `insufficient_local_capability`. Do not claim guaranteed bypass or efficacy against external platforms.

- [ ] **Step 4: Run complete verification**

Run:

```bash
python -m unittest discover -s tests -p 'test_*.py'
for test_file in tests/test_*.js; do node "$test_file"; done
git diff --check
```

Expected: all tests PASS and `git diff --check` produces no output.

- [ ] **Step 5: Review security-sensitive diff**

Confirm from the diff that HV5 never sets `nsfw_attack=True`, common-user responses contain no technical stages/model IDs, all client-controlled values are bounded, and temporary output cleanup targets only the current job directory.

- [ ] **Step 6: Commit documentation and integration coverage**

```bash
git add tests/test_hv5_integration.py docs/hv5.md
git commit -m "test: verify HV5 end to end"
```

