# Shared Model Runtime for HV2 and HV7 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a truthful shared model-capability runtime, integrate its preflight and diagnostics into HV2/HV7, remove untrained task-model fallbacks, and correct the HV7 interface without changing its tested media output contract.

**Architecture:** A declarative capability catalog maps stable capability IDs to processor and validator artifacts. A resolver computes local or distributed availability, request preflight rejects only explicitly requested processor capabilities, and admin diagnostics expose bounded status data. HV2 LSB/DCT and HV7 FFmpeg 5.1 remain independent of optional model validators.

**Tech Stack:** Python 3.10+, FastAPI, Pydantic 2, PyTorch, PostgreSQL/SQLAlchemy, vanilla JavaScript, pytest, Node test runner.

**Spec:** `docs/superpowers/specs/2026-10-11-shared-model-runtime-hv2-hv7-design.md`

## Global Constraints

- Do not download any model during an HTTP request or video-processing job.
- Do not report an ImageNet backbone with an untrained task head as ArcFace, CosFace, AdaFace, DBNet, or an NSFW classifier.
- Preserve HV2 LSB, DCT/QIM/ECC, variations, audio perturbation, and metadata behavior.
- Preserve HV7 order: HV2 protection, edits/variations, Hide Audio AAC 5.1, validation.
- Preserve non-admin HV7 LFE attenuation at `-18 dB`; admin `original` remains `0 dB`.
- Optional validators never block HV2/HV7 base processing.
- Common-user responses contain no model paths, hashes, storage keys, device inventory, or license internals.
- No behavior or copy may promise results against an external or proprietary platform.

## Review Focus

- HV2/HV7 with both Anti-OCR and Anti-Face requested must report every missing processor capability in one bounded preflight error.
- Distributed readiness must require one worker to have the complete requested capability set, not combine partial readiness from different workers.
- Missing optional validators must not reject LSB/DCT-only HV2 or normal HV7 jobs.
- An unknown capability ID from a job or repository must be rejected as `incompatible`, never treated as ready.
- Admin diagnostics must escape model/provider strings and omit filesystem paths, R2 keys, checksums, and environment values.

---

### Task 1: Define the shared capability catalog and local resolver

**Files:**
- Create: `backend/models/capability_catalog.py`
- Create: `backend/models/capability_runtime.py`
- Create: `backend/models/errors.py`
- Test: `tests/test_model_capability_runtime.py`

**Interfaces:**
- Produces: `ModelCapability`, `CapabilityStatus`, `CAPABILITIES`, `required_processor_capabilities(config)`, `inspect_local_capabilities(root, device_class)`, `ensure_capabilities_available(required, statuses)` and `ModelCapabilityUnavailable`.
- Consumes: `backend.config.MODELS_DIR` only through an explicit caller argument; the resolver itself stays deterministic and testable.

- [ ] **Step 1: Write the failing catalog tests**

```python
from pathlib import Path

import pytest

from backend.models.capability_catalog import (
    CAPABILITIES,
    required_processor_capabilities,
)
from backend.models.capability_runtime import (
    ensure_capabilities_available,
    inspect_local_capabilities,
)
from backend.models.errors import ModelCapabilityUnavailable


def test_catalog_names_modern_validators_without_making_them_required():
    assert CAPABILITIES["vision_semantic_validator"].model_id == "google/siglip2-base-patch16-384"
    assert CAPABILITIES["ocr_validator"].model_id == "PP-OCRv5"
    assert CAPABILITIES["face_validator"].model_id == "insightface/antelopev2"
    assert CAPABILITIES["speech_validator"].model_id == "whisper-large-v3-turbo"
    assert CAPABILITIES["audio_semantic_validator"].model_id == "laion-clap"
    assert all(not CAPABILITIES[key].required_by_default for key in (
        "vision_semantic_validator", "ocr_validator", "face_validator",
        "speech_validator", "audio_semantic_validator",
    ))


def test_hv2_and_hv7_require_only_processors_explicitly_selected():
    assert required_processor_capabilities({"hide_mode": "hide_video_2"}) == ()
    assert required_processor_capabilities({
        "hide_mode": "hide_video_7", "ocr_attack": True, "face_attack": True,
        "face_ensemble": True,
    }) == ("ocr_processor", "face_processor", "face_ensemble_processor")


def test_local_resolver_distinguishes_ready_missing_and_disabled(tmp_path: Path):
    (tmp_path / "ocr").mkdir()
    (tmp_path / "ocr/dbnet_resnet18.pt").write_bytes(b"weights")
    statuses = inspect_local_capabilities(tmp_path, device_class="cpu")
    assert statuses["ocr_processor"].state == "ready"
    assert statuses["face_processor"].state == "missing"
    assert statuses["video_temporal_validator"].state == "disabled"


def test_preflight_reports_all_missing_capabilities_without_paths():
    statuses = {
        "ocr_processor": {"state": "missing", "reason": "artifact_missing"},
        "face_processor": {"state": "incompatible", "reason": "device_unsupported"},
    }
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        ensure_capabilities_available(("ocr_processor", "face_processor"), statuses)
    assert raised.value.capabilities == ("ocr_processor", "face_processor")
    assert "/" not in str(raised.value)


def test_unknown_capability_is_never_treated_as_ready():
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        ensure_capabilities_available(("unknown_processor",), {})
    assert raised.value.capabilities == ("unknown_processor",)
```

