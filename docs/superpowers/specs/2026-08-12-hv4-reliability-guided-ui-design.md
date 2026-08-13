# HV4 Reliability, Resource Safety, and Guided UI Design

## Objective

Stabilize Hide Video 4 and the shared video workflow before reorganizing the interface into the approved A1 guided flow. The delivered application must process single videos and batches of up to ten without loading complete video files into memory, serialize expensive jobs, expose clear progress and failures, preserve current capabilities, and retain a recoverable copy of the pre-redesign interface.

## Scope

This work covers:

- HV4 audio extraction, Whisper loading, windowed attack, verification, audio/video muxing, visual-noise integration, errors, and cleanup;
- single and batch upload for up to ten files, including partial failures and retry behavior;
- the backend processing queue and the frontend batch runner;
- CPU, MPS, GPU, RAM, temporary-disk, and model-cache safeguards;
- native FFmpeg compression and file replacement;
- the approved A1 guided interface using the existing modern dark visual language;
- automated and local end-to-end verification;
- final commit and push to `https://github.com/DairoJunior/hidevideo.git` after review.

This work does not add remote processing, cloud storage, multiple concurrent heavy pipelines, or guarantees about third-party moderation platforms.

## Recovery Baseline

Before implementation, the complete working-tree state is preserved in the local Git stash named `backup antes do fluxo guiado A1`. The stash is retained after reapplying the files and is not dropped during development. It provides a direct recovery point for the interface and all pre-audit changes.

The generated visual-companion files under `.superpowers/` are design artifacts, not product source, and must not be included in the production commit.

## Reliability Audit and Corrections

### HV4

HV4 remains an audio-targeting experiment with an optional visual-noise pass. Its processing contract is:

1. Validate target text, model, language, epsilon, steps, source file, and audio stream before starting expensive work.
2. Extract mono 16 kHz PCM to a temporary on-disk file with FFmpeg.
3. Load one supported local Whisper model through a bounded cache rather than loading a new copy for every item in a batch.
4. Attack the audio in bounded windows and release tensors between windows.
5. Verify results without retaining duplicate full-length waveforms or model graphs.
6. Mux the processed audio with the source video using FFmpeg.
7. If visual noise is enabled, stream frames from the HV4 output to a temporary output and atomically replace the result.
8. Clean temporary files and accelerator caches on success, failure, or cancellation.

HV4 failures must be explicit: missing audio, missing model resources, FFmpeg failure, unsupported MPS operation, memory pressure, invalid output, and verification failure are distinct user-facing states. A target miss completes as an experiment result; an invalid or unplayable output fails the job.

### Upload and Batch Behavior

The batch limit stays at ten. Browser uploads remain sequential by default to control disk and network pressure. The backend reads each `UploadFile` in bounded chunks and writes directly to a uniquely allocated path. It validates extension, leading signature bytes, byte limit, quota, and decoded video metadata without constructing a complete in-memory byte string.

Each batch item owns its upload id, metadata, state, error, optional compression result, job id, and final result. One failed upload or job does not discard successful siblings. Retrying acts only on failed items.

### Queue

Expensive processing remains serialized through a single backend worker. Jobs enter as `pending`, change to `processing` only when the worker starts them, and end as `completed` or `failed`. The frontend also submits one batch item at a time so its display matches backend execution rather than flooding the executor with pending work.

Queue verification covers ordering, state transitions, exception isolation, progress fallback when WebSocket delivery fails, server shutdown, and stale-job cleanup. Polling must have a terminal timeout and surface repeated connection failures instead of polling forever.

### CPU, GPU, and Memory Safety

The application selects MPS only for paths proven compatible and falls back to CPU for Whisper gradient/STFT work. It never runs two model-heavy pipelines concurrently. Batch size and frame resolution remain bounded, and streaming paths are preferred whenever a transformation does not need all frames simultaneously.

Safeguards include:

- configurable PyTorch CPU thread limits;
- bounded inference and attack batches;
- Full HD long-side downscaling before frame accumulation;
- streaming reconstruction for UAP, HV4 visual noise, and other frame-independent passes;
- model reuse with explicit release after failures or configurable idle periods;
- `torch.no_grad()` or inference mode outside gradient attack sections;
- deletion of tensors, arrays, and temporary files at stage boundaries;
- accelerator cache cleanup after each heavy job;
- input duration, file size, storage quota, and subprocess timeout enforcement;
- actionable out-of-memory reporting instead of silent server death where the runtime permits interception.

The standard HV1/HV2/HV3 paths that fundamentally require frame collections will be audited for incremental processing opportunities. Any conversion to streaming must preserve attack semantics and verification behavior; otherwise the design keeps bounded collections with resolution and duration caps.

### Compression

Compression remains a native FFmpeg subprocess operating only on disk paths. It does not read the source or result into Python memory. The endpoint:

