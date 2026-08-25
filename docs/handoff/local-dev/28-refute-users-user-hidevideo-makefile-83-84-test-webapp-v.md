# Refute: [/Users/user/hidevideo/Makefile:83-84 (test-webapp) vs Makefile:65-67 (spa)] `make test` runs a real `next build` that overwrites the export t

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `a0b684524a82826a9`
- **State when the workflow was stopped:** INTERRUPTED — did not return
- **Assistant turns:** 5
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-a0b684524a82826a9.jsonl`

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

Where: /Users/user/hidevideo/Makefile:83-84 (test-webapp) vs Makefile:65-67 (spa)
Claim: `make test` runs a real `next build` that overwrites the export the running edge serves and rewrites the edge's CSP include, but unlike `make spa` it never reloads nginx — so the live stack serves the new bundle under the previous build's script hashes and boots to a blank page.
Claimed failure: Stack up via `make dev`, edit anything under webapp/, run `make test` (or `make test-webapp`) as the docs invite. `npm run verify` = typecheck + `npm run build` = `next build && node scripts/emit-headers.mjs`, which deletes and recreates webapp/out (served live through the `./webapp:/srv/webapp:ro` bind mount) and rewrites deploy/local-edge/spa-headers.inc with the new inline-script sha256 list. nginx read that include once at startup, so it keeps enforcing the old hashes: every inline bootstrap in the freshly served HTML is now CSP-blocked and the SPA renders nothing but a console error. The Makefile's `spa` target (:67) exists precisely because a rebuild needs `nginx -s reload`, and test-webapp performs the same rebuild without it. The docs' note about this hazard (lines 224-228) only covers HIDEVIDEO_BUCKET_ORIGIN, which the target does set, and says nothing about the hashes — which change on any source edit, i.e. exactly when someone runs the tests.
````
