# Model capability runtime

HV2 and HV7 share a backend capability catalog and preparation gate. The catalog
separates processors selected for a job from independent validation candidates.
Catalog entries do not install models by themselves. No processor may be enabled
merely by changing frontend state: verified task weights, backend integration,
and acceptance checks remain operator responsibilities. The AntelopeV2 face
validator is the exception with a complete install/runtime path in this release;
its use was separately authorized by the operator.

## Artifact layout

Set `ADVERSARIAL_VIDEO_MODEL_DIR` to the model root before starting the application
and workers. Without it, the application and CPU workers inspect
`backend/model_weights`; the GPU preparation helper defaults to
`/var/lib/hidevideo/models`. Local Docker maps `.local-data/model_weights` into
`/data/model_weights`. Every path below is relative to the model root, and all
files in a row must be regular files for local inspection readiness. Distributed
readiness additionally requires verification against the active release below.

| Capability ID | Role | Required artifacts |
| --- | --- | --- |
| `ocr_processor` | Processor | `ocr/dbnet_resnet18.pt` |
| `face_processor` | Processor | `face/arcface_r50.pt`, `face/face_detector.pt` |
| `face_ensemble_processor` | Processor | `face/cosface_r34.pt`, `face/adaface_mbv3.pt` |
| `content_classifier_processor` | Processor | `nsfw/nsfw_mobilenetv2.pt` |
| `vision_semantic_validator` | Validator, not integrated | `siglip2/model.safetensors`, `siglip2/config.json` |
| `ocr_validator` | Validator, not integrated | `ppocrv5/inference.pdiparams`, `ppocrv5/inference.yml` |
| `face_validator` | Independent post-processing validator | `insightface/antelopev2/glintr100.onnx`, `insightface/antelopev2/scrfd_10g_bnkps.onnx` |
| `speech_validator` | Validator, not integrated | `whisper/turbo.pt` |
| `audio_semantic_validator` | Validator, not integrated | `clap/music_audioset_epoch_15_esc_90.14.pt` |
| `video_temporal_validator` | Validator | None declared; disabled |
| `multimodal_auditor` | Auditor | None declared; disabled |

The named PyTorch task loaders accept the corresponding basename directly under
the root as a legacy fallback, preferring the catalog path when both exist.
Capability inspection and preflight recognize only the paths in this table;
move legacy files into that layout before submitting selected protections.

Inspection checks file presence, declared device compatibility, and declared
Python runtime dependencies without importing model frameworks. It does
not verify checksums, load weights, run inference, or download files. The current
enabled catalog entries declare CPU and GPU compatibility; that declaration is
not a measured performance guarantee. The strict named task loaders use local
artifacts, construct backbones with `weights=None`, and require a complete state
dictionary. Missing, unreadable, or incomplete weights fail closed with
`ModelCapabilityUnavailable`; a randomly initialized task model is never cached
as a usable substitute.

## States and diagnostics

| State | Meaning |
| --- | --- |
| `ready` | Every declared file exists and the device is declared compatible; still subject to integrity and actual loading checks. |
| `missing` | A declared artifact is absent/not a regular file (`artifact_missing`), inaccessible (`artifact_unreadable`), a runtime package is absent (`runtime_dependency_missing`), not verified against the active manifest (`release_unverified`/`artifact_unverified`), or distributed mode has no eligible ready worker (`no_ready_worker`). |
| `incompatible` | The device class is unsupported (`device_unsupported`). |
| `disabled` | Backend runtime is not integrated (`runtime_not_integrated`) or the catalog entry is otherwise disabled, regardless of files present. |
| `optional` | Supported status for a non-required capability; the current file inspector does not emit it. Optional candidates normally appear as `missing` until their files are provisioned. |

Worker inventory also retains preparation lifecycle states: `starting`, `syncing`,
`verifying`, `warming`, `degraded`, and `blocked`. They do not satisfy a ready gate.
Only `ready` satisfies a required capability; unknown capability IDs fail closed.

`GET /api/admin/models` and the “Modelos e workers” admin table expose bounded
capability fields: `id`, `role`, `provider`, `model_id`, `state`, and `reason`.
Capability reasons are stable status tokens. Private paths, checksums, storage
keys, and environment data are excluded from diagnostics. Worker summaries
retain identity, model/version, state, and timestamps; their free-form `message`
field is omitted from the API because preparation errors can contain private
details. Use operator logs for deeper debugging. Common users cannot access this
endpoint or the infrastructure table.

## Local and distributed preflight

The required processor set comes from `ocr_attack`, `face_attack`, and
`face_ensemble`, plus backend-recorded `_required_model_capabilities`. The
`content_classifier_processor` catalog entry is not selected by this mapper.
Optional validators and auditors are not required by default, so their absence
does not block base HV2/HV7 processing. Administrators may request independent
face validation without selecting Anti-Face. It runs after protection, edits and
HV7 audio packaging. Its result is always recorded as `completed`, `skipped`, or
`failed` with a bounded reason; the generated video remains deliverable.

