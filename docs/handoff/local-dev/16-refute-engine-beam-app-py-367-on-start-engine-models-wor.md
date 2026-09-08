# Refute: [engine/beam_app.py:367 (`_on_start`), engine/models/worker_readiness.py:95-97, engine/models/readiness_reporter.py:70-82] `HIDEVIDEO_MODEL_RE

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `a447bb9a3ada228ce`
- **State when the workflow was stopped:** INTERRUPTED — did not return
- **Assistant turns:** 12
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-a447bb9a3ada228ce.jsonl`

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

Where: engine/beam_app.py:367 (`_on_start`), engine/models/worker_readiness.py:95-97, engine/models/readiness_reporter.py:70-82
Claim: `HIDEVIDEO_MODEL_RELEASE` is read with a `""` default and is set nowhere in the repository — not in .env.example, not in deploy/fly/README.md, not in any compose file — and every pipeline pool's `on_start` fails closed on it, so no `process_*` container can start in a real Beam deployment.
Claimed failure: `_on_start(pool)` calls `prepare_worker_models(..., HttpModelRepository(release=os.environ.get("HIDEVIDEO_MODEL_RELEASE", "")))`. `active_release()` then returns `{"release": ""}`, and `prepare_worker_models` compares it to `packaging/model_manifest.json`'s release (`"2026.08.22.1"`): `active["release"] != manifest.release` → `WorkerReadiness("blocked", errors=("active_release_mismatch",))`. `_on_start` raises `RuntimeError("model_readiness_blocked:...")`, so the container never claims a task. This gate is attached to `process_cpu`, `process_cuda` AND `process_whisper`, so with the variable unset every job dispatched by POST /api/process sits `queued` forever (the reconciler re-dispatches it into the same wall). Only `validate_upload` and `media_task_cpu`, which have no `on_start`, still run.
````
