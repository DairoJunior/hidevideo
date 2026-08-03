# Hide Video 4 — Local ASR Robustness Lab Design

## Goal

Add Hide Video 4 as a local macOS experiment for measuring how a chosen offline ASR model reacts to an audio perturbation targeted at user-supplied Text B, while preserving the original video and isolating all behavior from Hide Video 1, 2, and 3.

HV4 is a robustness experiment, not evidence that any platform will approve content. Version 1 does not upload media, call platform APIs, or claim transfer to Meta, Google, TikTok, or another closed moderation system.

## Scope

Version 1 provides a complete local backend and web UI path:

- Text A comes automatically from the uploaded video's existing audio track.
- The user enters Text B in a dedicated required text field.
- The user selects language, Whisper model, epsilon, and optimization steps.
- The backend processes only the audio for HV4; video frames remain unchanged.
- The result reports the original transcript, target Text B, resulting local-ASR transcript, perturbation magnitude, SNR, and whether the target was matched.
- The existing standalone HV4 scripts remain available for controlled experiments.

The earlier low-volume Text B mixing/TTS proof of concept remains reference material. It is not the primary HV4 web path because the existing experiment showed that linear mixing did not reliably separate human and ASR perception.

## Isolation Requirements

- Existing HV1, HV2, and HV3 defaults, controls, request payloads, pipelines, and result behavior must remain unchanged.
- Selecting HV4 reveals only `config-hv4` and hides the three existing mode configuration panels.
- The shared audio-perturbation controls used by earlier modes must not be automatically enabled for HV4.
- The orchestrator must branch to a dedicated HV4 function before entering the frame-processing pipeline.
- HV4 fields are validated only when `hide_mode` is `hide_video_4`.
- No unrelated refactoring is included.

## Components

### ASR attack core

`backend/audio/asr_attack.py` owns waveform optimization and the end-to-end video-audio operation. It extracts 16 kHz mono audio, processes bounded windows, writes the perturbed audio, remuxes it with untouched video frames, and optionally verifies both waveforms with the same local Whisper model.

The core must validate non-empty Text B, finite waveform values, supported models and language syntax, epsilon bounds, step bounds, and the presence of an audio stream. Temporary files are isolated and automatically removed.

### Backend integration

`backend/api/routes_process.py` accepts `hide_video_4` and its settings. `backend/pipeline/orchestrator.py` dispatches HV4 to a dedicated audio-only path, preserves metadata processing behavior, records metrics, and completes the existing job lifecycle.

`backend/requirements.txt` declares the local Whisper dependency needed by a clean installation.

### Web UI

`frontend/index.html` receives a fourth mode card and a dedicated configuration panel containing:

- required Text B textarea;
- language selector, initially Portuguese;
- local Whisper model selector (`tiny`, `base`, or `small`);
- epsilon control constrained to the backend range;
- step control constrained to the backend range;
- concise guidance that shorter targets converge more easily and stronger settings can make perturbations more noticeable;
- a local-research notice with no platform-approval claim;
- its own process button and time/progress area.

`frontend/js/app.js` owns HV4 state, control synchronization, client-side required-text validation, request serialization, mode-panel visibility, process-button state, and result rendering. Existing mode code paths retain their current state values.

### Standalone CLI

`cli.py` accepts `hide_video_4` and the same essential settings so local terminal and web runs use the same backend implementation. The already isolated scripts remain diagnostic tools rather than duplicated production implementations.

## Data Flow

1. The user uploads a video through the existing local upload flow.
2. The user selects HV4, enters Text B, and chooses bounded settings.
3. The browser sends the existing process request plus HV4-only fields.
4. The API validates the request and starts the existing job mechanism.
5. The orchestrator dispatches directly to the HV4 audio path.
6. The ASR core extracts Text A audio, optimizes a bounded perturbation toward Text B in local Whisper windows, verifies the result, and remuxes the audio with the original video frames.
7. The result view reports measured local-ASR outcomes and exposes the processed local file through the existing export flow.

## Error Handling

- Empty Text B is rejected in the browser and API with a direct message.
- Missing audio, unavailable ffmpeg, unavailable Whisper, invalid parameters, model-loading failures, and mux failures become failed jobs with actionable messages.
- A target miss is a completed experiment with `target_matched: false`, not a processing failure.
- No result text says or implies that a third-party moderation system will behave like the local model.
- Partial output is not presented as successful if extraction, optimization, or remuxing fails.

## Verification

Automated tests cover:

- request validation for HV4 and unchanged acceptance of HV1–3;
- direct HV4 orchestrator dispatch without frame-pipeline execution;
- target-token construction, perturbation bounds, metric calculation, and target-match normalization;
- frontend payload construction and required-text validation;
- CLI argument mapping;
- regression smoke tests for existing hide-mode selection and payloads.

Local verification includes Python compilation, focused tests, the full available test suite, JavaScript syntax checking, and an end-to-end run on a short synthetic video. The E2E acceptance criteria are a playable result with unchanged video dimensions/frame count, a valid audio stream, reported transcripts and metrics, and no changes to HV1–3 processing behavior.

## Deferred Work

- Windows packaging and cross-platform TTS.
- Docker/VPS deployment.
- Ensemble or transfer evaluation across multiple open ASR models.
- Any interaction with third-party platforms or moderation endpoints.
