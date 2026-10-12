# Shared Model Runtime for HV2 and HV7

**Date:** 2026-10-11
**Status:** Proposed for implementation

## Objective

Create a shared, truthful model runtime for the Hide Video system and integrate
it first with HV2 and HV7. The runtime must distinguish processing models from
independent validation models, reject missing or incompatible task-specific
weights, expose readiness without downloading models during a request, and
preserve the existing HV2/HV7 processing behavior.

The work improves local privacy and robustness experiments. It does not claim
or measure guaranteed behavior against external platforms or proprietary
detection systems.

## Current Problems

The repository currently has several independent singleton loaders and model
paths. Some task-specific wrappers fall back to ImageNet backbones with
untrained task heads when their expected weights are absent. Those fallbacks
can produce output while not representing ArcFace, CosFace, AdaFace, DBNet, or
an NSFW classifier as named in the interface.

HV2 and HV7 also share visual protection controls, but their model readiness is
not expressed as one contract. The HV7 mode card still contains legacy copy
that describes an audio-only A/B laboratory even though the implemented flow
is HV2 protection, edits and variations, followed by Hide Audio AAC 5.1.

## Scope

### Included in the first delivery

- A server-owned catalog of model capabilities and runtime profiles.
- Explicit roles for `processor`, `validator`, and `auditor` models.
- Readiness states that distinguish installed, missing, incompatible,
  disabled, and optional models.
- Fail-closed behavior for OCR, face, and content classifiers that require
  task-specific weights.
- No network model download inside processing requests.
- HV2 and HV7 integration with the shared readiness contract.
- Preservation of HV2 LSB, DCT/QIM/ECC, variations, audio perturbations, and
  metadata behavior.
- Preservation of HV7 AAC 5.1 construction and LFE gain behavior.
- Correct HV7 interface copy and admin diagnostics.
- Tests covering catalog validation, missing weights, HV2/HV7 request
  behavior, and frontend descriptions.

### Deferred integrations

- HV1, HV3, HV4, HV5, HV6, Hide Image 1, and Hide Image 2 will consume the
  same runtime in later deliveries.
- V-JEPA 2 and Qwen2.5-Omni remain cloud validation/audit candidates. They are
  not installed or placed in the synchronous processing path in this delivery.
- Generative image, video, voice, and music editing remains a separate future
  module because it changes content, cost, latency, and rights requirements.
- No attempt is made to reproduce or bypass a proprietary platform model.

## Architecture

### 1. Capability catalog

A small declarative catalog defines stable capability IDs rather than exposing
library-specific model names throughout pipelines. Initial capabilities are:

- `vision_semantic`: current CLIP-compatible processor, with SigLIP 2 as the
  planned successor after measured integration.
- `object_detection`: current YOLO processor, with a separately versioned
  production candidate.
- `ocr_detection`: a differentiable processor with verified OCR weights and
  PP-OCRv5 as an independent validator.
- `face_embedding`: a differentiable processor with verified face-recognition
  weights and a licensed InsightFace package as an independent validator.
- `speech_recognition`: a smaller Whisper processor and Whisper
  large-v3-turbo validator on capable workers.
- `audio_semantic`: an optional CLAP validator.
- `video_temporal`: a deferred V-JEPA 2 validator.
- `multimodal_audit`: a deferred Qwen2.5-Omni auditor.

Each entry records role, provider, model identifier, required artifacts,
supported devices, minimum memory class, license note, and enabled state.

### 2. Readiness service

The readiness service resolves the catalog against installed artifacts and the
worker device. It performs inexpensive checks only: file existence, manifest
identity, configured provider, supported execution device, and optional
checksum metadata. It never loads a large model merely to render the UI.

Readiness is returned as structured data suitable for worker health checks and
an admin-only diagnostics view. Common users receive simple availability
messages without local paths or infrastructure details.

### 3. Strict task adapters

Existing OCR, face, and content-specific wrappers must stop pretending to be a
trained task model when their weights are absent. Their loaders will either:

