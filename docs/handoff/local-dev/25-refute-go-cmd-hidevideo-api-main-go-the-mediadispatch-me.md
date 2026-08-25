# Refute: [go/cmd/hidevideo-api/main.go (the `mediaDispatch`/`mediaStore` block), go/internal/httpapi/mediatasks.go:47-49, go/internal/httpapi/internal_

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `a83885a900fc57903`
- **State when the workflow was stopped:** INTERRUPTED — did not return
- **Assistant turns:** 21
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-a83885a900fc57903.jsonl`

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

Where: go/cmd/hidevideo-api/main.go (the `mediaDispatch`/`mediaStore` block), go/internal/httpapi/mediatasks.go:47-49, go/internal/httpapi/internal_mediatasks.go:15-17
Claim: compress, rescale and the reference-face embedding are completely absent from the local stack: their routes are only mounted when the dispatcher is a `*dispatch.Beam`, so nothing can create a `media_tasks` row, the local worker's `media` branch can never find work, and even a hand-seeded row's verdict would 404.
Claimed failure: `mediaStore` is assigned only inside `if beam, ok := dispatcher.(*dispatch.Beam); ok`, and locally `cfg.Beam.Configured()` is false so `dispatcher` is nil. `registerMediaTaskRoutes` then returns early (`s.mediaTasks == nil`), so `POST /api/compress/{video_id}`, `POST /api/reference-face`, `GET /api/media-tasks/{task_id}` and `POST /api/export/{job_id}/rescale` are unregistered — and on the SPA origin (:8081) nginx sends all of `/api/` to Go, so `webapp/src/app/upload/page.tsx:496` (`api.compress`), `webapp/src/components/ReferenceFacePicker.tsx:63` (`api.referenceFace`) and the job page's rescale all get a 404. `registerInternalMediaTaskRoutes` is gated on the same field, so `/internal/media-tasks/{id}/complete|fail` do not exist either: `engine/media_tasks.py::run_media_task` posts its verdict with a client that raises on failure, so a task would stay `queued` forever. Nothing in `backend/` touches `media_tasks` (grep: zero hits outside migrations), so the table stays empty and `LocalWorker.run_once`'s `media` arm is dead code. docs/local-worker.md's table nonetheless lists `compress`, `rescale` as "Fine" and `reference_face` as "Works" on a local machine.
````
