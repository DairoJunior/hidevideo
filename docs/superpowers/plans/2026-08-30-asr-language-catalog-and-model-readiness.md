# ASR Language Catalog and Model Readiness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every Whisper-supported language searchable in HV4, keep the twelve priority languages first, and expose honest per-language Whisper/XLS-R readiness without downloading models during processing.

**Architecture:** A server-owned ASR catalogue is the sole source of language and checkpoint compatibility. The authenticated runtime API returns a bounded public view; the legacy frontend renders an accessible combobox from that response. Model artifacts are pinned and installed through an explicit administrator import flow, while jobs use offline local paths only.

**Tech Stack:** Python 3.10+, FastAPI, Pydantic 2, OpenAI Whisper, Transformers 5.16.1, Hugging Face Hub 1.29.0, Safetensors 0.8.0, vanilla JavaScript, Node test runner, pytest.

**Spec:** `docs/superpowers/specs/2026-08-29-hv4-dual-asr-metadata-audio-design.md`

## Global Constraints

- Preserve unrelated working-tree changes.
- Do not commit or push without explicit authorization; replace commit steps with local diff checkpoints.
- Do not restart or cancel active media jobs.
- Do not run the checkpoint import's network/download step without the normal explicit approval for network and disk use.
- Whisper Base is the only Whisper choice exposed by the new HV4 flow.
- A processing request never downloads a model.
- Public requests use stable IDs (`whisper`, `xlsr`), never repository paths.
- Portuguese, English, Spanish, French, German, Italian, Mandarin Chinese, Japanese, Korean, Arabic, Hindi and Russian stay pinned first, in that order.
- Remaining Whisper languages sort by accent-insensitive Portuguese display name.
- XLS-R support is language-specific and never silently falls back to a checkpoint for another language.

---

## File Structure

- `backend/audio/asr_languages.py`: immutable Whisper language catalogue and public serialization.
- `backend/audio/asr_registry.py`: server-owned recognizer/checkpoint definitions and readiness resolution.
- `backend/audio/asr_adapters.py`: offline Whisper and XLS-R transcription adapters.
- `backend/api/routes_runtime.py`: authenticated `/api/runtime/asr-catalog` endpoint.
- `frontend/js/language-combobox.js`: accessible search/filter/navigation controller.
- `frontend/js/hv4.js`: catalogue normalization and selected-language request field.
- `frontend/index.html`: combobox markup replacing the static language select.
- `frontend/css/styles.css`: combobox/list/status styling.
- `scripts/import_asr_checkpoint.py`: explicit administrator snapshot import and manifest generation.
- `packaging/asr_checkpoints.json`: pinned language/checkpoint metadata; no credentials.
- `requirements.txt`: pinned Transformers runtime dependencies.
- `tests/test_asr_languages.py`, `tests/test_asr_registry.py`, `tests/test_asr_adapters.py`, `tests/test_runtime_asr_catalog.py`: backend tests.
- `tests/test_language_combobox_frontend.js`, `tests/test_hv4_frontend.js`: frontend tests.

### Task 1: Canonical Whisper language catalogue

**Files:**
- Create: `backend/audio/asr_languages.py`
- Modify: `requirements.txt`
- Create: `tests/test_asr_languages.py`

**Interfaces:**
- Produces: `LanguageEntry(code: str, label_pt: str, label_native: str, label_en: str, priority: int | None)`.
- Produces: `whisper_languages() -> tuple[LanguageEntry, ...]` and `language_by_code(code: str) -> LanguageEntry`.
- Consumes later: runtime API and ASR registry.

- [ ] **Step 1: Write the failing priority/order test**

```python
from backend.audio.asr_languages import PRIORITY_CODES, whisper_languages


def test_priority_languages_are_first_and_catalogue_is_complete():
    entries = whisper_languages()
    assert tuple(item.code for item in entries[:12]) == PRIORITY_CODES
    assert len(entries) >= 90
    assert len({item.code for item in entries}) == len(entries)
```

- [ ] **Step 2: Run it and verify the module is missing**

Run: `python3 -m pytest tests/test_asr_languages.py -q`

Expected: FAIL with `ModuleNotFoundError: backend.audio.asr_languages`.