With `HIDEVIDEO_DISTRIBUTED_WORKERS=0`, request preflight inspects the local root.
Every required capability must be ready in that one root. Selected missing
protections receive HTTP 409 before a job is created, with the selected capability
IDs and a user-facing availability message, rather than filesystem diagnostics.

With `HIDEVIDEO_DISTRIBUTED_WORKERS=1`, preflight queries inventory from the active
release. One worker must contain the complete required set of ready capabilities.
It cannot combine partial sets across workers. The inventory query accepts
`cpu-video` and `gpu-video` rows; every accepted row must have a heartbeat newer
than 300 seconds.
Rows for retired releases, `cpu-audio`, `model-lab`, legacy NULL worker classes,
and stale/non-ready rows do not satisfy the gate. Individual ready rows in the
admin capability table do not prove that a combined selection exists on one
worker.

Persistent video workers publish capability results at startup when an active release exists
and refresh them every 60 seconds, including during long jobs. To publish `ready`,
the local `MODEL_MANIFEST_PATH` (default `packaging/model_manifest.json`) must match
the active release name and stored manifest SHA256; every capability file must
be listed in that manifest and match its declared size and SHA256 inside the
model root. Unchanged A files are not automatically reassigned to a promoted B
release. Provision the reviewed B manifest and matching artifacts first. This
verification does not download, warm, or install models, and it is separate from
the local inspector's presence-only status.

Claims require the claiming `cpu-video` worker's own complete, fresh active-release
inventory, not another worker's readiness. An incompatible worker leaves a
model-backed job pending and may claim an eligible base job behind it. Empty/base
jobs retain the existing module/class routing. The worker still checks its local
root before staging media and reverifies the active manifest/artifacts immediately
before pipeline execution to close claim/promotion races. Missing required
capabilities fail safely with `model_capability_unavailable`. Loaded model caches
are invalidated at serial HV2/HV7 job boundaries when verified release identity
changes; busy heartbeats do not disrupt an in-flight job. Stable verified releases
reuse their caches. Jobs with no required capabilities are not blocked by missing
optional artifacts.

The RunPod serverless bridge is a distinct executor, not that persistent runner.
Cloud HV2/HV7 is dispatched as `gpu-video`, using metadata/media/result transfers
through Contabo and a per-job HMAC credential. Configure `RUNPOD_BRIDGE_URL` and
`RUNPOD_BRIDGE_SIGNING_SECRET` only on Contabo. The serverless worker receives
the bridge URL and scoped credential in the job input; do not give it PostgreSQL,
R2, provider API keys or the global signing secret.

Advanced OCR/face/face-ensemble processors remain fail-closed on serverless until
a licensed, verified release is published on that executor and its release-bound
verification/readiness is confirmed. The existing persistent-worker inventory
gate does not prove that a particular serverless instance has that release.
Likewise, local presence-only preflight is not manifest/hash verification. Do not
enable these options merely because another `cpu-video`/`gpu-video` worker is
ready. Base cloud HV2/HV7 remains model-free; absent optional validators do not
block it. `Dockerfile.runpod` installs the two exact AntelopeV2 ONNX files under
`/opt/hidevideo-bundled-models` (outside mountable `/data`) from the official
archive during image construction and verifies the archive and
files by SHA-256 and size. InsightFace runs those local files through ONNX
Runtime and does not download models during a job. See the
[RunPod bridge rollout](../deployment/RUNPOD_SERVERLESS.md).

Selected OCR and face protections run before LSB in classic streaming HV7 and in
variation reprotection; robust signatures remain last. Execution reports record
the frame operations actually called. Requested face/vision ensemble capability
errors propagate through consuming attacks rather than silently dropping a model
or returning a zero gradient. Other intentional non-capability error fallbacks
are unchanged. Inspection filesystem errors are isolated per capability, so an
inaccessible optional validator cannot hide a ready, unrelated OCR processor.

The HV2/HV7 capability preflight, inspection, and named task loaders never
download models during a request. The complete HV2/HV7 pipeline also enforces a
context-local artifact-only scope, including classification, composed attacks,
and variation finalization/reprotection. Legacy YOLO and CLIP loaders and the
YOLO/CLIP/torchvision ensemble loaders obey that scope. Missing local artifacts
raise bounded `ModelCapabilityUnavailable` errors before a download-capable
constructor is called. Cached models remain reusable; the scope is reset on
return or exception and does not affect concurrent unrelated processing.

Legacy classification/ensemble artifacts have these additional expectations:

| Loader | Local artifact |
| --- | --- |
| YOLO | `yolo/<configured-weight>.pt` or the basename under the configured root; without an explicit root, the existing working-directory filename is also accepted. |
| CLIP | `clip/<model-name-with-slashes-replaced-by-hyphens>.pt` or its basename under the root; without an explicit root, the existing `~/.cache/clip` cache is accepted. Default: `clip/ViT-B-32.pt`; ensemble RN50: `clip/RN50.pt`. |
| Torchvision ensemble | `torch/hub/checkpoints/<filename-from-selected-weight-enum-URL>` under an explicit root, or the existing Torch cache without one. Construction uses `weights=None`, followed by strict loading of the local state dictionary. |

