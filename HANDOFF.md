# Handoff — 2026-09-07

Session: https://claude.ai/code/session_013aV6Cuy4PAKwqLbak8KEoB

Branch `feat/deploy-tools`, in sync with `origin/feat/deploy-tools` at `162e4b1`.
PR #15 is open against `master` and **unmerged**. CI is green. Fly and Cloudflare
are both deployed and verified.

This file is scratch. Delete it once you have read it.

## What shipped this session

Four commits on top of `c43b284`:

| Commit | What |
| --- | --- |
| `60680b4` | `fix(ci)` — the gofmt failure that had CI red |
| `51c4925` | merge of `origin/feat/deploy-tools` (4 commits I was behind) |
| `59a8d2a` | `chore` — gitignore `.wrangler/` and `.claude/settings.local.json` |
| `162e4b1` | `fix(api)` — Supabase session-pooler routing; this is what unblocked the Fly deploy |

**The CI failure** was a stray `//` between the package doc comment and
`package dispatch` in `go/internal/dispatch/dispatch.go`. gofmt strips a blank
comment line there, so `gofmt -l .` listed the file and `go-tests` died at its
formatting gate before vet or the suite ran. Every other job had been passing.

**The Fly failure** (releases v7 and v8, 3 Sep) was database connectivity. The
stored secret is Supabase's canonical direct DSN, `db.<ref>.supabase.co`, which
resolves IPv6-only, and Fly's outbound path to it is unreliable for this app.
`162e4b1` rewrites that host to the Supavisor **session** pooler on 5432 and
qualifies the user as `postgres.<ref>`, driven by `HIDEVIDEO_SUPABASE_POOLER_HOST`
in `fly.toml`. It also stops `pgxpool.ParseConfig` from printing the database
password into startup logs on a malformed DSN.

## Deployment state

**Fly — `hidevideo-api`, release v9 complete.** First success since v6.
One machine in `gru`, 2/2 checks passing. `/health/ready` returns
`{"ready":true,"revision":"0011"}`, so the pooler routing works.

**Cloudflare — `hidevideo-edge`, version `65d01a41-217f-4c2d-9546-fbf753ab0977`,
routed at `hidevideo.pro/*`.** Built from committed HEAD in a throwaway git
worktree so the in-flight redesign stayed out of the bundle. `npm run verify`
passed: typecheck clean, 9 static routes, bundle secret scan cleared.

Verified live: `/` and `/upload/` 200; `/api/config-schema` 401 through the edge
but 403 direct at `hidevideo-api.fly.dev`; `/internal/*` 404. That 401-vs-403
split is the security design intact — the origin refuses anything lacking the
edge secret, so the WAF cannot be bypassed by name.

## Two deploy invocations that must not be retyped from memory

```sh
# Fly. A bare `fly deploy` from the root builds the PYTHON MONOLITH image and
# ships it as the control plane. It boots and passes health checks, because
# FastAPI serves /health/live too. The long comment at the top of fly.toml is
# the authority.
fly deploy ./go --config ../fly.toml --remote-only

# Cloudflare. Build first — [assets] uploads webapp/out as it is found, so a
# stale or empty directory deploys a stale or empty site silently.
# HIDEVIDEO_BUCKET_ORIGIN is not optional for a production build. Unset, it is
# not an error: emit-headers.mjs writes `connect-src 'self'` and the browser
# refuses every direct-to-R2 part PUT. docs/runbook-cloudflare.html is the
# authority; the value is Fly's R2_ENDPOINT_URL.
cd webapp && HIDEVIDEO_BUCKET_ORIGIN="https://d3bc586cacbb653ce326eec4c213ba02.r2.cloudflarestorage.com" npm run verify && cd ..
npx wrangler deploy --config deploy/cloudflare/wrangler.toml
```

## Open items

**1. The webapp redesign is uncommitted and was still being written.** Another
Claude session was running an Impeccable redesign throughout this session and
was still adding files at the end (`layout.tsx` joined while the Fly deploy ran).
15 paths are dirty — `webapp/src/app/{admin,desktop/authorize,globals.css,job,
layout,login,upload}`, `components/{AppShell,ConfigForm}`, `e2e/modules.spec.ts`,
plus untracked `.github/hooks/`, `.impeccable/`, `DESIGN.md`, `PRODUCT.md`,
`webapp/e2e/_shots.spec.ts`.

Nothing of it is committed, and **the live site serves the pre-redesign UI.**
When that session finishes: commit it, let CI verify, then `wrangler deploy`
again. Fly does not need redeploying for a webapp change.

**2. No migration ran.** Alembic only runs on the `deploy.yml` tag path, not on
a local `fly deploy`. The app accepts revision 0011 and nothing is pending — but
if a migration is added, a local deploy will not apply it.

**3. The sanctioned release path has never been used.** `deploy.yml` deploys
only from an annotated, GitHub-verified-signed `deploy-*` tag whose commit is an
ancestor of `master`. No such tag has ever existed; v1–v9 were all manual
`fly deploy` from the laptop. Using it needs PR #15 merged and a tag signed with
the user's key — and it also deploys the six Runpod workers, which a local
`fly deploy` does not touch.

**4. `docs/deployment.md` is stale.** It still opens with "Nothing here has been
run. No account, no app, no deployment exists for this repository yet." That is
wrong by nine Fly releases and a live Cloudflare Worker. I offered to fix it and
the user cleared context before answering — so it is still unfixed, and still
the first thing a newcomer reads.
