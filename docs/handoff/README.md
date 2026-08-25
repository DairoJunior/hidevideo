# Workflow handoffs

Five multi-agent workflows were dispatched against this repository. Four were
stopped mid-flight on request; one had already completed. Everything each agent
did, returned, and was asked to do is written out here, so the work can be picked
up without replaying the session.

One directory per group of agents. Inside each: a `GROUP.md`, and one file per
agent carrying that agent's verbatim prompt, the files it wrote, the verification
it actually ran, and what it returned.

## Read these first

| File | Why |
|---|---|
| [`STATE.md`](STATE.md) | Where the work actually stands, measured against the tree rather than taken from the agents' reports. Start here. |
| [`BLOCKERS.md`](BLOCKERS.md) | **Eleven code-level blockers**, each verified against this repository's source or the vendor's shipped SDK rather than taken from a report. Five of them mean the Beam workers could never have started at all. This is the most valuable output of the whole session. |
| [`deploy-research/DIGEST.txt`](deploy-research/DIGEST.txt) | 159 KB of source-cited deployment facts for Fly, Beam, Cloudflare and Supabase + R2, verified against current vendor documentation on 2026-08-25, plus a critic's gap analysis and a first-deploy ordering. Would otherwise have been lost in a temp directory. |

## The groups

| Group | What it was for | Status | Agent calls |
|---|---|---|---|
| [`deploy-research/`](deploy-research/GROUP.md) | Citable facts about the four deployment targets | **Completed** — 5/5 agents, 0 errors | 5 |
| [`go-completion/`](go-completion/GROUP.md) | Billing in shadow mode, worker-readiness reporting, trusted forwarded IP | Stopped mid-review; implementation landed and green | 4 |
| [`spa-completion/`](spa-completion/GROUP.md) | Batch upload, estimate screen, legacy fallback + service-worker kill-switch, Playwright | Stopped mid-review; Playwright never written | 4 |
| [`local-dev/`](local-dev/GROUP.md) | One command for the whole local stack, plus a worker so jobs finish without Beam | Stopped mid-verify; implementation landed | 28 |
| [`deploy-config/`](deploy-config/GROUP.md) | fly.toml, Beam, Cloudflare, secrets, ordering, deploy CI | Stopped almost immediately — **not done** | 2 |

`local-dev` has 28 agent files because its verification phase fans out: each
finding gets its own agent trying to refute it. Most of those files are short.

## How to pick a piece back up

Every agent file is self-contained: hand it to a fresh agent and the prompt tells
it everything the original was told, including the house style and the file
restrictions that kept four workflows from colliding.

To resume a whole group, each `GROUP.md` carries a `Workflow({scriptPath, resumeFromRunId})`
command. Agents whose prompt is unchanged replay from cache, so a resume re-runs
only what did not finish — it does not redo the work that landed.

[`extract_handoff.py`](extract_handoff.py) is the script that generated all of
this, kept so the same thing can be done again after another run. Two things it
has to get right, and did not on the first attempt: these agents write files
through Bash heredocs rather than the Write tool, so parsing only edit-tool calls
reported "0 files touched" for agents that had written twelve; and a retried agent
shares the original's journal cache key, so listing both made every retry look
like abandoned work.
