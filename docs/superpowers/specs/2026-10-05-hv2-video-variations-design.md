# HV2 Video Variations Design

**Date:** 2026-10-05

## Purpose

Add optional video variations directly to the existing Hide Video 2 (HV2)
workflow. A person configures protection and variations together before
starting processing. Internally, HV2 creates one protected base, derives up to
five visual edits from it, and reapplies the selected HV2 protection layer to
each edited artifact before delivery.

This is an HV2 pilot, not a separate product module. The interface must keep
the current HideVideo visual language and must not use the name or visual
design from the supplied “VideoForge” document. The editing engine should be
isolated enough to be called by other HV pipelines in later work, but this
delivery connects it only to HV2.

## User Experience

The existing HV2 configuration panel gains a section titled **Variações do
vídeo**. It uses the same cards, dropdowns, checkboxes, spacing, colors, and
responsive behavior already present in HideVideo.

The section offers three mutually exclusive choices:

1. **Sem variações** preserves the current HV2 behavior.
2. **Escolher edições** lets the person select between one and five distinct
   editing profiles from the complete 17-profile catalog.
3. **Variações automáticas** provides a dropdown from one to five variations
   per uploaded video.

The person configures these choices before using the existing **Processar com
Hide Video 2** button. There is no additional primary action, top-level mode
card, or separately presented “edit the result” step. The user-visible flow is
one continuous HV2 operation.

When multiple videos are uploaded, the same variation configuration applies
to every compatible video in the batch. For example, ten uploads with five
automatic variations create ten protected base videos and up to fifty edited
variations. Each upload remains one independently tracked HV2 job, matching
the current batch-processing model.

## Processing Flow

For every uploaded video, one HV2 job performs these phases in order:

1. Validate ownership, HV2 permission, media type, and variation settings.
2. Run the selected HV2 protection profile once and preserve its normal
   `output.mp4` as the base artifact.
3. Resolve a deterministic variation manifest for that video.
4. Process the manifest sequentially from the protected base artifact, writing
   each visual edit to a temporary intermediate.
5. Reapply the selected Cloak, Embed, or robust-signature HV2 layer to each
   intermediate, writing that protection last into the delivered variation.
6. Validate every completed MP4 and measure the HV2 protection in the final
   delivered artifact.
7. Persist the base result, per-variation result states, and download metadata.

Variation work is sequential inside a job to bound CPU, memory, and FFmpeg
contention. Existing batch scheduling may continue moving distinct upload
jobs through the current queue, but no single job fans its variations out into
parallel FFmpeg processes.

The protected base is never replaced by a variation. A variation is considered
complete only after visual editing, HV2 reapplication, media validation, and
signal measurement have finished. Failure of one variation does not remove the
base or successful sibling variations. The overall job is completed with a
partial-success result when at least the base artifact is valid. A failed
variation has a stable error code and a user-safe message; technical stderr
remains admin-only.

## Variation Modes and Determinism

The public HV2 request contract gains these fields:

- `hv2_variation_mode`: `none`, `manual`, or `automatic`; default `none`.
- `hv2_variation_template_ids`: a list of one to five distinct catalog IDs,
  accepted only for `manual` mode.
- `hv2_variation_count`: an integer from one to five, accepted only for
  `automatic` mode.

The server generates and persists a root seed for each source video. The
automatic resolver samples without replacement from all 17 profiles, so an
individual video never receives the same editing profile twice. Separate
videos use separate seeds and may therefore receive different selections.
Each manifest entry derives its own seed from the root seed and its one-based
variation index.

Manual selections retain the order chosen in the interface and map to
`var01` through `var05` in that order. Automatic selections persist their
resolved order before FFmpeg starts, so retries and result rendering do not
silently rename or reshuffle artifacts.

## Editing Catalog

All 17 supplied profiles are first-class choices in manual and automatic
modes. None is presented as an add-on or special secondary operation.

1. **Sutil Clean:** horizontal flip, thin black border, modest brightness and
   sharpness, light blur, slight desaturation, and 1.1x video/audio speed.
2. **Warm Crop:** three-percent crop and restore, warm color balance, added
   contrast and saturation, light vignette, and 0.9x video timing.
3. **Cool Cinematic:** two-percent zoom, cool tone, light grain, contrast,
   letterbox, and 1.1x video/audio speed.
4. **Vibrant Boost:** saturation, sharpness, brightness, lifted shadows,
   0.5-degree rotation, and 0.9x video timing.
