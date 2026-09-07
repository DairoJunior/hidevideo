# Review the new local stack in /Users/user/hidevideo against the fail-closed isolation policy

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `aea4ebf406deb71c4`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 69
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-aea4ebf406deb71c4.jsonl`
- **Superseded attempts** (same task, retried): `ab4b67ab74c8318fa`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## What it returned

```json
{
  "findings": [
    {
      "where": "compose.local-worker.yml:16 (with scripts/local_worker.py:281-292 and :1051)",
      "claim": "HIDEVIDEO_API_BASE_URL is the only URL in the new stack that a host environment variable can supply, and it is the one URL the fail-closed policy does not check \u2014 so the shared internal token can be sent to a non-local target from a stack that passes every isolation check.",
      "failure": "`\"HIDEVIDEO_API_BASE_URL\": \"${HIDEVIDEO_API_BASE_URL:-http://hv-go-api:8080}\"` takes its value from the shell, and Docker Compose gives the shell precedence over `--env-file .env.local`. docs/local-worker.md:39 tells the reader to `export HIDEVIDEO_INTERNAL_API_TOKEN=...` and \"use the same shell for both containers\" \u2014 so the override happens in exactly the shell the docs put you in. `validate_environment` (engine/environment_policy.py:49-81) checks DATABASE_URL, MIGRATION_DATABASE_URL, R2_ENDPOINT_URL, PUBLIC_BASE_URL, both allow-lists, R2_BUCKET, AUTH_COOKIE_SECURE and the three flags \u2014 it never looks at HIDEVIDEO_API_BASE_URL. `build_worker` (scripts/local_worker.py:1051) only checks it is non-empty. With `HIDEVIDEO_API_BASE_URL=https://hidevideo.pro` exported, the worker boots, passes the whole local guard, and `ControlPlane._post` (:281-292) POSTs every verdict to that host with header `Authorization: Bearer <HIDEVIDEO_INTERNAL_API_TOKEN>`, carrying real upload ids, job ids, owner ids and object keys. compose.dev.yml:332 pins the value literally, so `make dev` is unaffected; the overlay used against compose.local.yml is not.",
      "severity": "medium"
    },
    {
      "where": "scripts/local_worker.py:685 (_object_store), reached from run_validation:713 / run_job:800 / run_media:886",
      "claim": "The environment gate covers the database credential but not the bucket credential, contradicting the placement argument the module docstring makes for it.",
      "failure": "The docstring (:80-87) argues the gate belongs in `WorkQueue.__init__` rather than `main` because \"a gate in `main` is a gate an importer can walk around\", and calls WorkQueue \"the only thing here that holds a connection string\". It is not the only thing that holds a credential: `_object_store()` calls `ObjectStore.from_environment()` \u2192 `get_r2_settings()` (engine/config.py:49-67), which reads R2_ENDPOINT_URL / R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY and only checks they are non-empty \u2014 no isolation check anywhere on that path. `run_validation`, `run_job` and `run_media` all build the store lazily when `store=None`, none of them calls `require_local_environment`, and `run_validation` calls `store.delete(work.object_key)` on the rejection branch (:724). So `from scripts.local_worker import run_validation` in a deployed process, called with a hand-built ValidationWork and ControlPlane, reaches and deletes from whatever bucket the environment names \u2014 the exact walk-around the docstring says the constructor placement prevents. Not reachable through the process entry point, which is gated twice.",
      "severity": "low"
    },
    {
      "where": "compose.dev.yml:276-279 (and the same claim repeated at tests/test_dev_compose_contract.py:103-105)",
      "claim": "The stated reason for publishing a fourth host port is false: /internal/* is routed through the edge.",
      "failure": "The comment justifying `ports: [\"127.0.0.1:8090:8080\"]` reads \"Published because `/internal/*` is deliberately not routed through the edge \u2014 in production Beam reaches the Fly app directly \u2014 so posting a worker verdict by hand needs an address that is not the SPA's.\" deploy/local-edge/nginx.conf:124 contains `location /internal/ { proxy_pass http://go_control_plane; ... }` on the `listen 8080` server, and its own comment says the opposite: \"routed here so a local worker simulation has one address to talk to.\" A reader auditing which surfaces are reachable from the host trusts the compose comment and concludes /internal/ is only on 8090, when it is on 8080 as well. No actual exposure \u2014 both ports are loopback-bound \u2014 but the boundary the file asserts does not exist.",
      "severity": "low"
    }
  ]
}
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
Review the new local stack in /Users/user/hidevideo against the fail-closed isolation policy.
Read engine/environment_policy.py, backend/persistence/settings.py and
tests/test_local_compose_contract.py first, then the new compose.dev.yml, Makefile/scripts and
scripts/local_worker.py. Find: any place the new stack sets a flag the local environment
forbids; any place it weakens or bypasses a check instead of respecting it; any credential
that could reach a non-local target; a published port that exposes something that should stay
on the loopback; a database URL or bucket that could be pointed at production by an
environment variable already set on the developer's machine. Also check the local worker
genuinely cannot run outside a local environment.

Report only what you can point at. An empty list is a valid answer. Do not report style
preferences or missing features.
````
