# HideVideo Hybrid Local/Cloud Architecture Design

**Status:** Approved and in staged delivery
**Date:** 2026-08-14  
**Scope:** HideVideo Web, HideVideo Desktop, direct R2 uploads, local/cloud routing, GPU workers, and secure desktop distribution

## 1. Purpose

HideVideo will adopt a hybrid execution model inspired by browser-first video editors while preserving the existing FastAPI, PostgreSQL/Supabase, Cloudflare R2, and GPU Brasil platform. Every supported computer participates locally. Lightweight and compatible operations run on the user's machine; heavy or unsupported workloads run on GPU Brasil. The product recommends the desktop application but keeps the web application fully usable.

The change must improve time-to-first-action, upload throughput, processing throughput, reliability, and infrastructure cost without removing the current upload or processing paths until their replacements pass production acceptance.

## 2. Product constraints

- At most 10 files per batch.
- Videos are limited to 300 MiB, 120 seconds, and 1920 x 1080.
- Originals and results stored in cloud infrastructure expire after 24 hours by default.
- The R2 bucket remains private.
- No whole video or image is retained in application RAM.
- Local processing uses bounded file streams and temporary files.
- Cloud processing uses R2 as shared media storage and PostgreSQL as the authoritative queue.
- Authentication remains application-managed; Supabase provides managed PostgreSQL, not Supabase Auth.
- The existing local-disk upload remains a feature-flagged rollback path during migration.
- A user can explicitly choose local or cloud execution when both are available.

## 3. Architecture overview

```text
HideVideo Web or Desktop
        |
        +-- Capability and media preflight
        |     +-- format, size, duration, resolution
        |     +-- CPU, RAM, disk, GPU/backend, model availability
        |
        +-- Local route
        |     +-- metadata operations
        |     +-- visual noise and image operations
        |     +-- compression and FFmpeg-compatible operations
        |     +-- compatible HV modules when resources pass policy
        |
        +-- Cloud route
              +-- browser/desktop -> multipart -> private R2
              +-- FastAPI control plane
              +-- PostgreSQL durable job queue
              +-- GPU Brasil worker
              +-- result -> private R2 -> authorized download
```

### 3.1 Control plane

FastAPI authenticates users, authorizes object keys, creates multipart sessions, confirms completed objects, validates ownership, records media and jobs, exposes progress, and authorizes result downloads. It does not proxy cloud media bytes in the normal path.

### 3.2 Data plane

The client uploads parts directly to R2 using short-lived presigned requests. Workers download originals to bounded temporary disk, process one heavy job per GPU, upload results to R2, and remove local workspaces in `finally` blocks.

### 3.3 Local plane

The desktop application runs the existing embedded FastAPI service on `127.0.0.1` and displays it through the native webview. A new capability service and execution router reuse the same pipeline interfaces as cloud workers. The browser version may run safe lightweight transformations using browser APIs, but it must not pretend to provide native CUDA/Metal processing.

## 4. Execution modes

The UI offers three modes:

1. **Automatic (recommended):** evaluate the file, module, available resources, installed models, upload estimate, and queue estimate; choose the lower-risk route.
2. **This computer:** allowed only when the capability policy declares the module supported. If resources deteriorate before execution, ask before falling back to cloud.
3. **Cloud:** upload to R2 and submit to the durable queue even if local execution is available.

The selected mode is stored per job, not as an irreversible global preference.

## 5. Capability policy

The desktop capability report contains no unique hardware fingerprint. It records only the data required to make a routing decision:

- operating-system family and architecture;
- logical CPU count;
- available RAM and temporary disk;
- accelerator backend: CUDA, Metal/MPS, DirectML, or CPU;
- available VRAM when safely detectable;
- FFmpeg availability and supported encoders;
- installed model IDs and verified versions;
- a short local benchmark result cached for seven days.