5. **Muted Fade:** desaturation, half-second fade in/out, three-percent inset
   with black padding, softened edges, and 1.1x video/audio speed.
6. **Zoom Quente:** three-percent zoom, amber balance, lifted shadows,
   sharpening, and 1.1x video/audio speed.
7. **Cinza Suave:** strong desaturation, contrast, vignette, medium grain,
   white border, and 0.9x video timing.
8. **Reframe Lateral:** four-percent lateral crop with opposite padding,
   softened padding, saturation, brightness, and 1.1x video/audio speed.
9. **Sépia Leve:** sepia hue, slight desaturation, brightness, thin gold
   border, short fade-in, and 0.9x video timing.
10. **Neon Pop:** strong saturation, sharpness, contrast, darker base,
    brighter highlights, and 1.1x video/audio speed.
11. **Foco Central:** two-percent zoom, softened edges, brightness, slight
    desaturation, darker shadows, and 0.9x video timing.
12. **Gelo:** cool hue, desaturation, brightness, softer contrast, fine grain,
    blue-toned vignette, and 1.1x video/audio speed.
13. **Dark Moody:** reduced brightness and shadows, higher contrast, modest
    saturation, dark vignette, and 0.9x video timing.
14. **Retrô VHS:** saturation, small hue shift, strong grain, thick black
    border, and 1.1x video/audio speed.
15. **Limpo Pro:** 1.5-percent crop and restore, strong sharpening, light
    denoise, brightness, contrast, and 1.1x video/audio speed.
16. **Capa Estática:** extract a seeded frame between 10% and 90% of the
    protected video's duration, apply a seeded 40-percent region zoom, create
    a silent static segment, and place that segment before and after the
    edited video. Its duration is selected automatically from 10, 15, or 25
    minutes in both manual and automatic modes; the UI exposes no unique
    duration control.
17. **Blur de Entrada:** create a heavily blurred background/lateral treatment
    for the first five seconds and then transition to the normal background
    treatment. Orientation is detected from probed dimensions.

The engine probes the protected base before building a filter graph. The visual
stage writes a temporary intermediate with the selected spatial, color, timing,
and audio changes. The HV2 reapplication stage decodes that intermediate,
applies the same user-selected LSB mode and intensity (and the selected robust
signature, when enabled), and produces the final delivery MP4. The existing HV2
ordering is preserved for the reapplied protection: Cloak or Embed runs first
and a robust signature is written last. Expensive or cumulative optional
modules already present in the protected base—OCR, face, audio perturbation,
visual noise, and classification—are not run a second time. The selected
metadata policy is finalized after encoding without another pixel re-encode.

Final variations use H.264 video, AAC audio when audio is present, `yuv420p`,
and fast-start metadata. Inputs without audio must remain valid; filters that
change audio operate only when an audio stream is present. Output dimensions
must be even and valid for H.264. Temporary intermediates are removed after the
final artifact is validated or the variation fails.

The engine records the effective profile ID, seed, probed input properties,
and sanitized execution diagnostics. Raw command details and FFmpeg errors
are available only in the admin presentation.

## HV2 Signal Validation

Most catalog profiles re-encode or transform pixels and can weaken or destroy
classic LSB data. For that reason, merely editing the protected base is not a
complete variation: the selected HV2 layer must be reapplied after the visual
edit. The system still must not claim that final protection survived delivery
without measuring it.

After HV2 is reapplied to each variation, the existing HV2 delivery verifier is
run against that final file. Robust profiles additionally evaluate their
signature against frames sampled from the final variation. Each manifest entry
records a bounded status:

- `verified`: the expected signal passed the applicable check;
- `degraded`: a signal was detected but did not meet the full threshold;
- `not_detected`: the check did not recover the expected signal;
- `not_available`: the selected HV2 profile has no applicable verifier;
- `failed`: media validation or verification could not run.

Regular users receive a plain-language status with no signature parameters.
Administrators may receive the existing technical evidence values. A weak or
missing signal after explicit reapplication does not delete an otherwise
playable variation; it is reported accurately and never mislabeled as verified.

## Artifacts and Naming

The base artifact keeps the current canonical export naming rule:

`approved_<original-stem>-hv2.mp4`

Variation names extend that exact canonical base immediately before the file
extension:

- `approved_<original-stem>-hv2-var01.mp4`
- `approved_<original-stem>-hv2-var02.mp4`
- through `approved_<original-stem>-hv2-var05.mp4`