- [ ] **Step 2: Run the tests and verify RED**

Run: `pytest -q tests/test_model_capability_runtime.py`

Expected: collection fails because the new modules do not exist.

- [ ] **Step 3: Implement the catalog dataclasses and requirement mapping**

Implement immutable dataclasses with these public fields:

```python
@dataclass(frozen=True)
class ModelCapability:
    id: str
    role: Literal["processor", "validator", "auditor"]
    provider: str
    model_id: str
    artifacts: tuple[str, ...]
    modules: tuple[str, ...]
    device_classes: tuple[str, ...] = ("cpu", "gpu")
    required_by_default: bool = False
    enabled: bool = True
    license_note: str = ""


@dataclass(frozen=True)
class CapabilityStatus:
    capability_id: str
    role: str
    provider: str
    model_id: str
    state: Literal["ready", "missing", "incompatible", "disabled", "optional"]
    reason: str = ""
```

Use relative artifact names rooted under the configured model directory:

```python
"ocr_processor": ("ocr/dbnet_resnet18.pt",)
"face_processor": ("face/arcface_r50.pt", "face/face_detector.pt")
"face_ensemble_processor": ("face/cosface_r34.pt", "face/adaface_mbv3.pt")
"content_classifier_processor": ("nsfw/nsfw_mobilenetv2.pt",)
"vision_semantic_validator": ("siglip2/model.safetensors", "siglip2/config.json")
"ocr_validator": ("ppocrv5/inference.pdiparams", "ppocrv5/inference.yml")
"face_validator": ("insightface/antelopev2/glintr100.onnx", "insightface/antelopev2/scrfd_10g_bnkps.onnx")
"speech_validator": ("whisper/turbo.pt",)
"audio_semantic_validator": ("clap/music_audioset_epoch_15_esc_90.14.pt",)
```

Set `video_temporal_validator` and `multimodal_auditor` to `enabled=False` in this delivery. Implement `required_processor_capabilities` only from explicit `ocr_attack`, `face_attack`, and `face_ensemble`; never infer a validator requirement.

- [ ] **Step 4: Implement deterministic inspection and the typed error**

`inspect_local_capabilities` checks only declared paths and device compatibility. It must not import ML frameworks or load weights. `ensure_capabilities_available` accepts either `CapabilityStatus` values or bounded dictionaries returned by distributed repositories, accumulates every non-ready requirement, and raises:

```python
class ModelCapabilityUnavailable(RuntimeError):
    def __init__(self, capabilities: tuple[str, ...]):
        self.capabilities = capabilities
        super().__init__("model_capability_unavailable:" + ",".join(capabilities))
```

- [ ] **Step 5: Run the task tests and full catalog-related tests**

Run: `pytest -q tests/test_model_capability_runtime.py tests/test_model_manifest.py tests/test_worker_model_readiness.py`

Expected: all selected tests pass.

- [ ] **Step 6: Commit**

```bash
git add backend/models/capability_catalog.py backend/models/capability_runtime.py backend/models/errors.py tests/test_model_capability_runtime.py
git commit -m "feat: add shared model capability runtime"
```