Each module declares an execution profile with minimum RAM, disk, accelerator backend, VRAM, required models, and a conservative time ceiling. Unknown hardware is treated as unsupported for heavy local execution, while metadata and other bounded lightweight functions remain local.

No routing decision is based only on `navigator.hardwareConcurrency` or a user-agent string.

## 6. Direct multipart upload

### 6.1 Session flow

1. The authenticated client sends filename, byte size, media kind, MIME type, and a client-generated idempotency key to FastAPI.
2. FastAPI validates ownership, extension, declared size, batch quota, and active-upload limits.
3. FastAPI creates an upload row and an R2 multipart upload using a server-generated object key.
4. The client requests signed authorization for part numbers in bounded batches.
5. The client uploads file slices directly to R2 and records each returned ETag.
6. The client sends the ordered part list to FastAPI.
7. FastAPI completes the multipart upload, verifies object size with `HEAD`, persists the object as `uploaded_unverified`, and queues media inspection.
8. Inspection validates magic bytes, duration, dimensions, decodability, and optional checksum before the object becomes `available`.

### 6.2 Performance policy

- Default part size: 16 MiB.
- Minimum concurrency: 2 parts.
- Default concurrency: 4 parts.
- Maximum concurrency: 6 parts per active file.
- Batch upload scheduler: at most 2 active files per user and 8 total part requests per user.
- Retry limit: 3 retries per part with exponential backoff and jitter.
- Reduce concurrency on timeouts, connection resets, HTTP 429, or repeated 5xx responses.
- Increase concurrency only after a stable observation window.
- Presigned authorization expires after 30 minutes and is restricted to one bucket, key, operation, upload id, and part number.

The browser never receives the R2 access key or secret key.

### 6.3 Recovery

The client persists only upload identifiers, file metadata, completed part numbers, and ETags. It does not copy video bytes into IndexedDB. After reload, the user selects the same file again, the client validates name/size/last-modified and continues missing parts. Completion and abort operations are idempotent.

Abandoned multipart uploads are aborted by a scheduled janitor. Database records and R2 multipart state are reconciled before deletion.

## 7. Processing performance

### 7.1 Queue and workers

PostgreSQL remains the authoritative queue. Workers claim jobs atomically with `FOR UPDATE SKIP LOCKED`, hold renewable leases, and may complete only jobs they own. One heavy job runs per GPU. Separate worker capabilities prevent CPU-only jobs from occupying GPU capacity.

### 7.2 Warm resources

Workers load frequently used models lazily and reuse them across jobs under a bounded cache. A worker records model-load time separately from execution time. CUDA/MPS caches are cleared only when memory pressure, module isolation, or failed execution requires it; unconditional model eviction after every healthy job is avoided.

### 7.3 Pipelining

- Media inspection may begin as soon as the R2 upload is complete.
- The user may configure a module while upload is in progress.
- The job becomes claimable only after media validation succeeds.
- CPU preparation for a claimed job may overlap another worker's GPU execution, but a single worker never starts competing unbounded work.
- Input and output are streamed through disk paths; processing libraries receive paths or bounded frame batches.

### 7.4 Local processing

The desktop local runner uses a bounded job queue and cancellation tokens. It reports the same normalized states as cloud jobs: `queued`, `preparing`, `processing`, `exporting`, `completed`, `failed`, and `cancelled`. Results remain local unless the user explicitly requests cloud backup.

## 8. Module routing

Initial policy:

| Capability | Web local | Desktop local | Cloud |
|---|---:|---:|---:|
| Media preflight/thumbnail | Yes | Yes | Fallback |
| Image metadata clean/spoof | Yes where supported | Yes | Yes |
| Visual noise/image transforms | Yes where supported | Yes | Yes |
| Video metadata operations | Limited | Yes | Yes |
| Compression/transcoding | Limited and opt-in | Yes | Yes |
| HV2/FFmpeg profile | No initial release | Yes | Yes |
| HV1/HV3/HV4 | No | Capability-gated | Yes |

