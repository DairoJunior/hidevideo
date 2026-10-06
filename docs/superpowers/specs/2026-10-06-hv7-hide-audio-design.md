# HV7 Hide Audio Design

**Date:** 2026-10-06

**Status:** Draft consolidated from the approved conversation; awaiting written
review before implementation planning

## Objective

Replace the current audio-laboratory behavior of Hide Video 7 with a video
workflow named **Hide Audio**. A user uploads one or more videos, supplies one
MP3 overlay, chooses the HV7 module, and can use the same visual protection and
editing options exposed by HV2. Each delivered video contains an AAC 5.1 audio
track whose front channels preserve the source soundtrack and whose LFE channel
contains the uploaded MP3.

The output view is intentionally compact. HV7 does not show model comparisons,
technical evidence cards, or original-versus-processed panels to ordinary
users. It shows a short animated success state and prominent orange download
actions.

## Product Truth and Copy

An LFE channel is not guaranteed to be inaudible on a phone. Depending on the
decoder, device, player, and publishing platform, it may be discarded,
attenuated, or included in a stereo/mono downmix. The interface may explain
that Hide Audio adds a separate low-frequency layer, but it must not promise
that the layer is invisible, inaudible, or accepted by an external platform.

The upload confirmation may use the requested message:

> Entregue uma camada suave aos robôs e deixe a oferta agressiva para o lead.

It must be followed by a neutral status identifying the selected MP3 and the
fact that the Hide Audio layer is active.

## User Flow

### Step 1: Video upload

The existing primary upload accepts up to ten videos. Every selected video is
an independent job and receives the same Hide Audio MP3 and the same selected
HV2 configuration.

### Step 2: Module selection

Selecting `hide_video_7` reveals the HV7-specific steps. Existing module
permission checks remain authoritative.

### Step 3: Hide Audio

The current HV7 profile, intensity, metadata, and A/B controls are removed from
the ordinary workflow. In their place, the panel contains:

- an MP3-only drop zone and file picker;
- upload progress using the existing resumable-upload transport;
- a loaded-state card with the original filename, an active indicator, and a
  remove/replace action;
- the compact route illustration `Mídia original → Proteção visual → Áudio
  5.1`;
- an administrator-only gain selector with `Original (0 dB)` and `Atenuado
  (-18 dB)`.

An ordinary user never receives the original-gain choice and the server forces
`attenuated`, even if a client manually submits `original`.

The MP3 upload must complete before processing can start. Removing or replacing
the MP3 clears the prior upload identifier from the draft.

### Step 4: HV2 protection and editing

HV7 reuses the HV2 controls instead of maintaining a copied list. The step is
visually divided into:

1. **Proteção visual** — HV2 protection mode and supported robustness controls.
2. **Edições e variações** — no variations, manual variations, or one to five
   automatic variations, including Static Cover and Entry Blur in the same
   catalog as all other edits.

The UI must use a shared renderer/state contract so future changes to the HV2
controls can be adopted by HV7 deliberately without copy-pasted markup or
divergent validation.

### Remaining steps

Existing complements, review, estimated time, and process actions follow the
HV2 interaction pattern. The review must name the selected MP3, gain mode, HV2
protection mode, edit mode, and requested variation count without exposing
internal seeds or storage paths.

## Request Contract

The public `hide_video_7` request accepts the shared HV2 fields needed by the
selected protection and editing configuration plus these HV7 fields:

- `hv7_audio_upload_id`: required UUID/string identifier for an available MP3
  upload owned by the requesting user;
- `hv7_lfe_gain_mode`: `original` or `attenuated`;
- `hv2_variation_mode`: `none`, `manual`, or `automatic`;
- `hv2_variation_template_ids`: one to five unique catalog identifiers for
  manual mode;
- `hv2_variation_count`: one to five for automatic mode.

The server applies the same closed validation used by HV2. It rejects unknown
fields, missing audio, non-audio secondary uploads, non-MP3 secondary uploads,
unavailable uploads, cross-owner identifiers, duplicate templates, and counts
outside one through five. It ignores no invalid gain escalation: non-admin
requests are normalized to `attenuated` before persistence.

Internal paths and object keys are never accepted from the client. Workers add
an internal, workspace-bounded path only after downloading the owned secondary
asset.

## Job and Asset Model

The primary `video_id` remains the job's source upload. The secondary MP3 ID is
persisted in the validated job configuration. Job creation validates both
records and publishes both to shared object storage when distributed execution
is enabled.

The worker runner downloads the primary video to its current input location
and, for HV7 only, downloads the secondary audio to a fixed filename inside the
job workspace. It injects that path into the in-memory job configuration under
a private key. The persisted public configuration never contains a filesystem
path.

Cleanup must retain the MP3 while any pending or processing HV7 job references
it. A user may explicitly remove an unused MP3; referenced secondary assets
return a conflict just as a referenced primary upload does. Expiration cleanup
may delete the secondary upload only when no active job references it.

## Processing Order

Each source video runs these phases:

1. Validate primary and secondary ownership, media facts, permission, HV2
   settings, and HV7 gain policy.
2. Run the selected HV2 protection on the base video.
3. Produce the selected visual variations from the protected base.
4. Reapply the selected HV2 protection to every visual variation, matching the
   existing HV2 variation contract.
