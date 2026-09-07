# make the six Beam deployments deployable by someone who has never done it

- **Group:** `deploy-config` (workflow run `wf_5ac2457d-e04`)
- **Agent id:** `a841a80f29861c2e7`
- **State when the workflow was stopped:** INTERRUPTED — did not return
- **Assistant turns:** 116
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_5ac2457d-e04/agent-a841a80f29861c2e7.jsonl`
- **Superseded attempts** (same task, retried): `adcd8f32cbd65c2a8`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## What it returned

_Nothing — interrupted before returning. Its work is whatever is in the files above plus its transcript._

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
You are working in /Users/user/hidevideo, on branch feat/deploy-tools.

RESEARCH ALREADY DONE - READ IT FIRST: /private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/deploy-research-digest.txt
It holds verified, source-cited facts about Beam, Cloudflare and the Supabase + R2 data tier,
gathered today against current documentation, plus the gotchas that bite this specific
architecture. Grep it for what you need. Prefer it over your own recollection: several of these
platforms changed in ways that contradict older training data, and the digest says so
explicitly where that is the case. Where the digest marks something UNVERIFIED, either verify
it yourself (call ToolSearch with query "select:WebSearch,WebFetch" to load the web tools) or
write it down as unverified. Never invent a CLI flag or a config key - a confidently wrong one
in a deployment guide costs someone an afternoon.

THE HOUSE STYLE IS NOT OPTIONAL. Prose explains WHY, naming the alternative rejected and the
failure it would have caused. Study go/README.md and deploy/local-edge/README.md and write like
them. Configuration files carry comments in the same voice - a deployment config that says what
a key does and not why it has that value is the kind nobody dares change later.

HARD CONSTRAINTS - three other workflows are editing this repository right now:
- Do NOT git commit, git add, or git stash.
- FORBIDDEN to edit: everything under go/, webapp/, engine/, backend/, deploy/local-edge/,
  scripts/ (all of it), .claude/, plus compose.local.yml, compose.next-local.yml,
  compose.dev.yml, docker-compose.yml, Makefile, and .github/workflows/ci.yml and
  .github/workflows/claude-tiered-review.yml.
- You MAY create: fly.toml at the root; anything under deploy/fly/, deploy/beam/,
  deploy/cloudflare/; docs/deployment.md and other new files under docs/; new files under
  tests/; and .github/workflows/deploy.yml.
- If a change is needed in a forbidden path, describe it exactly in your report instead.
- Never claim you verified something you did not. You cannot deploy anything from here - there
  are no accounts and no credentials - so "verified" means the file parses, the schema matches
  the documentation you cited, or the script's dry-run path runs. Say which.

THE SYSTEM BEING DEPLOYED. Read these before planning:
  go/README.md                        - the control plane: every route, every environment
                                        variable, and what is still FastAPI's
  docs/architecture/queue-contract.md  - the frozen contract between the control plane and the
                                        workers, including who holds which credential
  docs/plans/rebuild-spa-go-beam.md    - the plan and its progress log. Search it for "nothing
                                        is deployed", which is the gap you are closing.
  go/Dockerfile                        - how the control plane is built today
  engine/beam_app.py                   - the six task-queue deployments, their images, volumes,
                                        autoscalers and timeouts
  webapp/next.config.ts, webapp/scripts/emit-headers.mjs, webapp/scripts/check-bundle.mjs
                                       - the static export, the generated headers including a
                                         strict CSP with script hashes, and the secret gate
  .env.example                         - every variable, with Portuguese comments
  engine/environment_policy.py         - the fail-closed isolation checks
  backend/persistence/database.py, go/internal/config/config.go - BOTH gate on Alembic
                                        revision 0011 and refuse to serve traffic on a
                                        revision they do not agree with. That fact drives the
                                        deploy order.

Four facts that constrain everything:
1. The control plane holds a SESSION-level Postgres advisory lock on one acquired connection
   for the duration of a reconciler sweep, and a TRANSACTION-scoped one at job admission. The
   digest explains which Supabase pooler modes break which. Getting this wrong is a silent
   correctness bug, not an error.
2. The workers hold NO database credentials, deliberately. Do not give them any.
3. The SPA must be served from the SAME public origin as the API and the WebSocket, because the
   session cookie is SameSite=Strict. A second origin breaks sign-in.
4. Both stacks fail closed on the schema revision, so migrations run BEFORE any rollout that
   reads them - and a rollback across a migration is not just a redeploy.


TASK: make the six Beam deployments deployable by someone who has never done it.

The digest at /private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/deploy-research-digest.txt has verified Beam facts - the decorator parameters that are current and
the ones that are not, the deploy commands, how a deployment gets a stable invoke URL and what
happens to that URL on redeploy, the HTTP invocation shape, volumes, images, GPU strings and
per-second pricing, cold starts, and the limits. Read the Beam section of it carefully and
CHECK engine/beam_app.py against it: if the code uses a parameter that has been renamed or
removed, that is a finding, and it belongs in changes_needed_elsewhere because engine/ is
forbidden to you.

Write:
1. deploy/beam/README.md - the runbook. Creating the account and the token, creating the three
   model volumes, getting roughly 2 GB of weights into them (from a laptop and from CI), then
   deploying each of the six task queues and collecting their invoke URLs into the six
   HIDEVIDEO_BEAM_URL_ variables the Go control plane reads. Be concrete about the order: the
   readiness gate in on_start refuses to serve until its weight subset is present, so a
   deployment whose volume is empty comes up and stays unready, which looks exactly like a
   broken deployment.
2. deploy/beam/deploy.sh - one script that deploys all six and prints the URLs in a form that
   can be pasted into Fly secrets. It must be safe to re-run. Have it fail loudly if the token
   is unset rather than deploying nothing and exiting zero.
3. deploy/beam/sync_weights.py - or a documented use of the script that already exists. Read
   packaging/stage_offline_resources.py and scripts/seed_local_models.py FIRST: one of them
   already downloads the 14 manifest entries and verifies their SHA-256. Do not write a second
   downloader; wire up the one that exists, and say which you used.
4. A cost note in the README with real numbers from the digest: what idle costs, what one job of
   each module costs, and the two levers that matter most.

Also state plainly in the README which of the six deployments a small install can skip, and what
stops working when it does. Not everyone needs the whisper pool on day one.
````