The original stem is passed through the same canonical
`build_export_filename` boundary used by current HV2 downloads. The variation
number represents manifest order, not a catalog ID. When a resolution is
requested for an individual variation, the existing resolution suffix follows
the variation suffix, for example
`approved_<original-stem>-hv2-var01-720x1280.mp4`.

Each job directory stores variations under a dedicated variations directory
and may cache one ZIP containing only the completed artifacts for that source
video. ZIP entries use the same canonical filenames shown in the interface.
The existing `/api/export/{job_id}` route continues to download the base.
Authenticated variation and ZIP routes enforce the same completed-job,
ownership, and administrator rules as the base export.

Downloading one artifact must not clean up the job while sibling artifacts
remain available. Retention cleanup removes the base, variations, ZIP cache,
and upload together according to the existing job-retention policy.

## Results and Progress

The existing progress surface remains one continuous operation. Messages use
plain phases such as protection, preparing variations, variation N of M, and
finalizing. Regular-user progress does not expose FFmpeg filters, signature
parameters, filesystem paths, or raw exceptions.

The result payload adds a variation manifest containing:

- one-based index;
- catalog ID and role-appropriate label;
- state (`pending`, `processing`, `completed`, or `failed`);
- canonical download filename when completed;
- protected-signal validation status;
- stable user-safe error code when failed.

The admin result representation may additionally include the seed, effective
filter summary, probe facts, validation measurements, and sanitized command
diagnostics.

For a single upload, results show the protected base followed by variation
cards and actions for individual downloads and the per-video ZIP. In batch
mode, each existing batch item retains its own progress/result boundary and
exposes the same base, variation, and ZIP actions after completion. The UI
must remain usable when ten videos each produce five variations.

## Authorization and Visibility

This feature inherits HV2 authorization. It does not add a module ID or a new
administrator permission. A regular user who can use HV2 can use its variation
controls; a user without HV2 access receives neither the HV2 card nor its
controls and cannot submit the request successfully.

Backend validation is authoritative. It rejects unknown catalog IDs,
duplicates in manual mode, more than five selections, counts outside one to
five, fields inconsistent with the selected mode, non-video uploads, foreign
uploads, and requests from users without HV2 permission.

The current server-side admin/user HTML filtering remains in force. User copy
describes visual outcomes. Technical profile details, seeds, commands, and
signal diagnostics are marked and filtered as administrator content.

## Failure Handling

- HV2 base failure fails the job and creates no variations.
- A probe or manifest failure before any variation starts preserves a valid
  base and completes with a user-safe partial-result explanation.
- A single visual-edit, HV2-reapplication, FFmpeg, timeout, disk, or validation
  failure marks only that manifest entry failed and processing continues with
  the next entry when the environment remains healthy.
- Process shutdown follows existing interruption behavior; persisted manifest
  order ensures a later recovery path can identify completed artifacts without
  renumbering them.
- Insufficient disk capacity is detected before variation processing using a
  conservative estimate; the base is preserved and variation work does not
  start when the estimate fails.
- ZIP creation includes only completed files and fails independently from the
  media artifacts.

## Testing Strategy

Backend unit tests cover request validation, manual ordering, the five-item
limit, automatic sampling without replacement, deterministic manifests,
per-video seed separation, catalog definitions, output naming, even output
dimensions, no-audio inputs, and FFmpeg command construction.

Pipeline tests prove that the base HV2 pipeline runs once, every variation reads
the protected base, every completed variation reapplies the selected HV2 mode
after editing, work is sequential, partial failures do not discard siblings,
and final HV2 validation is represented accurately.
Export tests cover base compatibility, individual variation ownership, ZIP
contents, filename headers, missing/failed indices, and retention behavior.

Frontend tests cover the three choices, manual selection limit, automatic
count options one through five, request serialization, reuse of one setting
across batch items, role-filtered copy, progress rendering, result cards,
partial failures, downloads, and responsive layout. Existing HV2, upload,
authorization, export, worker, and frontend release suites must remain green.

## Scope Boundaries

This delivery integrates variations only with HV2. It does not connect the
engine to HV1 or HV3–HV7, introduce a separate editing module, redesign the
HideVideo interface, add a second primary process button, expose special UI
for Capa Estática or Blur de Entrada, or report an LSB signal without measuring
the final delivery. Integration with additional HV pipelines is future work
using the reusable editing boundary established here.