- [ ] **Step 3: Implement the catalogue from Whisper's tokenizer map**

Add `Babel==2.17.0` under the validation/localization dependencies. Use Babel's CLDR locale names for complete Portuguese/native labels and a small alias table for Whisper's legacy codes.

```python
from dataclasses import dataclass
import unicodedata
from babel import Locale
from whisper.tokenizer import LANGUAGES

PRIORITY_CODES = ("pt", "en", "es", "fr", "de", "it", "zh", "ja", "ko", "ar", "hi", "ru")
CLDR_ALIASES = {"jw": "jv", "yue": "zh_Hant_HK", "zh": "zh_Hans"}
PT_OVERRIDES = {"zh": "Chinês mandarim", "yue": "Cantonês"}

@dataclass(frozen=True)
class LanguageEntry:
    code: str
    label_pt: str
    label_native: str
    label_en: str
    priority: int | None

def _sort_key(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(c))

def _entry(code: str, english: str) -> LanguageEntry:
    locale = Locale.parse(CLDR_ALIASES.get(code, code), sep="_")
    label_pt = PT_OVERRIDES.get(code) or locale.get_display_name(Locale.parse("pt_BR")).title()
    label_native = locale.get_display_name(locale).title()
    priority = PRIORITY_CODES.index(code) if code in PRIORITY_CODES else None
    return LanguageEntry(code, label_pt, label_native, english, priority)

def whisper_languages() -> tuple[LanguageEntry, ...]:
    entries = tuple(_entry(code, english) for code, english in LANGUAGES.items())
    return tuple(sorted(entries, key=lambda item: (item.priority is None, item.priority if item.priority is not None else 999, _sort_key(item.label_pt), item.code)))
```

`_entry` must fail if Babel cannot resolve a Whisper code so catalogue drift is caught in tests rather than displayed with an accidental English fallback.

- [ ] **Step 4: Add lookup, serialization and accent-normalization tests**

```python
def test_catalogue_has_localized_search_fields():
    chinese = language_by_code("zh")
    assert chinese.label_pt == "Chinês mandarim"
    assert chinese.label_native == "中文"
    assert chinese.label_en == "chinese"
    assert catalogue_version().startswith("whisper-")
```

- [ ] **Step 5: Run the focused tests**

Run: `python3 -m pytest tests/test_asr_languages.py -q`

Expected: PASS.

- [ ] **Step 6: Record a local checkpoint without committing**

Run: `git diff --check -- backend/audio/asr_languages.py tests/test_asr_languages.py`

Expected: no output.

### Task 2: ASR registry, offline adapters and pinned dependencies

**Files:**
- Create: `backend/audio/asr_registry.py`
- Create: `backend/audio/asr_adapters.py`
- Create: `packaging/asr_checkpoints.json`
- Modify: `requirements.txt`
- Modify: `backend/core/model_paths.py`
- Modify: `backend/core/capabilities.py`
- Create: `tests/test_asr_registry.py`
- Create: `tests/test_asr_adapters.py`

**Interfaces:**
- Consumes: `language_by_code()` from Task 1.
- Produces: `ASRReadiness(model_id, language, status, artifact_id, size_bytes, message)`.
- Produces: `resolve_asr_readiness(model_id: str, language: str, model_root: Path) -> ASRReadiness`.
- Produces: `load_asr_adapter(model_id: str, language: str, model_root: Path) -> ASRAdapter` where every adapter has `transcribe(audio: np.ndarray, sample_rate: int) -> str` and `close() -> None`.
- Produces: `WhisperAdapter.optimization_context() -> WhisperOptimizationContext(model, tokenizer, device)` and `XLSRAdapter.encode_target(text: str) -> torch.Tensor` / `ctc_loss(audio: torch.Tensor, target: torch.Tensor) -> torch.Tensor` for bounded refinement.

- [ ] **Step 1: Pin the new runtime packages and write the dependency assertion**

Append under `# --- Áudio / ASR ---`:

```text
transformers==5.16.1
huggingface-hub==1.29.0
safetensors==0.8.0
tokenizers==0.23.1
sentencepiece==0.2.2
Babel==2.17.0
```

Add to `tests/test_dependency_contract.py`:

