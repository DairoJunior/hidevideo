# Refute: [go/internal/uploads/validation.go, `ReplaceObject` (the `and multipart_state = $8` guard), called from go/internal/httpapi/internal_mediatask

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `ad8c0c510377756b1`
- **State when the workflow was stopped:** INTERRUPTED — did not return
- **Assistant turns:** 21
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-ad8c0c510377756b1.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## What it returned

_Nothing — interrupted before returning. Its work is whatever is in the files above plus its transcript._

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
Try to REFUTE this claim about /Users/user/hidevideo. Read the actual files before answering.
Say real=true only if you can trace the failure yourself.

Where: go/internal/uploads/validation.go, `ReplaceObject` (the `and multipart_state = $8` guard), called from go/internal/httpapi/internal_mediatasks.go `adoptCompression`
Claim: A completed compression silently fails to adopt for any upload whose `multipart_state` is NULL — which is every upload created by the chunked/resumable path and every row predating migration 0004 — and the freshly compressed object is then deleted while the client is told the file was compressed.
Claimed failure: `ReplaceObject` requires `state = 'available' AND multipart_state = 'available'`, and `multipart_state` is only ever set to `'available'` by `MarkAvailable` on the multipart path. `backend/storage/upload_repository.py::reserve` (the resumable path) never writes `multipart_state`, and `mark_available` (line 295) does not set it either; migration 0004 added the column with no backfill. `webapp/src/lib/upload.ts` falls back to `uploadChunked` whenever direct upload 503s, so such rows exist in production. For one of them: `readableUpload` passes (it only checks `state == "available"` and a non-empty object key), the worker re-encodes and reports `compressed: true` with `object_key`/`byte_size`/`saved_percent`, `Complete` applies, then `ReplaceObject` matches zero rows → `adoptCompression` takes the `!moved` branch, logs "a compression finished for an upload that had moved on" at Info and calls `deleteObject(outputKey)`. The task's `result` still says `compressed: true` with the savings, so the UI reports a compression that did not happen and the upload still points at the original bytes.
````