### Task 2: Make OCR and face processors fail closed

**Files:**
- Modify: `backend/models/ocr_wrapper.py`
- Modify: `backend/models/face_wrapper.py`
- Modify: `backend/models/nsfw_wrapper.py`
- Test: `tests/test_strict_task_model_loaders.py`
- Test: `tests/test_content_safety.py`

**Interfaces:**
- Consumes: `ModelCapabilityUnavailable` from Task 1.
- Produces: strict `get_ocr_model()`, `get_face_model()`, `get_face_detector()`, `get_cosface_model()`, `get_adaface_model()`, and `get_nsfw_model()` behavior.

- [ ] **Step 1: Write failing tests proving named models reject absent weights**

```python
from pathlib import Path

import pytest

from backend.models.errors import ModelCapabilityUnavailable


@pytest.mark.parametrize(
    ("module_name", "loader_name", "capability"),
    [
        ("backend.models.ocr_wrapper", "get_ocr_model", "ocr_processor"),
        ("backend.models.face_wrapper", "get_face_model", "face_processor"),
        ("backend.models.face_wrapper", "get_face_detector", "face_processor"),
        ("backend.models.face_wrapper", "get_cosface_model", "face_ensemble_processor"),
        ("backend.models.face_wrapper", "get_adaface_model", "face_ensemble_processor"),
        ("backend.models.nsfw_wrapper", "get_nsfw_model", "content_classifier_processor"),
    ],
)
def test_named_task_loader_rejects_missing_weights(monkeypatch, tmp_path, module_name, loader_name, capability):
    module = __import__(module_name, fromlist=[loader_name])
    monkeypatch.setattr(module, "MODELS_DIR", Path(tmp_path))
    for cache_name in ("_ocr_model", "_face_model", "_face_detector", "_cosface_model", "_adaface_model", "_nsfw_model"):
        if hasattr(module, cache_name):
            monkeypatch.setattr(module, cache_name, None)
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        getattr(module, loader_name)()
    assert raised.value.capabilities == (capability,)
```

Add focused tests with lightweight fake modules/state dictionaries proving each loader proceeds when its exact declared artifact exists; patch constructors and `torch.load` so tests do not initialize real networks.

- [ ] **Step 2: Run the strict-loader tests and verify RED**

Run: `pytest -q tests/test_strict_task_model_loaders.py`

Expected: tests fail because current loaders silently construct generic fallbacks.

- [ ] **Step 3: Guard every task-specific loader before constructing a model**

Move artifact existence checks before `ArcFaceModel()`, `DBNetDetector()`, or torchvision backbone construction. Raise the Task 1 typed exception using stable capability IDs. Keep the existing Yahoo Open-NSFW strict screening path unchanged; only the trainable MobileNet task wrapper must stop using an untrained binary head.

Resolve new names from the configured root while temporarily accepting the existing flat paths during one release:

```python
def _first_existing(*paths: Path) -> Path | None:
    return next((path for path in paths if path.is_file()), None)

weights_path = _first_existing(
    MODELS_DIR / "ocr/dbnet_resnet18.pt",
    MODELS_DIR / "dbnet_resnet18.pt",
)
if weights_path is None:
    raise ModelCapabilityUnavailable(("ocr_processor",))
```

Do the equivalent for face artifacts. Do not retain any logging branch that says an untrained head is acceptable.

- [ ] **Step 4: Run strict-loader and safety tests**

Run: `pytest -q tests/test_strict_task_model_loaders.py tests/test_content_safety.py`

Expected: all tests pass; the strict Yahoo Open-NSFW tests remain green.

- [ ] **Step 5: Commit**

```bash
git add backend/models/ocr_wrapper.py backend/models/face_wrapper.py backend/models/nsfw_wrapper.py tests/test_strict_task_model_loaders.py tests/test_content_safety.py
git commit -m "fix: reject untrained task model fallbacks"
```

### Task 3: Add local and distributed capability preflight to HV2/HV7

**Files:**
- Modify: `backend/models/artifact_repository.py`
- Modify: `backend/models/worker_readiness.py`
- Modify: `backend/api/routes_process.py`
- Modify: `backend/workers/runner.py`
- Test: `tests/test_model_capability_preflight.py`
- Test: `tests/test_hv7_request.py`