```python
def test_xlsr_runtime_dependencies_are_pinned():
    text = (ROOT / "requirements.txt").read_text()
    for line in ("transformers==5.16.1", "huggingface-hub==1.29.0", "safetensors==0.8.0", "tokenizers==0.23.1", "Babel==2.17.0"):
        assert line in text
```

- [ ] **Step 2: Write failing registry tests**

```python
def test_portuguese_xlsr_is_language_specific_and_offline(tmp_path):
    pending = resolve_asr_readiness("xlsr", "pt", tmp_path)
    assert pending.status == "available_to_install"
    assert pending.artifact_id == "xlsr-pt-br"
    assert resolve_asr_readiness("xlsr", "ja", tmp_path).status in {"available_to_install", "unsupported"}

def test_wrong_language_directory_never_counts_as_ready(tmp_path):
    (tmp_path / "xlsr" / "pt").mkdir(parents=True)
    assert resolve_asr_readiness("xlsr", "es", tmp_path).status != "installed"
```

- [ ] **Step 3: Add the pinned Portuguese checkpoint record**

`packaging/asr_checkpoints.json` starts with:

```json
{
  "schema_version": 1,
  "models": [
    {
      "artifact_id": "xlsr-pt-br",
      "public_model_id": "xlsr",
      "language": "pt",
      "repository": "jonatasgrosman/wav2vec2-large-xlsr-53-portuguese",
      "revision": "c01a4786e7a9d5436f1a8505e0fb8fad89571b06",
      "license": "apache-2.0",
      "sample_rate": 16000,
      "destination": "xlsr/pt"
    }
  ]
}
```

Other priority languages are added only with equally pinned, smoke-tested CTC repositories; otherwise the public status remains `unsupported`.

- [ ] **Step 4: Implement fail-closed readiness**

Readiness is `installed` only when the destination contains `config.json`, `preprocessor_config.json`, tokenizer vocabulary files, a model weight file, and `.hidevideo-artifact.json` whose repository, revision and computed aggregate SHA-256 match the catalogue.

```python
def resolve_asr_readiness(model_id, language, model_root):
    if model_id == "whisper":
        path = Path(model_root) / "whisper" / "base.pt"
        return ASRReadiness("whisper", language, "installed" if path.is_file() else "available_to_install", "whisper-base", 145262807, "")
    record = checkpoint_for("xlsr", language)
    if record is None:
        return ASRReadiness("xlsr", language, "unsupported", None, 0, "Nenhum checkpoint CTC validado para este idioma.")
    return verify_checkpoint_directory(record, Path(model_root) / record.destination)
```

- [ ] **Step 5: Implement offline adapters with dependency injection**

```python
class XLSRAdapter:
    def __init__(self, artifact_dir: Path, language: str, *, processor_factory, model_factory):
        self.processor = processor_factory(str(artifact_dir), local_files_only=True)
        self.model = model_factory(str(artifact_dir), local_files_only=True).to("cpu").eval()

    def transcribe(self, audio, sample_rate):
        inputs = self.processor(audio, sampling_rate=sample_rate, return_tensors="pt")
        with torch.inference_mode():
            token_ids = self.model(**inputs).logits.argmax(dim=-1)
        return self.processor.batch_decode(token_ids)[0].strip()

    def encode_target(self, text):
        ids = self.processor.tokenizer(text, add_special_tokens=False).input_ids
        if not ids:
            raise ValueError("xlsr_target_unencodable")
        return torch.tensor(ids, dtype=torch.long)

    def ctc_loss(self, audio, target):
        inputs = self.processor(audio, sampling_rate=16000, return_tensors="pt")
        logits = self.model(inputs.input_values).logits
        log_probs = logits.log_softmax(dim=-1).transpose(0, 1)
        input_lengths = torch.tensor([log_probs.shape[0]], dtype=torch.long)
        target_lengths = torch.tensor([target.numel()], dtype=torch.long)
        return torch.nn.functional.ctc_loss(
            log_probs, target.unsqueeze(0), input_lengths, target_lengths,
            blank=self.processor.tokenizer.pad_token_id, zero_infinity=True,
        )
```

