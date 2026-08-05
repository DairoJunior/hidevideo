# Hide Video 4 Local Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish the local HV4 backend, CLI, and web UI integration while proving that HV1, HV2, and HV3 retain their existing behavior.

**Architecture:** HV4 branches from the orchestrator into a dedicated audio-only pipeline backed by the existing `backend.audio.asr_attack` module. The API, CLI, and browser expose only bounded HV4 settings; the current frame pipelines and their state remain untouched.

**Tech Stack:** Python 3, FastAPI/Pydantic, PyTorch, openai-whisper, NumPy, ffmpeg, vanilla HTML/CSS/JavaScript, unittest.

## Global Constraints

- All work remains local; do not commit, push, or create a pull request.
- Preserve all existing uncommitted files and edits.
- Do not change HV1, HV2, or HV3 defaults, payload values, processing branches, or result behavior.
- Do not upload media or call third-party moderation services.
- Describe outcomes only as measurements against the selected local ASR model.
- Use test-first development for every production behavior change.

---

### Task 1: Stabilize HV4 core contracts and metrics

**Files:**
- Modify: `backend/audio/asr_attack.py`
- Create: `tests/test_hv4_asr_attack.py`

**Interfaces:**
- Consumes: mono `numpy.ndarray` waveforms in `float32`, target text, a local Whisper-compatible model and tokenizer.
- Produces: `normalize_transcript(text: str) -> str`, `target_match(transcript: str, target: str) -> bool`, `perturbation_metrics(original: np.ndarray, adversarial: np.ndarray) -> dict`, and the existing `attack_video_audio(...) -> dict` with `target_matched`, `snr_db`, and `linf`.

- [ ] **Step 1: Write failing unit tests for normalization and metrics**

```python
import unittest
import numpy as np

from backend.audio.asr_attack import normalize_transcript, perturbation_metrics, target_match


class HV4MetricsTests(unittest.TestCase):
    def test_target_match_ignores_case_accents_and_punctuation(self):
        self.assertTrue(target_match("Receitas saudáveis!", "receitas saudaveis"))

    def test_metrics_report_linf_and_finite_snr(self):
        original = np.array([0.2, -0.2, 0.1], dtype=np.float32)
        adversarial = original + np.array([0.01, -0.005, 0.0], dtype=np.float32)
        metrics = perturbation_metrics(original, adversarial)
        self.assertAlmostEqual(metrics["linf"], 0.01, places=5)
        self.assertTrue(np.isfinite(metrics["snr_db"]))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the focused test and verify RED**

Run: `python -m unittest tests.test_hv4_asr_attack -v`

Expected: import failure because the three public helpers do not exist yet.

- [ ] **Step 3: Implement the minimal public helpers and use them in verification**

Implement accent-insensitive normalization with `unicodedata`, exact normalized target matching, and metrics that guard silent audio and zero perturbation with a small denominator. Replace duplicated metric math in `attack_video_audio` with the helper and add `target_matched` to its result.

- [ ] **Step 4: Run the focused test and verify GREEN**

Run: `python -m unittest tests.test_hv4_asr_attack -v`

Expected: two tests pass.

---

### Task 2: Validate API settings without changing existing modes

**Files:**
- Modify: `backend/api/routes_process.py`
- Create: `tests/test_hv4_request.py`

**Interfaces:**
- Consumes: `ProcessRequest` JSON-compatible fields.
- Produces: validated HV4 fields `hv4_target_text`, `hv4_language`, `hv4_model`, `hv4_epsilon`, and `hv4_steps`; the target is required only for HV4.

- [ ] **Step 1: Write failing request-contract tests**

```python
import unittest
from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest


class HV4RequestTests(unittest.TestCase):
    def test_existing_modes_do_not_require_hv4_target(self):
        for mode in ("hide_video_1", "hide_video_2", "hide_video_3"):
            self.assertEqual(ProcessRequest(video_id="v", hide_mode=mode).hide_mode, mode)

    def test_hv4_requires_nonempty_target(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(video_id="v", hide_mode="hide_video_4", hv4_target_text="   ")

    def test_hv4_accepts_bounded_settings(self):
        request = ProcessRequest(
            video_id="v", hide_mode="hide_video_4", hv4_target_text="receitas",
            hv4_language="pt", hv4_model="tiny", hv4_epsilon=0.01, hv4_steps=150,
        )
        self.assertEqual(request.hv4_target_text, "receitas")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the focused test and verify its current failure or expose validator ordering defects**

Run: `python -m unittest tests.test_hv4_request -v`

Expected: at least one HV4 contract test fails until validation is mode-aware and deterministic.

- [ ] **Step 3: Implement model-level HV4 validation**

Use a Pydantic `model_validator(mode="after")` so target validation never depends on field ordering. Preserve every existing field default and pattern.

- [ ] **Step 4: Run focused and regression tests**

Run: `python -m unittest tests.test_hv4_request -v`

Expected: three tests pass, including all existing modes.

---

### Task 3: Prove isolated orchestrator dispatch

**Files:**
- Modify: `backend/pipeline/orchestrator.py`
- Create: `tests/test_hv4_orchestrator.py`

**Interfaces:**
- Consumes: a job whose config contains `hide_mode="hide_video_4"` and bounded HV4 settings.
- Produces: a completed result with `hide_mode="hide_video_4"`, nested `hv4` metrics, metadata status, and output path, without invoking frame extraction or attack creation.

- [ ] **Step 1: Write a failing dispatch test**

```python
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.pipeline.orchestrator import run_pipeline


class FakeJob:
    def __init__(self, root):
        self.job_id = "hv4-test"
        self.output_video_path = Path(root) / "out.mp4"
        self.config = {
            "hide_mode": "hide_video_4", "hv4_target_text": "receitas",
            "hv4_language": "pt", "hv4_model": "tiny",
            "hv4_epsilon": 0.01, "hv4_steps": 20, "metadata_clean": False,
        }


class HV4DispatchTests(unittest.TestCase):
    def test_hv4_bypasses_frame_pipeline(self):
        with TemporaryDirectory() as root, \
             patch("backend.audio.asr_attack.attack_video_audio", return_value={"target_matched": True}), \
             patch("backend.pipeline.orchestrator.extract_frames", side_effect=AssertionError("frame path used")), \
             patch("backend.pipeline.orchestrator.get_video_info", return_value={}), \
             patch("backend.pipeline.orchestrator.job_manager"):
            result = run_pipeline(FakeJob(root), str(Path(root) / "input.mp4"))
        self.assertEqual(result["hide_mode"], "hide_video_4")
        self.assertTrue(result["hv4"]["target_matched"])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the test and verify RED if the result contract or dispatch is incomplete**

Run: `python -m unittest tests.test_hv4_orchestrator -v`

Expected: failure identifies any incomplete import, dispatch, or result contract.

- [ ] **Step 3: Make the smallest orchestrator corrections**

Keep the HV4 branch before quality/frame setup, retain lazy import of Whisper code, use the existing job progress/completion functions, and report a target miss as a completed experiment.

- [ ] **Step 4: Run the focused test and verify GREEN**

Run: `python -m unittest tests.test_hv4_orchestrator -v`

Expected: one test passes and `extract_frames` is never called.

---

### Task 4: Add local CLI parity

**Files:**
- Modify: `cli.py`
- Create: `tests/test_hv4_cli.py`

**Interfaces:**
- Consumes: `--hide-mode hide_video_4 --hv4-target-text TEXT` plus model, language, epsilon, and steps.
- Produces: the same config keys consumed by `_run_hv4_pipeline` and a local-ASR summary.

- [ ] **Step 1: Write failing CLI mapping tests**

```python
import unittest
from argparse import Namespace

from cli import build_config


class HV4CliTests(unittest.TestCase):
    def test_build_config_maps_hv4_fields(self):
        values = {
            "hide_mode": "hide_video_4", "hv4_target_text": "receitas",
            "hv4_language": "pt", "hv4_model": "tiny", "hv4_epsilon": 0.01,
            "hv4_steps": 150,
        }
        defaults = {
            "target_model": "both", "method": "pgd", "quality": "standard", "eps": 4,
            "clip_target": "an empty room", "yolo_mode": "suppress", "lambda_yolo": .5,
            "lambda_clip": .5, "batch_size": 8, "lambda_ocr": 1.0,
            "ocr_feature_weight": .5, "uap_mode": False, "uap_sample_size": 16,
            "uap_epochs": 1, "ensemble": False, "ensemble_models": [],
            "compression_robust": False, "hash_attack": False, "lambda_hash": .3,
            "embedding_diversity": False, "lambda_diversity": .3,
            "audio_perturb": False, "audio_intensity": .5, "audio_mode": "combined",
            "lsb_mode": "cloak", "lsb_intensity": 80, "lsb_bits": 1,
        }
        config = build_config(Namespace(**(defaults | values)))
        self.assertEqual(config["hv4_target_text"], "receitas")
        self.assertEqual(config["hv4_steps"], 150)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the focused test and verify RED**

Run: `python -m unittest tests.test_hv4_cli -v`

Expected: missing HV4 keys in the returned config.

- [ ] **Step 3: Add CLI arguments, config mapping, validation, and summary**

Add the fourth choice, a dedicated argument group, required-target validation when HV4 is selected, and an HV4 summary showing target, local transcript, match status, SNR, and L-infinity value. Do not change earlier-mode argument defaults.

- [ ] **Step 4: Run focused tests and help smoke test**

Run: `python -m unittest tests.test_hv4_cli -v`

Run: `python cli.py --help`

Expected: tests pass and help lists HV4 options.

---

### Task 5: Add the isolated HV4 web panel

**Files:**
- Modify: `frontend/index.html`
- Modify: `frontend/js/app.js`
- Modify: `frontend/css/styles.css`
- Create: `tests/test_hv4_frontend.py`

**Interfaces:**
- Consumes: values from `hv4-target-text`, `hv4-language`, `hv4-model`, `hv4-epsilon-slider`, and `hv4-steps-slider`.
- Produces: HV4 request fields in both single and batch requests, client-side empty-target errors, isolated panel visibility, and a dedicated processing button.

- [ ] **Step 1: Write failing static integration tests**

```python
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class HV4FrontendTests(unittest.TestCase):
    def test_hv4_panel_and_controls_exist(self):
        html = (ROOT / "frontend/index.html").read_text()
        for element_id in (
            "mode-hv4", "config-hv4", "hv4-target-text", "hv4-language",
            "hv4-model", "hv4-epsilon-slider", "hv4-steps-slider", "btn-process-hv4",
        ):
            self.assertIn(f'id="{element_id}"', html)

    def test_javascript_serializes_hv4_fields_and_toggles_four_panels(self):
        js = (ROOT / "frontend/js/app.js").read_text()
        for token in ("hv4_target_text", "hv4_language", "hv4_model", "hv4_epsilon", "hv4_steps"):
            self.assertIn(token, js)
        self.assertIn("config-hv4", js)
        self.assertIn("btn-process-hv4", js)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the focused test and verify RED**

Run: `python -m unittest tests.test_hv4_frontend -v`

Expected: missing HV4 card, panel, controls, and serialization tokens.

- [ ] **Step 3: Add minimal HV4 markup and styling**

Add a fourth card labelled as a local ASR experiment, the dedicated panel and controls from the design, a research-only notice, and styles that reuse the existing card/grid/button system. Do not edit text or markup inside existing mode panels.

- [ ] **Step 4: Add HV4 state and event handling**

Extend the default config only with HV4 keys. Add `initHV4Controls()`, four-panel visibility handling in both initialization paths, a dedicated button mapping, empty-target validation before requests, and HV4 fields in both single and batch payload builders. Hide shared audio controls while HV4 is selected and restore their existing visibility rules for HV1–3.

- [ ] **Step 5: Run frontend tests and JavaScript syntax verification**

Run: `python -m unittest tests.test_hv4_frontend -v`

Run: `node --check frontend/js/app.js`

Expected: tests pass and Node reports no syntax errors.

---

### Task 6: Declare dependency and run local end-to-end verification

**Files:**
- Modify: `backend/requirements.txt`
- Modify: `scripts/run.sh` only if its existing environment bootstrap cannot import Whisper after requirements installation.
- Test: `tests/test_hv4_asr_attack.py`
- Test: `tests/test_hv4_request.py`
- Test: `tests/test_hv4_orchestrator.py`
- Test: `tests/test_hv4_cli.py`
- Test: `tests/test_hv4_frontend.py`

**Interfaces:**
- Consumes: the project's local virtual environment and a short synthetic MP4 with an audio stream.
- Produces: a locally runnable web app and CLI with verifiable HV4 output.

- [ ] **Step 1: Add the pinned Whisper dependency**

Add the installed compatible `openai-whisper` version to `backend/requirements.txt`. Do not modify Torch pins unless an actual clean-install conflict is reproduced.

- [ ] **Step 2: Run all automated tests**

Run: `python -m unittest discover -s tests -v`

Expected: all HV4 and regression tests pass.

- [ ] **Step 3: Compile Python and validate JavaScript**

Run: `python -m compileall backend cli.py scripts`

Run: `node --check frontend/js/app.js`

Expected: both commands exit zero without syntax errors.

- [ ] **Step 4: Run a short CLI end-to-end experiment**

Run the existing local test fixture, if present, through:

```bash
python cli.py -i /absolute/path/to/input.mp4 -o /private/tmp/hv4-local-output.mp4 \
  --hide-mode hide_video_4 --hv4-target-text "receitas saudaveis" \
  --hv4-model tiny --hv4-language pt --hv4-epsilon 0.01 --hv4-steps 20
```

Expected: output MP4 exists, has a valid video stream and audio stream, and the summary reports local original/adversarial transcripts and `target_matched` without any platform claim.

- [ ] **Step 5: Smoke-test the local web app**

Start with the existing `scripts/run.sh`, open the local page, upload the same short fixture, select HV4, submit Text B, and verify progress, completion metrics, and export. Then select each HV1–3 card and confirm its original panel and process button still appear.

- [ ] **Step 6: Inspect the final workspace diff without staging**

Run: `git diff --check`

Run: `git status --short`

Expected: no whitespace errors; all files remain local and unstaged.