1. load a verified task-specific artifact; or
2. raise a typed `ModelCapabilityUnavailable` error before processing begins.

Generic ImageNet features may still be used when explicitly declared as a
generic feature extractor, but never under a task-specific model name.

### 4. Processor and validator separation

The model that participates in a differentiable processing objective is a
processor. A different, held-out model measures the result as a validator.
Validator scores are experimental local measurements and cannot be presented
as external-platform outcomes.

Non-differentiable ONNX or Paddle models are valid validators even when they
cannot replace a PyTorch processor. This allows PP-OCRv5 and InsightFace to add
real evaluation value without forcing an unsafe rewrite of the gradient path.

### 5. HV2 and HV7 composition

HV2 remains centered on LSB or DCT/QIM/ECC. Model-backed Anti-OCR and Anti-Face
are conditional capabilities. If a requested capability is unavailable, the
job is rejected before video work begins with a clear remediation message.

HV7 continues to reuse the HV2 visual configuration, run edits and variations,
and then build the AAC 5.1 Hide Audio track. Whisper and CLAP are validators;
they do not replace FFmpeg channel construction or alter the MP3 placed in LFE.

The server remains authoritative for non-admin LFE attenuation and model
availability. Frontend controls cannot override server readiness or licensing.

## User Interface

The standard HV2/HV7 flow keeps the current system design. Common users see
only whether an optional protection is available and receive a direct message
when it is not.

Administrators receive a compact diagnostics section showing capability,
model/provider, role, state, and reason. Local paths, checksums, and detailed
hardware facts remain server-side unless required for debugging.

The HV7 mode card and guide must describe the actual order:

`HV2 protection -> edits/variations -> Hide Audio 5.1 -> validation`

The copy must not describe HV7 as audio-only or claim that its video stream is
always copied without decoding.

## Errors and Degradation

- Requested required capability unavailable: reject before job creation.
- Optional validator unavailable: process the video, record validation as
  skipped, and show that status only where validation is displayed.
- Artifact identity or checksum mismatch: mark incompatible and reject its use.
- Worker lacks required device or memory class: route only when a compatible
  worker exists; otherwise return a capacity/readiness error.
- Model load fails after readiness: fail the requested model-backed operation;
  never substitute an untrained fallback.
- HV2 base protection and HV7 Hide Audio retain their existing atomic failure
  behavior.

## Model Rollout Policy

Model upgrades are configuration changes backed by a benchmark report, not
silent dependency updates. A candidate must be measured for quality, latency,
peak memory, artifact size, device compatibility, and license before becoming
the default.

Initial recommended candidates are SigLIP 2 for image-language semantics,
PP-OCRv5 for OCR validation, a commercially licensed InsightFace-compatible
package for face validation, Whisper large-v3-turbo for ASR validation, and
LAION-CLAP for audio semantics. Their presence in the catalog does not mean
they are automatically downloaded or enabled.

## Testing

- Unit tests for catalog parsing and readiness state transitions.
- Unit tests proving missing OCR/face task weights raise the typed error.
- Regression tests proving no random or ImageNet-only task head is loaded as a
  named OCR/face/content classifier.
- Request tests for HV2 and HV7 capability preflight.
- HV7 integration tests preserving base plus variations, AAC 5.1, LFE energy,
  and admin/non-admin gain normalization.
- Frontend tests for corrected HV7 copy and admin-only diagnostics.
- Existing full Python and JavaScript suites remain the release gate.

## Success Criteria

1. HV2 and HV7 preserve their currently tested output contracts.
2. A missing task-specific model can no longer run behind a misleading name.
3. Model readiness is resolved once through a shared contract.
4. Optional validators may be absent without breaking LSB/DCT or Hide Audio.
5. The HV7 interface accurately describes the implemented pipeline.
6. No request-triggered model download or external-platform guarantee exists.
7. The design permits later module adoption without duplicating loaders or
   readiness logic.

