# HV4 Dual-ASR, Shared Audio and Unified Metadata Design

**Date:** 2026-08-29
**Status:** Approved in chat; awaiting written-spec confirmation
**Scope:** Existing local/online HideVideo application, legacy frontend, persistent jobs, HV1-HV7 and Hide Image metadata paths

## Objective

HV4 accepts a video containing human-audible speech A and a user-supplied target text B. It produces a standards-compatible video whose picture is preserved unless the optional visual layer is enabled, whose human-audible content remains predominantly A, and whose local ASR evaluation is intentionally steered toward B. The result must report what each selected recognizer actually transcribed; it must never label partial similarity as exact success.

The first implementation supports two ASR families only:

1. **Whisper Base multilingual** as the primary differentiable optimizer and first validator.
2. **Wav2Vec2/XLS-R CTC** as the second target/validator. Portuguese uses the pinned `jonatasgrosman/wav2vec2-large-xlsr-53-portuguese` artifact after readiness validation. Other languages require an explicitly registered, language-compatible CTC checkpoint; they may not silently reuse the Portuguese model. Main-language XLS-R artifacts are catalogued for on-demand administrator installation instead of being downloaded inside a processing job.

Meta MMS, HuBERT and WavLM are intentionally deferred.

## User Experience

### HV4 configuration

The existing Text B field remains the primary control. The arbitrary 500-character browser limit is removed. The backend accepts a non-empty target subject to a configurable administrative byte limit designed to prevent malformed requests rather than to force short phrases.

The model section exposes:

- primary model: **Whisper** (internally `base`, multilingual);
- second model: **Wav2Vec2/XLS-R**;
- validation selection: Whisper, XLS-R, or both;
- local availability/readiness beside each model;
- a clear warning when the selected language lacks an XLS-R checkpoint.

The execution button remains HV4-specific and creates `hide_video_4` unconditionally. Stale fields from HV6/HV7 or another draft cannot override the selected module, upload identifier or execution route.

### Searchable language catalogue

The current three-option native `<select>` is replaced by an accessible searchable combobox. Search is case- and accent-insensitive and matches the Portuguese label, native label, English label and ISO/Whisper code. Keyboard navigation, screen-reader labels, no-result feedback and a clear action are required.

The priority group is always shown first in this order:

1. Portuguese;
2. English;
3. Spanish;
4. French;
5. German;
6. Italian;
7. Mandarin Chinese;
8. Japanese;
9. Korean;
10. Arabic;
11. Hindi;
12. Russian.

The remaining Whisper-supported languages follow alphabetically by the localized Portuguese display name. The browser does not maintain a divergent hard-coded language list: it consumes a versioned backend catalogue generated from the installed Whisper tokenizer language map plus curated localized/native labels.

Whisper Base is one multilingual artifact, so selecting another supported language does not download another Whisper model. XLS-R is different: each language selection resolves an explicitly registered fine-tuned CTC checkpoint. The interface shows one of `installed`, `available to install` or `unsupported`. If XLS-R is unavailable for the selected language, Whisper remains usable and XLS-R cannot be silently selected or substituted.

The initial XLS-R catalogue covers the priority languages for which a compatible checkpoint passes artifact/license, tokenizer, sample-rate and smoke-test validation. Portuguese is mandatory for the first acceptance run. Additional priority-language checkpoints are installed through the existing administrator artifact flow and model manifest, with disk size shown before download. A processing request never downloads a model implicitly.

### Shared audio controls

HV4 renders the same shared audio panel used by HV2, with the same administrator-facing choices and intensity semantics:

- HF noise;
- jitter;
- combined;
- psychoacoustic;
- pitch shift;
- formant;
- spectral notch;
- synthetic room/reverb;
- all transformations;
- intensity from 10% through 100%.

The shared transforms run before the targeted optimizer. The optimizer therefore sees the same waveform that will later be muxed. The final encoded artifact is always revalidated; a transform may not be reported as successful merely because the pre-encode waveform matched.

### Results

The current six-card HV4 summary containing full purple/yellow transcripts, target, exact-match flag, SNR and L-infinity is removed.

The default result is a compact two-row ASR table:

| Model | Exact target | Similarity | Status |
|---|---:|---:|---|
| Whisper | Yes/No | 0-100% | Confirmed/Partial/No influence/Unavailable |
| XLS-R | Yes/No | 0-100% | Confirmed/Partial/No influence/Unavailable |

Full original and processed transcripts, per-window diagnostics, SNR, L-infinity, attempt history and model artifact identifiers appear only in a collapsed administrator technical-details section. User-facing results do not expose internal checkpoint names.

## Directed ASR Pipeline

### Preprocessing

