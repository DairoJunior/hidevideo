# Handoff — deploy-research

**Current, citable facts about the four deployment targets, so the deploy guide is not written from memory**

- **Status:** COMPLETED — 5/5 agents, 0 errors
- **Workflow run id:** `wf_cf827926-25f`
- **Agent calls:** 5
- **Script:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/workflows/scripts/hidevideo-deploy-research-wf_cf827926-25f.js`

Resume the whole group with:

```
Workflow({scriptPath: "/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/workflows/scripts/hidevideo-deploy-research-wf_cf827926-25f.js", resumeFromRunId: "wf_cf827926-25f"})
```

Agents whose prompt is unchanged replay from cache, so a resume re-runs only what
did not finish.

- **Transcripts:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_cf827926-25f`

## Agents in this group

| File | Task | State | Files |
|---|---|---|---|
| [`01-target-fly-io-hosting-the-go-control-plane.md`](01-target-fly-io-hosting-the-go-control-plane.md) | TARGET: Fly.io, hosting the Go control plane. | completed | 2 |
| [`02-target-the-data-tier-supabase-postgres-and-cloudflare-r2.md`](02-target-the-data-tier-supabase-postgres-and-cloudflare-r2.md) | TARGET: the data tier - Supabase Postgres and Cloudflare R2 - as reached from Fly and fr | completed | 3 |
| [`03-target-cloudflare-serving-the-static-spa-at-the-root-and.md`](03-target-cloudflare-serving-the-static-spa-at-the-root-and.md) | TARGET: Cloudflare, serving the static SPA at the root and proxying /api and /ws to the  | completed | 0 |
| [`04-target-beam-beam-cloud-hosting-the-gpu-workers.md`](04-target-beam-beam-cloud-hosting-the-gpu-workers.md) | TARGET: Beam (beam.cloud), hosting the GPU workers. | completed | 0 |
| [`05-the-completeness-critic-for-a-deployment-research-pass.md`](05-the-completeness-critic-for-a-deployment-research-pass.md) | the completeness critic for a deployment research pass | completed | 0 |

## How to pick this up

Every agent file carries the verbatim prompt it was given, so a single piece of work can
be handed to a fresh agent without reconstructing the ask. To resume the group, use the
command above.