The Whisper adapter must load only `base` from `whisper_download_root()` and call `transcribe(..., language=language, fp16=False)`.

- [ ] **Step 6: Test model disposal and no-network behavior**

Patch the factories and assert `local_files_only=True`; assert `close()` removes strong references and invokes `backend.core.device.cleanup_device_memory()` before the next adapter is loaded.

- [ ] **Step 7: Run focused tests**

Run: `python3 -m pytest tests/test_dependency_contract.py tests/test_asr_registry.py tests/test_asr_adapters.py tests/test_offline_model_loading.py -q`

Expected: PASS.

### Task 3: Authenticated catalogue API

**Files:**
- Modify: `backend/api/routes_runtime.py`
- Create: `tests/test_runtime_asr_catalog.py`

**Interfaces:**
- Consumes: catalogue and readiness from Tasks 1-2.
- Produces: `GET /api/runtime/asr-catalog` with `{schema_version, catalogue_version, languages, models}`.

- [ ] **Step 1: Write the failing endpoint-shape test**

```python
def test_asr_catalogue_is_bounded_and_has_priority_first(tmp_path):
    payload = asyncio.run(runtime_asr_catalog(model_root=tmp_path))
    assert payload["schema_version"] == 1
    assert [item["code"] for item in payload["languages"][:3]] == ["pt", "en", "es"]
    assert set(payload["languages"][0]["models"]) == {"whisper", "xlsr"}
    assert "repository" not in str(payload)
```

- [ ] **Step 2: Implement the endpoint without leaking internal paths**

```python
@router.get("/asr-catalog")
async def runtime_asr_catalog(model_root=Depends(_model_root)):
    return build_public_asr_catalog(Path(model_root))
```

Each language model entry exposes only `id`, `status`, `size_bytes`, and a localized message. Repository names, checksums and filesystem paths stay admin-only.

- [ ] **Step 3: Run API/security tests**

Run: `python3 -m pytest tests/test_runtime_asr_catalog.py tests/test_security_hardening.py tests/test_cache_policy.py -q`

Expected: PASS and authenticated responses remain `private, no-store`.

### Task 4: Searchable accessible language combobox

**Files:**
- Create: `frontend/js/language-combobox.js`
- Modify: `frontend/index.html`
- Modify: `frontend/css/styles.css`
- Modify: `frontend/js/app.js`
- Modify: `frontend/js/hv4.js`
- Modify: `frontend/service-worker.js`
- Create: `tests/test_language_combobox_frontend.js`
- Modify: `tests/test_hv4_frontend.js`
- Modify: `tests/test_service_worker_cache.js`

**Interfaces:**
- Consumes: `GET /api/runtime/asr-catalog`.
- Produces: `LanguageCombobox.create(root, {items, value, onChange})` and `normalizeSearch(value)`.
- Produces: selected language code in `APP_STATE.config.hv4_language`.

- [ ] **Step 1: Write failing accent-insensitive filtering tests**

```javascript
const { filterLanguages } = require('../frontend/js/language-combobox.js');
const items = [
  { code: 'pt', label_pt: 'Português', label_native: 'Português', label_en: 'portuguese', priority: 0 },
  { code: 'zh', label_pt: 'Chinês mandarim', label_native: '中文', label_en: 'chinese', priority: 6 },
];
assert.deepStrictEqual(filterLanguages(items, 'portugues').map(x => x.code), ['pt']);
assert.deepStrictEqual(filterLanguages(items, '中文').map(x => x.code), ['zh']);
assert.deepStrictEqual(filterLanguages(items, 'ZH').map(x => x.code), ['zh']);
```

- [ ] **Step 2: Replace the native select with ARIA combobox markup**

```html
<div id="hv4-language-combobox" class="language-combobox">
  <label for="hv4-language-search">Idioma</label>
  <input id="hv4-language-search" role="combobox" aria-autocomplete="list"
         aria-expanded="false" aria-controls="hv4-language-options" autocomplete="off">
  <input id="hv4-language" type="hidden" value="pt">
  <ul id="hv4-language-options" role="listbox" hidden></ul>
  <p id="hv4-language-status" class="hint" aria-live="polite"></p>
</div>
```

- [ ] **Step 3: Implement keyboard and pointer behavior**