1. Inspect the source with ffprobe and require a decodable, positive-duration audio stream.
2. Extract mono PCM at 16 kHz without loading the complete media file into browser or API memory.
3. Apply the optional shared HV2 audio transforms with their persisted seed and intensity.
4. Divide the waveform into bounded windows. Retain exact sample offsets for reconstruction.

### Target planning

The current behavior sends the complete B text to every 30-second window and then compares the entire multi-window transcript with B. That makes exact success structurally unlikely and is replaced.

A target planner normalizes B once and assigns target tokens to windows in order. Allocation is proportional to usable speech duration, with sentence boundaries preferred and word boundaries mandatory. Empty/silent windows are not assigned target content. The concatenation of all assigned segments equals the normalized B text.

Each result stores the target segment assigned to every window. Exact overall success means:

- every non-empty assigned segment exactly matches its model's normalized window transcription; and
- the normalized concatenation of the window transcriptions exactly equals normalized B after the final encode/mux cycle.

Similarity is reported separately using normalized word error/sequence similarity and cannot set `target_matched=true`.

### Adaptive Whisper stage

Whisper Base is loaded on CPU by default and may use an explicitly supported accelerator. Model parameters remain frozen; only the perturbation tensor receives gradients.

For each assigned window:

1. optimize with the configured initial epsilon, step count and learning rate;
2. decode at bounded checkpoints rather than only after all steps;
3. stop early on exact segment match;
4. if unmatched, retry from the best candidate using the next server-owned schedule;
5. never exceed the administrator-configured attempt, time and perturbation ceilings;
6. preserve the best candidate according to exact match first, similarity second, loss third.

The retry schedule is persisted in job evidence. The UI may expose a performance profile, but it cannot send arbitrary model paths or unbounded resource values.

### XLS-R stage

XLS-R is a genuine CTC recognizer, not a label-only validator. Its processor vocabulary must encode the assigned B segment before work begins. Unsupported target characters or languages fail validation with an actionable message.

The first release uses XLS-R primarily as an independent final validator and transfer measurement. A bounded CTC refinement pass may run after Whisper only when the artifact is installed, the language is supported and memory readiness passes. It uses CTC loss against the same per-window target while retaining a penalty that limits regression in the Whisper candidate. Models are loaded sequentially, never resident together on the 16 GiB local machine.

### Final encode and verification

The reconstructed audio is muxed with the source video and encoded for broad playback:

- MP4 container;
- H.264 video (stream-copy when compatible, otherwise `yuv420p`);
- AAC audio;
- positive duration;
- `faststart`;
- audio stream required when the input had audio.

Both recognizers run again against audio extracted from the final artifact. Only this post-encode evaluation determines the public result. A successful pre-encode candidate that fails after encoding is retried if budget remains; otherwise it is reported honestly as partial or unsuccessful.

## ASR Registry and Model Lifecycle

A small registry owns model identifiers, supported languages, sample rate, tokenizer/processor factory, artifact revision/checksum, estimated memory and availability. Requests contain stable public IDs only (`whisper`, `xlsr`), never repository paths.

The same registry exposes the versioned language catalogue and per-language ASR readiness. Language codes are validated server-side against the selected model. Unknown codes, Whisper/XLS-R language mismatches and missing fine-tuned CTC heads fail before a job is created.

Model artifacts are installed explicitly and recorded in the existing model manifest. Runtime processing is offline after installation. Missing artifacts do not trigger an uncontrolled download inside a job. Readiness reports an installation action and prevents the job from starting with a misleading generic error.

The worker loads one ASR model at a time, releases model/processors and invokes the existing device-memory cleanup before loading the next. HV4 remains available on local CPU when cloud credit or GPU workers are unavailable.

## Unified Metadata Processing

All HV1-HV7 and Hide Image pipelines delegate to one public metadata service. Module-specific field names may remain temporarily as adapters, but they normalize to the same contract:

- `preserve`: preserve original container and stream metadata;
- `strip`: remove container/stream metadata and verify removal;
- `simulate_iphone`: strip first, then inject one coherent simulated iPhone profile;
- `simulate_mobile`: strip first, then inject one coherent simulated current-mobile profile.

Simulation is randomized with a cryptographically seeded generator by default and reproducible with an optional administrator seed. A single profile is resolved once per artifact, preventing mismatched device, OS, date, encoder and location values.

The device catalog is versioned and initially includes current-generation families such as iPhone 17/17 Pro/Air, Pixel 10/10 Pro and contemporary Samsung/Xiaomi flagships. Operating-system and camera/container tags must be coherent with the selected family.