These legacy loader error IDs (`yolo_classifier`, `clip_classifier`, and
`vision_ensemble_processor`) are job-time availability errors, not additional
catalog entries. A capability preflight result alone does not verify their
presence. In particular, classic HV2 with selected OCR/face still performs legacy
YOLO/CLIP classification, and robust composed attacks can require ensemble files.
Provision those files before using those paths. Plain base processing retains
its existing model-free streaming behavior.

Model release synchronization belongs to the explicit operator/preparation
workflow. Other modules retain their existing loader behavior; configure
`MODEL_OFFLINE_REQUIRED=1` for the managed offline runtime.

## Deployment and artifact preparation

1. Deploy matching web and worker code. Before new workers write inventory, apply
   `alembic upgrade head` using the configured migration database connection.
   Migration `0012` (after `0011`) adds `worker_class` and expands the inventory
   state constraint for `missing`, `incompatible`, `disabled`, and `optional`.
2. Provision authorized, verified artifacts into each relevant worker root. The
   shipped `packaging/model_manifest.json` includes the exact AntelopeV2 detector
   and recognizer in this release. For local installation, run
   `python scripts/install_insightface_models.py`; its default destination is
   the same `~/.cache/hidevideo` root used by the local validator. The installer
   rejects any archive or extracted file that differs from the reviewed size/SHA-256.
3. For an already trusted local cache, use
   `python -m scripts.seed_local_models --source /path/to/verified-cache --destination .local-data/model_weights`.
   This copies and verifies required artifacts declared in the chosen manifest;
   it does not fetch optional catalog candidates.
4. For managed private releases, use
   `python -m scripts.publish_model_release --manifest packaging/model_manifest.json --dry-run`
   to verify local sources first. The existing publish/seed/promote workflow
   controls release activation. `python -m scripts.verify_model_release --manifest packaging/model_manifest.json`
   explicitly downloads that private release into a temporary cache and checks
   its artifacts. These commands require the appropriate operator environment.
5. Restart all workers after upgrading code or replacing task weights. Old
   inventory rows have no eligible worker class, and loaded task models are
   singletons that retain weights until unloaded or restarted. Start CPU video
   workers with `python -m backend.workers.cli --worker-id cpu-video-1 --worker-class cpu-video`.
   Persistent video workers require an active release plus its hash-matching local manifest
   and listed, verified capability artifacts for distributed readiness. A catalog
   entry or presence-only local readiness is not sufficient. Confirm fresh complete
   readiness on one worker before testing selected protections. Workers reverify
   after promotion; a worker with only the prior release remains ineligible.
   For RunPod, use `Dockerfile.runpod` and the per-job bridge deployment contract;
   do not copy this persistent runner's database/R2 secrets into the endpoint.
6. Verify real-media HV2 and HV7 acceptance before promotion. HV7 applies HV2
   protection, edits and reprotects visual variations, then applies Hide Audio
   AAC 5.1 with MP3 content in LFE to the base and each successful variation.
   Its owned completed MP3 upload and closed gain-mode contract still apply.

`alembic heads` should report `0012 (head)` for this version. This checks the
repository migration graph; it does not prove a deployed database is migrated.
On downgrade, migration `0012` maps the new non-ready states to `blocked` before
restoring the old constraint and removes `worker_class`. Coordinate database
downgrade with worker code rollback.

## Staged validation rollout and licensing

| Capability | Candidate | First role | Default state |
|---|---|---|---|
| Vision semantics | SigLIP 2 B/16 384 | Validator | Disabled/not integrated |
| OCR | PP-OCRv5 | Validator | Disabled/not integrated |
| Face | InsightFace AntelopeV2 | Independent validator | Integrated; optional and admin-controlled |
| Speech | Whisper large-v3-turbo | Validator | Disabled/not integrated |
| Audio semantics | LAION-CLAP | Validator | Disabled/not integrated |
| Temporal video | V-JEPA 2 | Cloud validator | Disabled |
| Multimodal | Qwen2.5-Omni-7B | Cloud auditor | Disabled |

Except for the integrated face row, these remain rollout candidates rather than
installed runtime components. The operator is responsible for preserving the
authorization record for AntelopeV2 and for reviewing code, weights, and
distribution terms before enabling any other candidate.

File readiness alone is not evidence of successful inference. The face validator
therefore reports a distinct load/inference failure after readiness, and its
container installer verifies exact hashes before the image is created. The
release manifest covers persistent/offline distribution; the RunPod job-time
check verifies presence and dependencies but does not rehash the baked files.
Neither local validation nor model selection guarantees
an external platform's moderation, recognition, indexing, or publication outcome.