Support ArrowUp/ArrowDown, Enter, Escape, Tab, pointer selection, a clear button, restored selection, and no-result feedback. Keep at most 100 rendered options and never reorder the server response.

- [ ] **Step 4: Load the catalogue during authenticated app bootstrap**

On failure, render the twelve priority languages from a bundled emergency list and mark XLS-R readiness unknown; do not fabricate installed state.

- [ ] **Step 5: Update HV4 request validation**

Remove the two-letter regex from `validateHV4Config`; validate membership in the loaded catalogue. Force `hv4_model: 'base'`, `hv4_primary_asr: 'whisper'`, and persist the selected validation IDs separately.

- [ ] **Step 6: Run frontend tests and cache-version test**

Run: `node tests/test_language_combobox_frontend.js && node tests/test_hv4_frontend.js && node tests/test_service_worker_cache.js`

Expected: all commands PASS.

### Task 5: Explicit administrator checkpoint import

**Files:**
- Create: `scripts/import_asr_checkpoint.py`
- Modify: `backend/api/routes_admin_models.py`
- Modify: `frontend/admin.html`
- Modify: `frontend/js/admin-models.js`
- Create: `tests/test_import_asr_checkpoint.py`
- Modify: `tests/test_admin_model_api.py`
- Modify: `tests/test_admin_modules_frontend.js`

**Interfaces:**
- Consumes: checkpoint catalogue from Task 2.
- Produces: administrator-only install action that records aggregate hash, bytes and pinned revision before the directory becomes ready.

- [ ] **Step 1: Write a failing import integrity test with a fake snapshot**

```python
def test_import_records_pinned_revision_and_aggregate_hash(tmp_path):
    result = import_checkpoint("xlsr-pt-br", tmp_path, snapshot_downloader=fake_snapshot)
    evidence = json.loads((result / ".hidevideo-artifact.json").read_text())
    assert evidence["revision"] == "c01a4786e7a9d5436f1a8505e0fb8fad89571b06"
    assert len(evidence["sha256"]) == 64
    assert evidence["size_bytes"] > 0
```

- [ ] **Step 2: Implement download-to-temporary, smoke-test, atomic promotion**

The script calls `snapshot_download(repository, revision=revision, local_dir=temp, allow_patterns=["*.json", "*.txt", "*.bin", "*.safetensors"])`, verifies license/revision, loads processor/model with `local_files_only=True`, transcribes a one-second fixture, writes evidence, then atomically renames the temporary directory into `xlsr/pt`. A failure leaves the previous installed directory untouched.

- [ ] **Step 3: Add the admin API action with existing controls**

Require administrator role, enabled 2FA, same-origin request and confirmation string `INSTALAR`. Return a task identifier and bounded progress; never return storage keys or credentials.

- [ ] **Step 4: Add size/status controls to the admin page**

Display language, model, revision short hash, license, size before download, installed state and explicit install button. The ordinary HV4 page links to admin installation only for administrators.

- [ ] **Step 5: Run admin and import tests**

Run: `python3 -m pytest tests/test_import_asr_checkpoint.py tests/test_admin_model_api.py -q && node tests/test_admin_modules_frontend.js`

Expected: PASS.

### Task 6: Plan-level verification checkpoint

- [ ] **Step 1: Run the complete affected suite**

Run: `python3 -m pytest tests/test_asr_languages.py tests/test_asr_registry.py tests/test_asr_adapters.py tests/test_runtime_asr_catalog.py tests/test_import_asr_checkpoint.py tests/test_admin_model_api.py tests/test_dependency_contract.py tests/test_offline_model_loading.py -q`

Run: `node tests/test_language_combobox_frontend.js && node tests/test_hv4_frontend.js && node tests/test_admin_modules_frontend.js`

Expected: all PASS.

- [ ] **Step 2: Verify no job-time network dependency**

Run the adapter tests with `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1`; both installed adapters work and a missing XLS-R artifact fails before job creation with `model_artifact_missing:xlsr:pt`.

- [ ] **Step 3: Review the local diff without committing**

Run: `git diff --check && git status --short`

Expected: no whitespace errors; only intended and pre-existing user files are listed.