Simulated profiles use a closed location allow-list of representative major cities in the United States, Canada, United Kingdom, Western Europe, Japan, Australia, Singapore, Brazil, Chile, Uruguay, Argentina, Mexico, Panama and Costa Rica. Coordinates are synthetic jittered points, never copied from a user's location. Simulated origin remains present in persisted administrator evidence. The media contains only the selected profile fields needed for the local metadata experiment.

Every metadata operation returns structured evidence including normalized mode, success, origin, injected field summary and post-write ffprobe/ExifTool verification. Metadata failure fails the artifact instead of silently returning an unprocessed file.

## Execution Routing and Resource Controls

HV4 exposes explicit local CPU, compatible local accelerator and cloud routes. Automatic routing may select only a currently ready route. It cannot silently switch modules or routes after submission. Cloud unavailability does not disable local CPU.

Arbitrary UI restrictions are removed, but correctness and stability controls remain server-owned:

- supported formats and decodability checks;
- one heavy local ASR model resident at a time;
- one local HV4 pipeline at a time;
- bounded attempts, elapsed time, epsilon and steps;
- disk-space and memory-pressure checks before each next stage;
- no media bytes persisted in browser/session state;
- no success without post-encode validation.

## Persistence Contract

HV4 job config adds stable fields for:

- primary ASR public ID;
- validation ASR IDs;
- language;
- target B;
- adaptive profile/ceilings;
- shared audio enabled/mode/intensity/seed;
- normalized metadata mode/seed/location policy.

The result payload adds a versioned `asr_evaluations` object keyed by public model ID. Each entry contains availability, exact match, similarity, normalized transcript, raw transcript (administrator evidence), window evaluations, model revision and timing. Legacy top-level Whisper fields remain readable during migration but are no longer used by the new UI.

## Error Handling

Errors identify their stage and do not become a generic “processing failed” message. Required cases include:

- target B empty or unencodable;
- no source audio;
- model artifact unavailable;
- language/checkpoint mismatch;
- memory/disk pressure before a new stage;
- optimization budget exhausted without exact match;
- final encode or audio preservation failure;
- metadata post-write verification failure.

Budget exhaustion is a completed experimental result with `target_matched=false`, not a pipeline crash. Invalid artifacts and lost audio are hard failures.

## Test Strategy

Implementation follows red-green-refactor. Required coverage:

1. frontend request cannot be overwritten by stale module/route fields;
2. HV4 renders both public ASR options and the shared HV2 audio controls;
3. searchable language combobox keeps priority languages first and filters by localized/native/English name or code;
4. frontend and backend use the same versioned Whisper language catalogue;
5. XLS-R availability is resolved per language and never silently falls back to a wrong checkpoint;
6. legacy oversized six-card result is absent;
7. target planner concatenates segments back to B and handles silence/short final windows;
8. exact match is based on final per-window and concatenated output, never similarity alone;
9. adaptive search stops early and respects ceilings;
10. Whisper and XLS-R adapters normalize transcripts consistently;
11. XLS-R rejects unsupported language/vocabulary before processing;
12. model lifecycle loads/unloads sequentially;
13. final MP4 is non-empty, decodable, positive-duration and preserves audio;
14. all modules normalize to the unified metadata contract;
15. simulated modes strip first, use coherent modern profiles and pass post-write verification;
16. local CPU remains selectable when cloud/GPU is unavailable;
17. existing frontend and backend regression suites remain green.

An end-to-end acceptance run uses a short, user-owned video with clear speech A and a concise B target first. A long-video run follows only after the short fixture proves pipeline integrity. The acceptance report states exact success independently for Whisper and XLS-R; it does not require or claim universal success.

## Delivery Constraints

- Preserve unrelated working-tree changes.
- Do not commit or push without explicit authorization.
- Do not restart/cancel active media jobs.
- Do not install/download multi-gigabyte model artifacts without the normal approval required for network and disk changes.
- Meta MMS, HuBERT and WavLM remain out of scope for this delivery.

## Acceptance Criteria

The change is complete when:

1. HV4 reliably submits and executes as HV4 locally without cloud credit.
2. Whisper Base and Portuguese XLS-R are real, readiness-checked recognizers.
3. All Whisper-supported languages are searchable, with the twelve priority languages pinned first.
4. XLS-R readiness and installation status are accurate for each selected language.
5. B is segmented coherently and exact-match status derives from final encoded audio.
6. The shared HV2 audio panel works in HV4 with identical options and persisted values.
7. The purple/yellow full-transcript summary cards are removed and replaced by the compact two-model table.
8. Metadata behavior is consistent and verified across every supported video/image module.
9. Output plays on desktop and mobile-compatible players and passes ffprobe validation.
10. Automated tests and one short end-to-end acceptance run pass with an honest per-model result.
