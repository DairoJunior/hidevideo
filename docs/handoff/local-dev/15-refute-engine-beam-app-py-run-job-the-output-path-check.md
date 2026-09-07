# Refute: [engine/beam_app.py `_run_job` (the `_output_path` check), versus scripts/local_worker.py `run_job`'s `terminal_state == "blocked"` branch] Th

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `a7a6ef2f815f50d41`
- **State when the workflow was stopped:** INTERRUPTED — did not return
- **Assistant turns:** 19
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-a7a6ef2f815f50d41.jsonl`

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

Where: engine/beam_app.py `_run_job` (the `_output_path` check), versus scripts/local_worker.py `run_job`'s `terminal_state == "blocked"` branch
Claim: The Beam job handler has no branch for an HV5 content-policy refusal, so a blocked job is reported to the user as a missing-output fault after three Beam retries.
Claimed failure: `engine/pipeline/hv5_pipeline.py:66` returns `{"terminal_state": "blocked", ...}` with no output file written. `scripts/local_worker.py` checks for that and posts the reason code to `/fail`; `_run_job` in beam_app.py does not — it goes straight to `_output_path(job, results)`, finds no `output_video`/`output_image` key, falls back to `job.output_video_path`, sees `not output.is_file()`, posts `report_failure(job_id, "pipeline_output_missing:/tmp/.../output.mp4")` and raises `FileNotFoundError`. The raise makes Beam retry the task (`retries=3`), and each retry blocks again the same way. The user's job ends `failed` with a path-shaped diagnostic instead of the policy reason, having paid for three container runs.
````