5. Apply Hide Audio to the protected base and every successfully completed
   variation.
6. Validate each final MP4 for decodability, duration, video presence, one AAC
   audio stream, a six-channel `5.1` layout, and the expected artifact name.
7. Complete the job only after the base output has passed validation. A
   variation failure follows the existing HV2 partial-failure semantics.

This order ensures editing cannot discard the final audio layout and the Hide
Audio mux does not decode or modify protected video frames.

## 5.1 Audio Construction

The first source audio stream is normalized to stereo PCM at 48 kHz. If the
video has no audio, stereo silence of the video's duration is generated. The
MP3 is decoded to mono at 48 kHz, low-pass filtered at 120 Hz, looped when
shorter than the video, and trimmed when longer.

The output channel layout is a single AAC 5.1 stream:

- `FL`: source left;
- `FR`: source right;
- `FC`: silence;
- `LFE`: processed MP3;
- `SL`: silence;
- `SR`: silence.

`original` applies 0 dB gain before the low-pass filter. `attenuated` applies
-18 dB. Both modes use a limiter to prevent clipping. The video stream is
copied whenever the container permits, so this phase does not re-encode video.
The output duration follows the video exactly rather than the shorter input.

The result metadata records the selected gain mode, gain in dB, sample rate,
codec, channel count, channel layout, and a warning that playback/downmix is
device-dependent. It never includes the secondary upload's object key or local
path.

## Variations and Batch Behavior

One MP3 selection applies to all uploaded videos in the active batch. For each
video, Hide Audio applies to the protected base and every completed variation.
The automatic limit remains five variations per video. Ten videos with five
variations therefore create ten independent jobs and at most sixty final MP4
artifacts, without combining all source videos into one oversized job.

Output names follow the existing convention:

- `approved_<original-stem>-hv7.mp4`;
- `approved_<original-stem>-hv7-var01.mp4` through `-var05.mp4`.

Filename sanitization and optional export-resolution suffixes continue through
the existing export boundary.

## Result Experience

For a completed HV7 job, the generic result comparison is replaced by an
HV7-only success view:

- an accessible, short pulsing confirmation: `Vídeo processado com sucesso`;
- a large orange button for the protected base download;
- one compact orange action for each completed variation;
- a `Baixar todos` action for multi-file output;
- a concise failure row for a variation that did not complete.

The pulse must stop under `prefers-reduced-motion`. Technical evidence,
classification comparisons, full processing details, JSON export, and
original/processed video panels stay hidden for HV7 ordinary-user results.
Administrator diagnostics may remain available behind the existing
administrator-only boundary, but must not displace the primary download
actions.

## Errors and Recovery

The UI prevents submission while the MP3 is uploading, missing, rejected, or
removed. User-facing errors distinguish invalid format, upload interruption,
missing audio ownership, FFmpeg processing failure, and output validation
failure without exposing commands, paths, or storage credentials.

A failed base protection or Hide Audio phase fails the job and publishes no
incomplete base. Variation failures remain isolated and are represented in the
artifact summary. Worker retries are idempotent: workspace files are recreated
and remote artifacts are published only after validation.

## Security and Authorization

- Only `.mp3` content with a valid media signature and decodable audio stream
  is accepted by the Hide Audio picker.
- Size and duration limits reuse bounded upload/media validation and receive
  dedicated values if current audio limits are broader than necessary.
- Both upload IDs are resolved by owner on every process request.
- Ordinary users cannot enable 0 dB by modifying the request payload.
- Worker paths are fixed inside the bounded job workspace.
- FFmpeg receives argument arrays, never shell-interpolated filenames.
- Result payloads omit secrets, local paths, and object-store keys.

## Testing and Verification

Backend contract tests cover required secondary audio, ownership, MP3-only
validation, administrator gain selection, ordinary-user attenuation,
variations, and rejection of unknown fields.

Worker tests prove both objects are downloaded into the bounded workspace and
that missing shared secondary media fails before the pipeline runs.

FFmpeg unit tests assert explicit argument arrays, 0 dB/-18 dB selection,
loop/trim behavior, source-audio and silent-source mappings, and a six-channel
output. Real-media integration tests generate short fixtures, run both gain
modes, inspect the output with FFprobe/FFmpeg, and verify duration, video
decodability, AAC codec, `5.1` layout, and measurable LFE energy.

Pipeline tests prove the ordering HV2 protection → edits → HV2 reapplication →
Hide Audio and prove the MP3 reaches the base and every completed variation.

Frontend tests cover role visibility, MP3 upload state, replacement/removal,
batch reuse, validation, shared HV2 controls, request construction, compact HV7
results, multiple downloads, and reduced-motion behavior.

The complete Python and JavaScript suites, frontend-release contract check,
container build, and a manual browser smoke test are required before release.

## Rollout

The change keeps the module ID `hide_video_7` and replaces its prior audio-only
laboratory contract. Existing unfinished HV7 drafts are reset client-side when
the release version changes. Already completed jobs remain downloadable using
their stored results. No compatibility adapter silently maps old A/B fields to
the new workflow; stale old requests fail closed.

Production rollout requires the web image and CPU video worker image to run the
same commit. HV7 moves to the CPU-video capability because it now composes the
HV2 video pipeline; a separate CPU-audio worker must not claim new HV7 jobs.