The policy is configuration-driven and versioned. A server-signed policy may disable a defective local module version without disabling unrelated local operations.

## 9. User experience

The user selects files and immediately sees preflight results. Module configuration is available while a cloud upload continues. A route recommendation displays:

- selected route and reason;
- estimated upload, queue, and processing ranges;
- resources that make local execution suitable or unsuitable;
- privacy effect: whether the original leaves the device;
- a control to override the recommendation when safe.

The web application presents a non-blocking desktop recommendation with OS-specific signed download links and a visible “continue in browser” action. It must not use deceptive countdowns, forced downloads, or unsupported performance claims.

## 10. Desktop security and distribution

No installer is described as inviolable. Release guarantees are **signed, notarized, verifiable, resistant to tampering, and fail-closed on invalid updates**.

### 10.1 macOS

- Developer ID signing for the application and every nested executable/library.
- Hardened Runtime and minimum entitlements.
- Apple notarization and stapling.
- Signed DMG or PKG.
- Gatekeeper verification in release CI.

### 10.2 Windows

- Authenticode signing for executable, libraries, and installer.
- Trusted timestamping.
- MSIX or a signed installer with deterministic component manifests.
- SmartScreen reputation monitoring; EV certificate preferred when commercially justified.

### 10.3 Supply chain

- Signing keys live in a managed signing service or protected hardware-backed store, never in the repository or GPU host.
- Builds use pinned dependencies, locked hashes, an SBOM, vulnerability scanning, and provenance metadata.
- A signed release manifest contains version, minimum supported version, artifact URL, size, SHA-256, platform, architecture, and model-manifest version.
- The updater verifies TLS, manifest signature, artifact hash, platform, version monotonicity, and package signature before installation.
- Updates never execute scripts or binaries obtained from an unsigned manifest.
- Model downloads use a separately signed manifest and atomic `.part` replacement after verification.
- R2, database, and infrastructure credentials are never embedded in desktop artifacts.

## 11. Security boundaries

- R2 stays private; CORS permits only production and explicitly configured local origins.
- Object keys are generated by the server and include opaque user/upload identifiers.
- FastAPI checks ownership for create, sign, complete, abort, status, process, and download operations.
- Signed operations have the minimum method, key, upload, and lifetime scope.
- Client-declared MIME type, duration, resolution, part ETags, and checksums are untrusted.
- Validation runs after R2 completion and before processing.
- Rate limits cover active sessions, part-signing requests, completion, abort, jobs, and result downloads.
- Logs exclude cookies, passwords, TOTP secrets, database URLs, R2 credentials, presigned query strings, and media contents.
- Local loopback endpoints use an unguessable per-launch token and reject non-loopback hosts and untrusted origins.

### 11.1 Web-to-desktop authentication pairing

The desktop application never embeds a shared static authentication key and never receives the user's password. Each login creates a new high-entropy, single-use authorization ceremony:

1. The desktop application opens a loopback listener on a random operating-system-assigned port.
2. It generates a cryptographically random `state`, a PKCE verifier/challenge pair, and an ephemeral proof-of-possession key pair.
3. It opens the system browser at the HideVideo web authorization endpoint with only the public challenge, public key, state hash, and exact loopback callback.
4. The user authenticates on the official HTTPS web origin using the existing login and MFA controls.
5. FastAPI issues a short-lived, opaque, single-use authorization code bound to the authenticated user, PKCE challenge, ephemeral public key, callback, state, client type, and login transaction.
6. The browser redirects the opaque code and state to the loopback callback. No access token, refresh token, password, TOTP secret, or session cookie appears in the callback URL.
7. The desktop application verifies state and exchanges the code plus PKCE verifier and proof of possession over HTTPS.
8. FastAPI atomically consumes the code and returns a short-lived access token plus a rotating refresh credential scoped to the desktop client.
9. The refresh credential is stored only in macOS Keychain or Windows DPAPI/Credential Manager; access tokens remain memory-only.

