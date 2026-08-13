# Resumable Large Upload Design

## Objective

Allow authenticated users to upload as many as 10 image or video files, with a maximum of 500 MB per file, through Cloudflare Free/Pro without holding a complete video in browser or server memory. A successful upload must reveal the module-selection step immediately. A failure must produce a useful per-file error and a retry action instead of leaving progress at 100%.

## Scope

This subproject fixes the duplicate PostgreSQL upload reservation and replaces large single-request uploads with resumable chunks. It does not add a second GPU worker. Multi-GPU scheduling is a separate subproject that starts after production timing metrics distinguish upload, queue, CPU preprocessing, and GPU processing time.

## Constraints

- Maximum 10 files per batch.
- Maximum 500 MB per file.
- Chunk size: 8 MiB, comfortably below Cloudflare's 100 MB Free/Pro request limit.
- Video bytes are streamed to disk and never accumulated as a complete in-memory object.
- Existing authenticated cookie session is required for every chunk operation.
- Upload ownership is enforced on every operation.
- PostgreSQL stores upload state and metadata; media bytes stay on the GPU host for this phase.
- Existing one-request endpoints remain available for images and files up to 8 MiB for backward compatibility.
- Completed and abandoned files follow the existing 24-hour retention policy.

## Architecture

### Upload session

The client starts an upload with filename, declared byte size, media kind, and MIME type. The server validates the extension, declared size, user quota, and batch constraints, allocates one UUID, creates one `missing` upload row, and creates a temporary `.part` file. It returns the upload UUID, chunk size, and the next expected byte offset.

The client sends sequential chunks with the upload UUID and explicit offset. The server verifies ownership, ensures the offset exactly matches the current file size, streams the request body into the `.part` file with bounded reads, and returns the committed offset. Repeating an already committed chunk returns the current offset without appending duplicate bytes.

The client completes the session after all bytes are committed. The server verifies declared and actual size, validates magic bytes, probes video/image metadata, computes SHA-256 incrementally from disk, atomically renames `.part` to its final path, and transitions the existing row to `available`. It never inserts the upload row a second time.

### Persistence

The baseline upload table already contains the required identity, ownership, size, path, state, expiry, and media facts. A new migration adds `expected_size`, `received_size`, and `upload_completed_at`. `state='missing'` represents an active or abandoned reservation; `available` represents a finalized upload. Offset updates are conditional and transactional so concurrent or repeated requests cannot corrupt the file.

### Client behavior

Each batch item has `waiting`, `uploading`, `finalizing`, `uploaded`, or `failed` state. Progress uses the server-confirmed offset rather than only browser network progress. A failed item displays the HTTP error and a retry button. Successful items reveal the module selector as soon as the first upload finalizes; remaining files can continue uploading. The client sends at most one chunk per file and one file at a time initially to avoid saturating the GPU host uplink.

### Error handling and security

- Reject unknown UUIDs and foreign-owned sessions with the same 404 response.
- Reject offsets that move forward, overlap incorrectly, or exceed declared size.
- Reject invalid magic bytes and invalid media by deleting the partial file and marking the row deleted.
- Clean abandoned `.part` files after 24 hours.
- Never trust client paths or filenames for storage paths.
- Keep Cloudflare proxying and TLS enabled; no DNS-only upload hostname is required.
- Do not log cookies, database URLs, upload bytes, or TOTP secrets.

## Validation

- Unit tests for one-time reservation, offset enforcement, retry idempotency, size limit, ownership, finalization, and cleanup.
- Frontend contract tests for 8 MiB chunking, server-confirmed progress, failure text, retry, and module reveal.
- Full existing test suite.
- Production integration tests using temporary authenticated users for a small image, a small video, and a generated file larger than 100 MB through `https://hidevideo.pro`.
- Confirm stable RAM during the large upload and that the final file checksum matches the client fixture.

## Multi-GPU follow-up

After this upload fix is live, instrument timestamps for upload completion, queue wait, CPU preprocessing, GPU execution, and export. If GPU execution is the dominant cost, the recommended next design is multiple stateless GPU worker instances claiming PostgreSQL jobs with leases and reading/writing media through shared S3-compatible object storage. A stronger single GPU reduces one-job latency; two workers increase throughput and concurrent jobs. Adding GPUs before shared storage and durable worker claiming would leave jobs tied to one host and would not safely distribute execution.