- validates ownership and source existence;
- writes to a unique temporary MP4;
- uses explicit video/audio codecs and bounded FFmpeg threads;
- handles timeout and nonzero exit status;
- validates that the output is playable;
- keeps the original when the result is not smaller;
- atomically replaces the stored source only after successful validation;
- refreshes path, extension, size, and video metadata consistently;
- removes temporary outputs in every branch.

The UI accurately reflects whether the original or compressed file is active. Batch compression never changes an item merely because the browser confirmation dialog was dismissed.

## Guided A1 Interface

### Visual Direction

The redesign keeps the established modern dark appearance: near-black page background, elevated charcoal surfaces, violet primary accents, soft borders, restrained radii, and high-contrast typography. It improves hierarchy rather than introducing a new brand.

The interface uses one strong action color, clearer section titles, larger actionable labels, consistent spacing, visible focus states, and plain Portuguese. Low-contrast gray text is reserved for secondary explanations, never for buttons or required controls.

### Structure

The main workflow has four meaningful stages:

1. **Arquivos** — add, inspect, compress, remove, or retry up to ten videos.
2. **Módulo** — choose HV1, HV2, HV3, or HV4 with concise outcome-oriented descriptions.
3. **Ajustes** — show essential controls and summarized optional features.
4. **Processar** — confirm the queue, run it, follow progress, and access results.

The active stage is visually dominant; completed stages remain clickable for revision. Users never lose the selected file count, active module, or next action.

### Desktop Layout

After files are selected, a compact left rail summarizes the file queue. The main pane contains the active stage. The file rail provides names, sizes, statuses, compression state, and a clear `Gerenciar arquivos` action without competing with the primary workflow button.

### Progressive Disclosure

Within Ajustes:

- module-essential settings are open;
- visual noise has a visible on/off summary, selected type, and intensity;
- audio, metadata, robustness, face/OCR, and technical settings appear as clearly named expandable rows when relevant to the active module;
- irrelevant controls are absent rather than disabled without explanation;
- expansion state does not alter configuration values;
- advanced controls retain all existing functionality.

Each stage has one primary action. Secondary actions use lower emphasis and destructive actions are visually distinct. Button labels describe outcomes, including the number of queued videos when known.

### Responsive and Accessible Behavior

On narrow screens, the file rail becomes a compact summary above the main pane. Controls stack without horizontal scrolling. All controls remain native keyboard-operable elements with associated labels, visible focus, sufficient contrast, and status text that does not rely on color alone. Dynamic queue and progress messages use appropriate live regions.

## Data Flow

The frontend maintains a single normalized state for files, selected module, module configuration, optional settings, active stage, jobs, and results. Guided navigation renders from that state; it does not create parallel configuration copies.

For a batch, the frontend takes the next uploaded item, serializes the active configuration, submits one job, watches it to a terminal state, records the outcome, then advances. The backend worker remains the authoritative resource gate. Reload recovery is limited to server-known uploaded files and jobs available in the current process; full durable queue recovery is outside this scope.

## Error Handling

Every failure message states what failed and what the user can do next. Upload errors stay attached to their file. Queue and processing errors preserve successful results. Compression errors keep the original. HV4 target misses display metrics as completed experimental outcomes. Fatal model or output errors offer retry after cleanup.

Authentication data remains outside the UI redesign. The existing local JSON repository continues to be used, but startup must not silently replace a nonempty user store. Runtime paths must resolve consistently so launching through different entry points uses the same account data.

## Testing and Acceptance

Automated coverage includes:

- HV4 request validation, window processing, target-miss semantics, muxing, visual-noise output, cleanup, and resource fallback;
- streamed upload chunking, size/quota boundaries, invalid signatures, partial batches, and ten-file enforcement;
- queue ordering, one-at-a-time execution, transitions, failures, WebSocket/polling fallback, and polling termination;
- compression command construction, bounded threads, output validation, atomic replacement, metadata refresh, no-smaller-result behavior, and cleanup;
- frontend state, progressive disclosure, keyboard semantics, module-specific visibility, batch retry, and action labels;
- regression coverage for HV1, HV2, HV3, image modules, authentication, exports, and existing visual noise.

Local acceptance uses synthetic short videos with and without audio plus a small multi-file batch. It verifies playable outputs, preserved audio/video streams, bounded process concurrency, stable server responsiveness, no whole-file upload reads, no orphaned temporary files, and correct UI behavior at desktop and mobile widths.

Before completion, run the full Python and JavaScript suites, syntax/compile checks, targeted FFmpeg integration tests, an HV4 end-to-end smoke test with local model resources, a batch queue smoke test, and browser inspection of every guided stage. Commit and push occur only after these checks and a final diff review that excludes the retained local backup and design-companion artifacts.