Security properties:

- at least 256 bits of operating-system cryptographic randomness for state and verifier;
- authorization code lifetime at most 60 seconds and exactly one successful exchange;
- exact callback matching and loopback-only callback addresses;
- PKCE uses `S256`; plain PKCE is rejected;
- proof-of-possession binds exchange and refresh operations to the desktop-held private key;
- refresh credentials rotate on every use, and reuse revokes the credential family;
- logout revokes the desktop session independently of the browser session;
- device sessions are visible and revocable from the user's security page;
- login and refresh rate limits apply per account, IP risk bucket, and device session without creating a stable hardware fingerprint;
- authorization codes, verifiers, private keys, tokens, callback query strings, and cookies are never logged;
- closing or timing out the flow destroys the ephemeral private key, verifier, listener, and incomplete transaction;
- the system browser is mandatory for web authentication; an embedded webview never collects the web password.

The protocol is described as **ephemeral, single-use, replay-resistant, and device-bound**, not inviolable.

## 12. Persistence changes

PostgreSQL gains explicit multipart and execution-routing state. Migrations remain append-only under Alembic in schema `hidevideo`.

Required concepts:

- upload storage backend and object key;
- R2 multipart upload id and lifecycle state;
- declared/verified byte size and media facts;
- idempotency key scoped to owner;
- selected/recommended execution route and decision reasons;
- local client version/capability class without a persistent fingerprint;
- desktop authorization transactions, revocable device sessions, rotating refresh credential hashes, and reuse-detection state;
- upload, queue, model-load, preparation, execution, export, and download timestamps;
- cleanup state and last cleanup error.

Secrets and signed URLs are never persisted.

## 13. Observability and targets

Metrics are segmented by web/desktop, local/cloud, module, file size band, worker, and result status without storing filenames.

Initial service targets:

- multipart session creation p95 below 500 ms, excluding external outage;
- module configuration available within 1 second after file preflight;
- 99% of completed multipart sessions become visible to the API within 5 seconds;
- no whole-file allocations in web API or workers;
- no duplicate job completion under worker lease loss;
- local lightweight operations begin within 2 seconds after validation;
- expired cloud media is removed within the retention window plus a 1-hour cleanup allowance.

The admin view exposes time spent in upload, validation, queue, model load, processing, export, and download authorization. Additional GPUs are justified by queue and GPU-execution measurements, not upload latency.

### 13.1 Safe browser and edge caching

Caching accelerates the application shell, never the custody of private media. The browser Service Worker and Cloudflare edge may cache only versioned public assets such as CSS, JavaScript, fonts, icons, static illustrations, the public module catalog, and signed desktop-release metadata. Asset filenames include a content hash and use long-lived `public, immutable` caching. HTML entry points use `no-cache` with revalidation so a new deployment can immediately select the new asset graph.

Authenticated HTML and API responses use `private, no-store`. Login, session, administration, user/job/upload state, presigned R2 URLs, pairing transactions, and security responses must never enter a shared cache. Original media, processed results, and full-resolution previews are never persisted by the Service Worker or copied into Cache Storage/IndexedDB. Session-only thumbnails use revocable object URLs or a bounded in-memory cache and are discarded on removal, logout, navigation, or reload.

The Service Worker is fail-safe and narrowly scoped:

- a versioned allowlist determines every cacheable URL;
- navigation uses network-first with a static offline shell only where authentication is not implied;
- public immutable assets use cache-first after integrity/version checks;
- API, R2, `/login`, `/admin`, `/desktop`, and download/upload paths are always network-only;
- activation deletes obsolete named caches under a fixed storage budget;
- it never stores request/response headers containing credentials or signed query strings;
- clearing site data removes all local presentation caches without affecting authoritative PostgreSQL/R2 state.