**Interfaces:**
- Consumes: `required_processor_capabilities`, `inspect_local_capabilities`, and `ensure_capabilities_available` from Task 1.
- Produces: `PostgresModelRepository.ready_worker_for_capabilities(model_keys) -> bool`, `preflight_process_capabilities(config, *, distributed, repository, model_root) -> None`, and persisted `_required_model_capabilities` job configuration.

- [ ] **Step 1: Write failing preflight tests**

```python
def test_plain_hv2_and_hv7_do_not_require_optional_validators(tmp_path):
    preflight_process_capabilities(
        {"hide_mode": "hide_video_2"}, distributed=False,
        repository=None, model_root=tmp_path,
    )
    preflight_process_capabilities(
        {"hide_mode": "hide_video_7"}, distributed=False,
        repository=None, model_root=tmp_path,
    )


def test_local_hv7_rejects_requested_ocr_before_job_creation(tmp_path):
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        preflight_process_capabilities(
            {"hide_mode": "hide_video_7", "ocr_attack": True},
            distributed=False, repository=None, model_root=tmp_path,
        )
    assert raised.value.capabilities == ("ocr_processor",)


def test_distributed_preflight_requires_one_worker_with_complete_set():
    repository = FakeModelRepository({
        "worker-a": {"ocr_processor"},
        "worker-b": {"face_processor"},
    })
    with pytest.raises(ModelCapabilityUnavailable):
        preflight_process_capabilities(
            {"hide_mode": "hide_video_2", "ocr_attack": True, "face_attack": True},
            distributed=True, repository=repository, model_root=None,
        )
```

Add an async route test that patches `job_manager.create_job` and asserts it is not called after preflight failure. Assert the HTTP response is `409` with a Portuguese user-safe message and capability IDs, without paths.

- [ ] **Step 2: Run the tests and verify RED**

Run: `pytest -q tests/test_model_capability_preflight.py tests/test_hv7_request.py`

Expected: tests fail because no preflight or repository query exists.

- [ ] **Step 3: Implement the repository query**

Add a repository method that groups ready rows by `worker_id` for the active release and returns true only when one worker contains the entire requested set. Use a single SQL query selecting `worker_id` and `model_key`, bound the input to catalog-known IDs, and return `False` for an empty active release. Unit-test with a fake session or the repository's existing persistence test harness.

After artifact synchronization and warmup, `prepare_worker_models` must run
`inspect_local_capabilities(root, device_class)` and record one additional
inventory row per capability using the stable capability ID as `model_key`.
Only `ready` capabilities are recorded as ready; missing, disabled, or
incompatible entries retain their exact bounded state and reason. This is how
the distributed repository query consumes capability IDs without depending on
provider-specific artifact filenames.

- [ ] **Step 4: Implement request and worker preflight**

In `build_job_config`, persist:

```python
config["_required_model_capabilities"] = list(required_processor_capabilities(config))
```

Call `preflight_process_capabilities` after building the normalized config and before `job_manager.create_job`. Translate the typed exception to:

```python
HTTPException(
    status_code=409,
    detail={
        "message": "A proteção selecionada ainda não está disponível neste ambiente.",
        "capabilities": list(error.capabilities),
    },
)
```

In the worker runner, re-check the persisted requirements before executing a claimed job so a readiness change between submit and claim fails closed with `model_capability_unavailable`, not a generic traceback.

- [ ] **Step 5: Run preflight, request, worker, HV2, and HV7 tests**

Run: `pytest -q tests/test_model_capability_preflight.py tests/test_hv7_request.py tests/test_worker_capability_claims.py tests/test_hv2_delivery.py tests/test_hv7_pipeline.py`

Expected: all selected tests pass.

- [ ] **Step 6: Commit**

```bash
git add backend/models/artifact_repository.py backend/models/worker_readiness.py backend/api/routes_process.py backend/workers/runner.py tests/test_model_capability_preflight.py tests/test_hv7_request.py tests/test_worker_model_readiness.py
git commit -m "feat: preflight hv2 and hv7 model capabilities"
```

### Task 4: Expose bounded capability diagnostics to administrators

**Files:**
- Modify: `backend/api/routes_admin_models.py`
- Modify: `tests/test_admin_model_api.py`

