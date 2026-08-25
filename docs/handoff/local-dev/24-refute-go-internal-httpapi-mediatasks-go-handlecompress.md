# Refute: [go/internal/httpapi/mediatasks.go, `handleCompress` (the comment above `openAndDispatch`) and internal_mediatasks.go `adoptCompression`'s fin

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `a9130a86476b44df6`
- **State when the workflow was stopped:** INTERRUPTED — did not return
- **Assistant turns:** 21
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-a9130a86476b44df6.jsonl`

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

Where: go/internal/httpapi/mediatasks.go, `handleCompress` (the comment above `openAndDispatch`) and internal_mediatasks.go `adoptCompression`'s final `s.deleteObject(ctx, previousKey)`
Claim: handleCompress claims "One compression per upload at a time, and none while a job is reading it", but nothing checks for an active job; a compression that lands while a job is still queued deletes the object that job was told to read.
Claimed failure: `mediatasks.Store.Open`'s only guard is the partial unique index on `(owner_id, dedupe_key) where state <> 'failed'`, which dedupes identical compress requests and nothing else — there is no query against `hidevideo.jobs`. So a user can POST /api/process and then POST /api/compress/{id}. The job's `input_key` was captured at dispatch time from `upload.ObjectKey`; if the compression's verdict arrives before the worker container has downloaded (cold start, or a job left `pending` for the reconciler), `adoptCompression` succeeds and then deletes `previousKey`. `_run_job`'s `store.download_file(input_key, source)` then fails on a missing key and the job is reported failed with an S3 error the user cannot act on.
````