Cloudflare may cache the same public hashed assets at the edge. It must bypass cache when a request contains the authentication cookie or targets an API, media, pairing, administration, or signed-download path. Cache rules are maintained as versioned infrastructure configuration and tested for both cache hits and mandatory bypasses.

Sustainability goals are fewer repeated asset transfers, lower FastAPI/Nginx bandwidth and CPU, bounded client storage, deterministic eviction, and zero additional retention of user media.

## 14. Failure behavior

- R2 unavailable: preserve local mode; cloud mode reports a retryable storage incident and does not create an executable job.
- PostgreSQL unavailable: fail closed with the approved maintenance message; do not bypass authentication or queue state.
- GPU worker unavailable: keep validated jobs queued and show queue status.
- Local resource exhaustion: stop cleanly, retain the original, remove partial output, and offer cloud processing.
- Browser reload: recover multipart control state and require re-selection of the original file; never silently restart from zero.
- Invalid completed object: mark rejected, abort further processing, schedule deletion, and present a precise validation error.
- Lost worker lease: stop work, discard temporary output, and let retry policy requeue safely.

## 15. Delivery phases

1. Instrument the existing upload and processing stages and enforce the 300 MiB/120-second/1080p limits.
2. Add server-side multipart orchestration, persistence, and R2 security tests behind a feature flag.
3. Add the adaptive browser multipart client with retry, resume, abort, and legacy fallback.
4. Enable configuration during upload and immediate post-validation job submission.
5. Add the shared capability schema and desktop automatic router.
6. Move metadata, image noise, compression, and HV2-compatible work to the local runner.
7. Add capability-gated heavy local modules only after benchmark and memory acceptance.
8. Harden, sign, notarize, verify, and publish desktop releases.
9. Enable the desktop recommendation in the web UI.
10. Tune GPU model caches and worker pools from production timing data; add GPU capacity only when queue SLOs justify it.
11. Add the allowlisted Service Worker and Cloudflare static-asset cache rules only after cache-isolation tests pass.

Each phase deploys independently and retains a rollback switch until its acceptance suite passes in production-like infrastructure.

## 16. Acceptance criteria

- A 300 MiB video uploads directly from client to R2 without passing media bytes through FastAPI.
- Failed parts retry independently; reload resumes missing parts after the same file is reselected.
- Thirty concurrent users are load-tested with bounded per-user and global concurrency.
- Upload completion is idempotent and cannot attach another user's object.
- Invalid media never enters the processing queue.
- Module controls remain usable while upload runs.
- Local metadata, noise, compression, and approved modules work without uploading originals.
- Automatic routing explains its decision and never selects unsupported local execution.
- Workers process R2 objects through temporary files, keep bounded memory, and clean up after success, failure, cancellation, and lease loss.
- Web, API, database, R2, and worker failures have explicit user-facing states and actionable logs.
- macOS and Windows production artifacts reject modified packages and unsigned update manifests.
- A desktop login cannot be completed with a reused/expired code, a different PKCE verifier, a different proof-of-possession key, or a non-loopback callback.
- Desktop logout and device revocation invalidate refresh credentials without exposing browser session cookies to the app.
- Existing web upload and cloud processing remain available as rollback paths during migration.
- Repeat visits load hashed public assets from browser/edge cache while HTML revalidates and authenticated/API/media/presigned responses always bypass cache.
- Logout, reload, cache upgrade, and storage-pressure tests leave no private media, tokens, signed URLs, pairing state, or authenticated responses in browser Cache Storage or IndexedDB.
- Full unit, integration, security, browser, desktop packaging, multipart load, and end-to-end processing suites pass before rollout.

## 17. Out of scope for the first release

- Real-time collaborative timeline editing.
- A public R2 bucket or permanent public media URLs.
- Peer-to-peer transfer between customers.
- Shipping proprietary cloud-only models merely to avoid GPU cost.
- Automatically installing kernel drivers or GPU runtimes.
- Claiming that local processing is always faster than cloud processing.