**Interfaces:**
- Consumes: catalog and local/distributed status data from Tasks 1 and 3.
- Produces: `GET /api/admin/models` response field `capabilities` with only `id`, `role`, `provider`, `model_id`, `state`, and `reason`.

- [ ] **Step 1: Write failing API tests**

```python
def test_admin_model_status_exposes_bounded_capabilities():
    response = asyncio.run(get_model_status(
        repository=Repository(),
        capability_statuses=[{
            "id": "ocr_processor", "role": "processor", "provider": "pytorch",
            "model_id": "dbnet-resnet18", "state": "missing",
            "reason": "artifact_missing", "path": "/private/model.pt",
            "sha256": "secret",
        }],
        _admin=user(),
    ))
    assert response["capabilities"] == [{
        "id": "ocr_processor", "role": "processor", "provider": "pytorch",
        "model_id": "dbnet-resnet18", "state": "missing",
        "reason": "artifact_missing",
    }]
    assert "/private" not in str(response)
    assert "sha256" not in str(response)
```

Also test 96/32/64-character bounds for IDs, state, provider, and model identifiers, plus unknown fields.

- [ ] **Step 2: Run and verify RED**

Run: `pytest -q tests/test_admin_model_api.py`

Expected: fail because the route does not include capabilities.

- [ ] **Step 3: Implement safe capability serialization**

Add `_safe_capability` with an explicit allow-list. Resolve status through a dependency so tests inject deterministic values and production selects local or repository-backed state without exposing paths.

- [ ] **Step 4: Run API and security tests**

Run: `pytest -q tests/test_admin_model_api.py tests/test_security_hardening.py`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add backend/api/routes_admin_models.py tests/test_admin_model_api.py
git commit -m "feat: expose safe model capability diagnostics"
```

### Task 5: Render admin diagnostics and correct the HV7 interface

**Files:**
- Modify: `frontend/admin.html`
- Modify: `frontend/js/admin-models.js`
- Modify: `frontend/index.html`
- Modify: `frontend/css/admin.css`
- Test: `tests/test_admin_model_ui.py`
- Test: `tests/test_admin_models_frontend.js`
- Test: `tests/test_hv7_frontend.py`

**Interfaces:**
- Consumes: `/api/admin/models.capabilities` from Task 4.
- Produces: `AdminModelControls.normalizeCapabilities(items)` and `AdminModelControls.capabilityBadge(state)`.

- [ ] **Step 1: Write failing frontend behavior tests**

```javascript
const test = require('node:test');
const assert = require('node:assert/strict');
const controls = require('../frontend/js/admin-models.js');

test('normalizes only bounded capability fields', () => {
  assert.deepEqual(controls.normalizeCapabilities([{
    id: '<ocr>', role: 'processor', provider: 'pytorch', model_id: 'dbnet',
    state: 'missing', reason: 'artifact_missing', path: '/secret',
  }]), [{
    id: '<ocr>', role: 'processor', provider: 'pytorch', model_id: 'dbnet',
    state: 'missing', reason: 'artifact_missing',
  }]);
});

test('maps readiness states to safe badge classes', () => {
  assert.equal(controls.capabilityBadge('ready'), 'on');
  assert.equal(controls.capabilityBadge('optional'), 'neutral');
  assert.equal(controls.capabilityBadge('missing'), 'off');
  assert.equal(controls.capabilityBadge('anything-else'), 'off');
});
```

Update `tests/test_hv7_frontend.py` to require the actual route text and reject the stale statements:

```python
assert "Proteção HV2" in html
assert "Edições e variações" in html
assert "Hide Audio 5.1" in html
assert "processa somente o áudio" not in html.lower()
assert "imagem é copiada sem ser decodificada" not in html.lower()
```

- [ ] **Step 2: Run frontend tests and verify RED**

Run: `node --test tests/test_admin_models_frontend.js && pytest -q tests/test_admin_model_ui.py tests/test_hv7_frontend.py`

Expected: fail because capability helpers/table and corrected copy are absent.

- [ ] **Step 3: Implement the admin capability table**

Add a table beneath the existing model worker summary with columns `Capacidade`, `Papel`, `Modelo`, and `Estado`. Build cells with `textContent`, not `innerHTML`, for all server data. Keep the existing release and worker sections unchanged.

`normalizeCapabilities` must copy only the six documented fields. `capabilityBadge` returns `on`, `neutral`, or `off`; add a subdued neutral badge style to `admin.css`.

- [ ] **Step 4: Correct only the stale HV7 copy**

Update the mode card, guide, and tooltip to describe:

`Proteção HV2 -> Edições e variações -> Hide Audio 5.1`

Do not redesign the cards or add model controls to the common-user HV7 screen.

- [ ] **Step 5: Run frontend, authorization-rendering, and HV7 tests**

Run: `node --test tests/test_admin_models_frontend.js tests/test_hv7_frontend.js && pytest -q tests/test_admin_model_ui.py tests/test_hv7_frontend.py tests/test_page_filter.py`

Expected: all selected tests pass.

- [ ] **Step 6: Commit**

```bash
git add frontend/admin.html frontend/js/admin-models.js frontend/index.html frontend/css/admin.css tests/test_admin_model_ui.py tests/test_admin_models_frontend.js tests/test_hv7_frontend.py
git commit -m "feat: show model readiness and correct hv7 copy"
```

### Task 6: Document rollout and verify the complete delivery

**Files:**
- Create: `docs/operations/model-capability-runtime.md`
- Modify: `docs/operations/runtime-compatibility.md`
- Modify: `README.md`

**Interfaces:**
- Consumes: all runtime and UI behavior from Tasks 1-5.
- Produces: operator instructions for artifact layout, status meanings, licensing, and staged model rollout.

- [ ] **Step 1: Write the operator contract**

Document the exact artifact directories, capability states, local versus distributed preflight, and the rule that catalog presence does not install or license a model. Include this rollout table:

```markdown
| Capability | Candidate | First role | Default state |
|---|---|---|---|
| Vision semantics | SigLIP 2 B/16 384 | Validator | Optional/missing |
| OCR | PP-OCRv5 | Validator | Optional/missing |
| Face | Licensed InsightFace-compatible package | Validator | Optional/missing |
| Speech | Whisper large-v3-turbo | Validator | Optional/missing |
| Audio semantics | LAION-CLAP | Validator | Optional/missing |
| Temporal video | V-JEPA 2 | Cloud validator | Disabled |
| Multimodal | Qwen2.5-Omni-7B | Cloud auditor | Disabled |
```

State that InsightFace public model packs require license review for commercial use and that no model may be enabled merely by changing frontend state.

- [ ] **Step 2: Run formatting and targeted verification**

Run: `git diff --check`

Expected: exit 0 with no whitespace errors.

Run: `pytest -q tests/test_model_capability_runtime.py tests/test_strict_task_model_loaders.py tests/test_model_capability_preflight.py tests/test_admin_model_api.py tests/test_admin_model_ui.py tests/test_hv7_request.py tests/test_hv7_pipeline.py tests/test_hv7_frontend.py`

Expected: all selected Python tests pass.

Run: `node --test tests/*.js`

Expected: all JavaScript tests pass.

- [ ] **Step 3: Run the full Python suite**

Run: `pytest -q`

Expected: zero failures. If the suite contains environment-dependent skips, record their exact names and reasons in the final report.

- [ ] **Step 4: Run import and application smoke checks**

Run: `python -m compileall -q backend`

Expected: exit 0.

Run: `python -c "from backend.main import app; print(app.title)"`

Expected: prints `Adversarial Video Perturbation Tool` and exits 0.

- [ ] **Step 5: Review the requirement checklist**

Confirm from fresh command output and code inspection:

```text
[ ] HV2 LSB/DCT tests remain green
[ ] HV7 base/variations/AAC 5.1/LFE tests remain green
[ ] missing named task weights fail closed
[ ] optional validators do not block base processing
[ ] local and distributed preflight cannot combine partial workers
[ ] admin API contains no paths, secrets, hashes, or storage keys
[ ] common-user UI contains no infrastructure diagnostics
[ ] stale HV7 audio-only copy is absent
[ ] no request path downloads a model
```

- [ ] **Step 6: Commit documentation and final verification state**

```bash
git add docs/operations/model-capability-runtime.md docs/operations/runtime-compatibility.md README.md
git commit -m "docs: explain model capability rollout"
```
