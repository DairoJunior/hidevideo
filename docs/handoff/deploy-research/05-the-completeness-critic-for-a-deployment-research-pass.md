# the completeness critic for a deployment research pass

- **Group:** `deploy-research` (workflow run `wf_cf827926-25f`)
- **Agent id:** `ad6ce278854aec335`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 37
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_cf827926-25f/agent-ad6ce278854aec335.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## What it returned

```json
{
  "gaps": [
    "MIGRATIONS ARE ENTIRELY UNADDRESSED, and this repo makes them a hard gate. go/internal/config/config.go:45 pins `const ExpectedRevision = \"0011\"`; go/internal/db/db.go:102 compares the live alembic_version to it and returns `ReasonMigrationPending`; go/internal/httpapi/maintenance.go:15 exempts only /health/live and /health/ready, so EVERY other route 503s until the schema is exactly 0011. Four researchers produced one sentence on this: `[deploy] release_command = './migrate'  # if you need one`. There is no ./migrate. Migrations are Alembic (alembic.ini -> backend/persistence/migrations) in the Python image; go/Dockerfile is distroless/static with no Python, so a Fly release_command cannot run them from the Go image at all.",
    "ROLLBACK WITH A MOVED SCHEMA IS A DEADLOCK NOBODY MENTIONS. The revision check is exact equality, not >=. So you cannot expand-migrate-contract: migrating to 0012 makes every currently-running 0011 binary report not-ready and 503 all traffic, and deploying an 0012 binary before the migration does the same in reverse. With a health check on /health/ready, Fly will fail/roll back the deploy in both directions. `fly releases rollback` restores the old image but nothing downgrades the schema. The guide needs an explicit lockstep window (or a change to a >= comparison) plus a documented `alembic downgrade` step.",
    "THE BEAM WORKER CALLBACKS DO NOT MATCH THE WORKER ROUTE LIST. engine/beam_app.py posts to `/internal/jobs/{id}/progress|complete|fail`, `/internal/uploads/{id}/validated|rejected`, `/internal/media-tasks/{id}/complete|fail`, `/internal/workers/{id}/models`. The Cloudflare recommendation is `run_worker_first: [\"/api/*\", \"/ws/*\"]`. If HIDEVIDEO_API_BASE_URL points at the public hostname, every callback is served by the static asset layer (404/redirect) and never reaches Go. Progress is best-effort (`pass`), and the completion/validation callbacks are the ones that move a job out of processing \u2014 so jobs silently hang until the reconciler expires them. `/health/*` is outside the list too. Nobody enumerated the Go route table against the proxy config.",
    "THE SUPABASE CA IS NOT IN THE GO IMAGE. Researcher 4 correctly proved verify-full needs prod-ca-2021.crt, and that go/internal/config demands a non-empty PGSSLROOTCERT \u2014 but go/Dockerfile contains no COPY of any certificate, and distroless carries only public roots. As written, the first `fly deploy` produces a binary that cannot connect to Postgres. Nobody wrote the two lines (COPY the cert, set PGSSLROOTCERT to its guest path) or said where the cert file lives in the repo/build context.",
    "THE FLY BUILD CONTEXT ADVICE IS WRONG FOR THIS REPO. Researcher 1 says: repo-root fly.toml, `[build] dockerfile = \"go/Dockerfile\"`, deploy from the repo root. There is no repo-root go.mod (only go/go.mod), and go/Dockerfile does `COPY go.mod go.sum ./`, `COPY cmd/`, `COPY internal/` \u2014 all relative to the context root. That build fails immediately. The correct invocation is `fly deploy ./go --config ../fly.toml` (or move the Dockerfile's COPY paths). Consequence nobody drew: with context = ./go, .dockerignore at the repo root no longer applies (so the node_modules warning is moot) AND the Next.js export is not in the context at all, which independently kills researcher 1's embed.FS suggestion.",
    "NO SECRET-OWNERSHIP MATRIX. This system has four secret holders and several values that must be byte-identical across two of them. HIDEVIDEO_INTERNAL_API_TOKEN must match between Fly secrets and `beam secret create`. HIDEVIDEO_BEAM_TOKEN lives only on Fly. R2 credentials exist in three places (Fly secrets for presigning, Beam secrets for worker reads/writes, and the R2 S3 hostname baked into the CSP at Next build time). PGSSLROOTCERT is a file path, not a secret value. Nobody produced the table, and nobody noted that `fly secrets set` restarts every Machine (dropping SSE/WS) so the initial load should be `fly secrets import --stage`.",
    "CIRCULAR DEPENDENCY BETWEEN THE GO CONFIG AND THE BEAM DEPLOY. Go needs six HIDEVIDEO_BEAM_URL_* values that only exist after `beam deploy --json`; the Beam workers need HIDEVIDEO_API_BASE_URL, which only exists after the hostname is chosen. Resolvable (pick the public hostname first, capture invoke URLs before the Fly deploy) but nobody stated the order, and there are six URLs to get right with no validation in Go until a job is dispatched.",
    "THE CSP IS A BUILD-TIME ARTIFACT WITH AN EXTERNAL INPUT. webapp/scripts/emit-headers.mjs:71 reads `process.env.HIDEVIDEO_BUCKET_ORIGIN` to build connect-src/img-src/media-src. So the Cloudflare CI build needs the R2 account-id host as an environment variable, and getting it wrong or unset produces a successful deploy whose only symptom is browser CSP violations on upload/playback. No researcher mentioned that the CI build needs this, or that the value must be the `<ACCOUNT_ID>.r2.cloudflarestorage.com` S3 host (because presigned URLs only validate there) rather than R2_PUBLIC_ENDPOINT_URL.",
    "THE ORIGIN CHECK BREAKS TWO PLACES, NOT ONE. Researcher 3 flagged the WebSocket (go/internal/httpapi/progress_stream.go:259, gorilla's default CheckOrigin). The same failure hits go/internal/httpapi/admin.go:83 `return parsed.Host == r.Host`, which gates every admin mutation, and it explicitly refuses a missing Origin. Both need the same HIDEVIDEO_ALLOWED_ORIGIN fix, and Cloudflare docs confirm the Worker cannot paper over it (see verified_now).",
    "THE 'BLOCK *.fly.dev' MITIGATION CONFLICTS WITH TWO REAL CALLERS. Researcher 3 recommends a Worker-injected shared-secret header that Go rejects when absent. That would break the Beam callbacks (which reach Go directly, not through Cloudflare) and `POST /api/billing/hubla/webhook` (a third-party webhook). The guide needs a per-path policy: bearer-token auth on /internal/*, signature verification on the webhook, edge secret only on browser paths.",
    "FLY HEALTH CHECK PATH IS NEVER GIVEN. Researcher 1 covered redirect and header gotchas but never said the path. Go serves nothing at `/`, so a check left at the default 404s forever and the first deploy never goes green. It must be /health/live for liveness; /health/ready is a schema/DB gate and will hold the deploy until migrations land \u2014 a deliberate choice the guide must make explicitly, with a grace_period long enough for pool warmup.",
    "NO END-TO-END VERIFICATION RECIPE. Nobody wrote the first-run smoke path: login sets the SameSite=Strict cookie on the final hostname -> POST /api/multipart/start -> browser PUT to the presigned R2 URL (needs CORS with PUT + ExposeHeaders ETag) -> validate_upload fires -> callback lands on /internal/uploads/{id}/validated -> POST /api/process -> Beam enqueue returns task_id -> SSE on /api/progress/{id}/events -> result readable. Each hop has a distinct silent failure mode already listed above; without an ordered checklist the operator cannot tell which one they hit.",
    "THE DESKTOP CLIENT IS A FOURTH DEPLOY SURFACE THAT NOBODY COVERED. There is a desktop/ tree, a pairing flow, and /api/desktop/token|challenge|authorize|refresh|sessions routes (the two most recent commits are about exactly this). Where does the packaged app point, how does it get the production hostname, and does the SameSite=Strict/Origin story hold for a non-browser client? Unasked.",
    "BEAM on_start MODULE PATH DEPENDS ON THE CI WORKING DIRECTORY. I confirmed the SDK does `os.path.relpath(module.__file__, start=os.getcwd()).replace('/', '.')`. So `beam deploy engine/beam_app.py:process_cuda` from the repo root serializes `engine.beam_app:on_start_cpu` and requires `engine` to be importable inside the container; deploying after a `cd engine` serializes `beam_app:...`. Nobody specified the deploy cwd, which silently decides whether on_start resolves.",
    "OPERATIONAL BLIND SPOTS: no log drain or alerting plan anywhere (Fly has no billing alerts, Beam task failures are visible only in its dashboard, and a crash-looping Beam container is invisible to the Go app), no plan for who applies deploy/r2-cores-production.json in CI, and no statement of which Supabase region the existing project is in \u2014 which is the input that decides gru vs iad and therefore ~62% of the Fly bill.",
    "FACTS THAT READ AS REMEMBERED RATHER THAN CITED (each self-flagged or unsourced, and each is load-bearing somewhere): Cloudflare Pro at $20/mo; the '2048 concurrent connections per edge per app' cap (a 2023 forum post, never documented); Fly's autostop '5 to 10 minutes' window; the Cloudflare WebSocket idle timeout (exists, value unpublished); Supavisor's default pool size (the connection-budget arithmetic depends on it); Beam's '~2-3s cold start' (their own marketing, on their own workloads, not a multi-GB torch image); R2 temporary-credential ttlSeconds bounds; and the pinned wheel versions in the CUDA image that 'timed out rather than 404'd'."
  ],
  "contradictions": [
    "ARCHITECTURE FORK, unresolved and mutually exclusive. Researcher 1: 'Embed the export in the Go binary (embed.FS) and serve it from your own handler. That also gives you the same-origin /api and /ws for free.' Researcher 3's entire target: a Cloudflare Worker serving the export at / and proxying /api and /ws to Fly. These are different systems \u2014 they differ in where the CSP comes from (_headers vs Go's withSecurityHeaders), whether Fly needs fly certs plus a proxied DNS record, whether the Host/Origin bug exists at all, whether the Next export is even in the Fly build context (it is not), and who pays for HTML egress out of gru at $0.04/GB. Following both is impossible; the guide must choose in its first paragraph.",
    "kill_signal default. I re-read both pages today. fly.io/docs/reference/configuration/ still says verbatim 'When shutting down a Fly Machine, Fly.io sends a SIGINT signal to the running process by default'; fly.io/docs/blueprints/long-running-tasks/ gives a defaults table row 'kill_signal | SIGTERM | n/a'. Both live, genuinely contradictory. Researcher 1 self-flagged it and the mitigation (NotifyContext on both signals plus an explicit kill_signal) is correct.",
    "Beam @task_queue(secrets=[...]). Researcher 2 verified the parameter in TaskQueue.__init__; researcher 4 lists it as unverified. Researcher 2 is right, and it matters because 'no secrets= on any decorator' is one of researcher 2's four BLOCKERs \u2014 researcher 4's doubt would let a reader dismiss it.",
    "Beam CLI auth form. Researcher 2 offers both 'beam configure default --token' (the official CI page) and 'beam config create default --token' (CLI reference) without deciding. I fetched the SDK's cli/config.py: the click group is 'config' with subcommands list/delete/create/select/export, and no 'configure' command or alias exists. The CI doc is stale; use 'beam config create default --token'.",
    "Beam free allowance. Researcher 2: 'Developer $0/mo, 30 CPU / 5 GPU concurrent containers.' Researcher 4: '$30 free credit per month.' Those are different mechanisms (a concurrency cap vs a credit) and the cost section needs one story, especially since researcher 2 shows the repo's autoscalers already oversubscribing the 5-GPU cap.",
    "Beam defaults, docs vs code: timeout 180s (docs) vs 3600s (SDK \u2014 I confirmed 'timeout: int = 3600' in RunnerAbstraction.__init__); queued-task expiry '20 minutes' (docs) vs 7200s (dispatch.go). Researcher 2 flagged both; the guide must state which it is asserting and why, because the TTL choice decides whether a 100-task cuda backlog silently EXPIREs.",
    "Researcher 4 contradicts itself on the advisory-lock failure mode. The gotcha states as fact that instance B's pg_try_advisory_lock 'returns TRUE' on a leaked backend so 'two or more reconcilers sweep concurrently'; the unverified list then admits this is reasoning from Postgres re-entrancy, not documented Supavisor behaviour, and untested. The conclusion (never use :6543 for DATABASE_URL) is right either way, but the guide should not print the mechanism as verified.",
    "Fly egress rate on the Supabase leg. Researcher 1 establishes gru is in the South America group at $0.04/GB; researcher 4's cost section prices the Fly->Supabase leg at '$0.02/GB in NA/EU'. If the app runs in gru, that line is understated 2x.",
    "Fly [[statics]] / static hosting: researcher 1 asserts statics cannot set headers and cannot serve index.html at the root, which is correct \u2014 but then treats 'serve the SPA from Fly' as the fallback, while researcher 3 shows the same-origin requirement is satisfied more cheaply at the edge where asset requests are free and unlimited. Only one of these two cost models can appear in the guide."
  ],
  "first_deploy_order": [
    "0. Read the existing Supabase project's region first. It decides Fly's primary_region (gru is only correct if the project is sa-east-1), the pooler hostname aws-N-<region>.pooler.supabase.com, and ~62% of the Fly compute bill. Everything downstream embeds this choice.",
    "1. Decide DATABASE_URL host before building any image: session pooler on :5432 (IPv4, keeps session-level advisory locks working) or the direct db.<ref>.supabase.co host plus the $4/mo IPv4 add-on. Never :6543 \u2014 go/internal/jobs/lease.go holds a session-level pg_try_advisory_lock across pool.Acquire and transaction pooling would break it silently. This precedes the image build because sslmode=verify-full checks the hostname against the leaf SAN, which differs between the two hosts.",
    "2. Add the Supabase root CA to go/Dockerfile (COPY prod-ca-2021.crt, pin its SHA-256 in CI) and set PGSSLROOTCERT to that guest path. Must precede the first deploy: the config layer refuses to start without it and distroless carries only public roots, so the binary as shipped today cannot reach Postgres at all.",
    "3. Run Alembic to exactly revision 0011 from the Python image (or a CI step) using MIGRATION_DATABASE_URL on session/direct mode. This must precede the Go rollout, not accompany it: db.Open compares alembic_version to config.ExpectedRevision == \"0011\" and the maintenance gate 503s every non-health route until they match, so a Fly health check on /health/ready would fail the very first deploy. It cannot be a Fly release_command \u2014 the Go image has no Python.",
    "4. Create the R2 bucket, apply CORS (GET, HEAD and PUT, with ExposeHeaders ETag or the browser cannot read the ETags that CompleteMultipartUpload needs), and set the lifecycle rule as a backstop only \u2014 day-granularity cannot express 24-hour retention, so the reconciler stays the enforcer. Before the first upload test, because a valid presigned PUT still fails in a browser without CORS.",
    "5. Create the Beam secrets (R2_* plus HIDEVIDEO_INTERNAL_API_TOKEN and HIDEVIDEO_API_BASE_URL, pointing at the hostname chosen in step 0) and `beam cp` the model weights into the volume, then verify with `beam ls` and wait past the documented 60s propagation window. Before deploying the queues: on_start's readiness gate raises on missing artifacts, and a raising on_start crash-loops the container rather than failing one task.",
    "6. Fix the code-level blockers before deploying the queues, because they are not configuration: three module-level on_start functions instead of the _on_start(pool) closures, boto3 added to all three images, ffmpeg via .add_commands(), secrets= and env= on all six decorators, a distinct name= per queue (or three cpu queues collide onto one deployment), and GPU max_containers summed to the plan's concurrency cap.",
    "7. Deploy the six queues one at a time with `beam deploy engine/beam_app.py:<fn> --name <stable-name> --json` from a fixed working directory (the cwd determines the serialized on_start module path), and capture the un-versioned invoke_url root for each. Precedes the Fly deploy because the six HIDEVIDEO_BEAM_URL_* values are Go configuration and nothing in Go validates them until a job is dispatched.",
    "8. Load Fly secrets with `fly secrets import --stage` (not set: set restarts every Machine and drops live SSE/WS), then `fly deploy ./go --config ../fly.toml --ha=false`. Deploy from ./go, not the repo root \u2014 there is no root go.mod and go/Dockerfile's COPY paths are context-relative. Health check path /health/live; auto_stop_machines = \"off\" because the reconciler is invisible to the proxy.",
    "9. Fix the Origin handling (progress_stream.go's default CheckOrigin and admin.go's parsed.Host == r.Host) before putting an edge in front, then build the webapp with HIDEVIDEO_BUCKET_ORIGIN set to the R2 S3 host so the CSP hashes and connect-src are right, and deploy the Worker with run_worker_first covering /api/*, /ws/* AND /internal/* (or keep the callbacks off the public hostname entirely).",
    "10. Set HIDEVIDEO_API_BASE_URL to whichever hostname /internal/* is actually reachable on, then run one real job end to end and watch for the callback landing \u2014 a job that reaches COMPLETE on Beam but stays 'processing' in Postgres is the signature of a swallowed /internal/ POST.",
    "11. Attach the custom domain last and re-verify login on the final hostname: the session cookie is SameSite=Strict, so an auth flow proven on *.workers.dev or *.fly.dev proves nothing about production."
  ],
  "most_likely_stuck": "\"The first deploy never goes green and the reason is a five-character constant nobody in the research mentioned. go/internal/config/config.go:45 pins `const ExpectedRevision = \\\"0011\\\"`; go/internal/db/db.go:102 compares the live alembic_version against it with exact equality; go/internal/httpapi/maintenance.go:15 exempts only /health/live and /health/ready, so until the Supabase schema is exactly 0011 every other route answers 503 with a friendly maintenance message. The guide's entire coverage of this is `[deploy] release_command = './migrate'  # if you need one`. There is no ./migrate; migrations are Alembic under backend/persistence/migrations, and go/Dockerfile is distroless with no Python, so the release_command pattern the guide recommends cannot run them. So the operator either (a) skips migrations, sees a running Machine, a passing /health/live, and a site where every API call returns 503, and starts debugging the Cloudflare proxy and the SameSite cookie \u2014 the wrong two layers \u2014 or (b) puts /health/ready in the health check, watches the deploy fail smoke checks with no useful message, and has no path to migrating because the only image that can run Alembic is a different Dockerfile with a different DATABASE_URL, its own Supabase CA problem, and its own IPv4-vs-pooler decision. The same equality pin then bites again on the second deploy, because moving to 0012 makes the running 0011 fleet unready and there is no rollback story for a schema that moved. Runner-up, and the one that hurts longer because it fails silently after everything looks deployed: the Beam workers post to /internal/*, which the recommended run_worker_first: [\\\"/api/*\\\", \\\"/ws/*\\\"] does not proxy \u2014 jobs finish on the GPU and stay 'processing' forever.\"",
  "verified_now": [
    "Cloudflare Workers CANNOT fix the Origin problem at the edge, so it must be fixed in the Go code. https://developers.cloudflare.com/workers/runtime-apis/request/ states verbatim: 'for security reasons, it is not possible to set the Host header to specify a host outside of your zone unless the request is actually being sent to that host', and resolveOverride 'will only take effect if both the URL host and the host specified by resolveOverride are within your zone. If either specifies a host from a different zone / domain, then the option will be ignored'. fly.dev is a different zone. I then confirmed the two Go call sites in this repo: /Users/user/hidevideo/go/internal/httpapi/progress_stream.go:259 deliberately keeps gorilla's default CheckOrigin, and /Users/user/hidevideo/go/internal/httpapi/admin.go:83 does `return parsed.Host == r.Host` for every admin mutation. Researcher 3 flagged only the WebSocket; both break, and neither is fixable from the Worker.",
    "The /internal/* callback gap is real, and I enumerated it rather than inferring it. Every route registered in /Users/user/hidevideo/go/internal/httpapi/*.go: 8 routes sit outside /api and /ws \u2014 POST /internal/jobs/{id}/progress|complete|fail, POST /internal/uploads/{id}/validated|rejected, POST /internal/media-tasks/{id}/complete|fail, POST /internal/workers/{worker_id}/models \u2014 plus GET /health/live and GET /health/ready. /Users/user/hidevideo/engine/beam_app.py posts to exactly those /internal/ paths. run_worker_first: [\"/api/*\", \"/ws/*\"] routes them to the static asset layer.",
    "The Fly build-context recipe fails on this repo. There is no /Users/user/hidevideo/go.mod (only /Users/user/hidevideo/go/go.mod), and /Users/user/hidevideo/go/Dockerfile does `COPY go.mod go.sum ./`, `COPY cmd/ ./cmd/`, `COPY internal/ ./internal/`. With the repo root as context (what `[build] dockerfile = \"go/Dockerfile\"` plus a root-directory `fly deploy` produces) the first COPY errors out. I also re-read https://fly.io/docs/reference/configuration/ and confirmed there is still no context/build-context key under [build] \u2014 documented keys are builder, buildpacks, image, dockerfile, ignorefile, build-target, [build.args] \u2014 so the fix is the positional argument: `fly deploy ./go --config ../fly.toml`.",
    "The kill_signal contradiction is live in both directions today. https://fly.io/docs/reference/configuration/ : 'When shutting down a Fly Machine, Fly.io sends a SIGINT signal to the running process by default.' https://fly.io/docs/blueprints/long-running-tasks/ defaults table: 'kill_signal | SIGTERM | n/a'. That same blueprint page exists and its load-bearing quotes check out verbatim: 'Empirically, sending a successful HTTP request every 60 seconds from a machine to its own <app>.fly.dev hostname does not prevent autostop', and 'Background work running inside the machine, whether that's async workers, cron-style loops, or anything else not driven by an inbound request, doesn't count.' So researcher 1's central conclusion (auto_stop_machines = \"off\", or a worker process group) is sound.",
    "The Beam on_start blocker is confirmed from the shipped SDK, and it has a second edge nobody mentioned. https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/base/runner.py contains verbatim `module_file = os.path.relpath(module.__file__, start=os.getcwd()).replace(\"/\", \".\")` then `setattr(self, attr, f\"{module_name}:{func.__name__}\")`, and `timeout: int = 3600` in the constructor. So (a) /Users/user/hidevideo/engine/beam_app.py:368-374's `_on_start(pool)` returning a closure named `_start` serializes to `engine.beam_app:_start` and cannot resolve \u2014 researcher 2 is right \u2014 and (b) the module string is derived from the CI working directory at deploy time, so the guide must pin the cwd of the `beam deploy` invocation.",
    "The Beam CLI auth contradiction resolves against the official CI page. https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/cli/config.py defines the click group `config` with subcommands list, delete, create, select, export, and `create` taking --token/--gateway-host/--gateway-port/--config-path. There is no `configure` command or alias. Use `beam config create default --token $BEAM_TOKEN` in CI.",
    "The migration gate is exactly as strict as I claim. /Users/user/hidevideo/go/internal/config/config.go:45 `const ExpectedRevision = \"0011\"`; /Users/user/hidevideo/go/internal/db/db.go:102-103 returns `Readiness{Ready: false, Reason: ReasonMigrationPending}` on any mismatch; /Users/user/hidevideo/go/internal/httpapi/maintenance.go:15-17 exempts only the two health paths. And /Users/user/hidevideo/alembic.ini points at backend/persistence/migrations
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
You are the completeness critic for a deployment research pass.
Below is what four researchers found about deploying a Go API to Fly, GPU workers to Beam, a
static Next.js export to Cloudflare, and the Supabase + R2 data tier.


THE SYSTEM BEING DEPLOYED (so your answers are relevant, not generic):
- A Go 1.24 HTTP control plane (single binary, ~13.7k lines, deps: pgx, gorilla/websocket,
  go-qrcode). It serves REST plus Server-Sent Events plus a WebSocket. It needs no durable
  disk - uploads go browser-to-bucket. It must scale to a small number of instances and it holds
  a Postgres advisory lock for a background reconciler, so only one instance should sweep at a
  time. It reads a DATABASE_URL, an S3-compatible bucket's credentials, and a set of
  HIDEVIDEO_* variables including secrets.
- Python/PyTorch GPU workers on Beam (beam.cloud) as @task_queue deployments, six of them
  across three profiles: cpu (no GPU), cuda (RTX 4090), whisper (RTX 4090). They scale to zero,
  bake model weights into a Volume, and are invoked over plain HTTP with a bearer token.
  Cost control is the entire point: GPU-seconds dominate the bill.
- A Next.js 16 static export (output: 'export') deployed as a static site, with a strict CSP
  including build-time SHA-256 hashes of Next's inline bootstrap, served at the ROOT of the site
  while /api and /ws proxy to the Go app on the SAME origin (the session cookie is
  SameSite=Strict, so a second origin would break auth).
- Supabase Postgres and Cloudflare R2, both already in use.


Here is what they returned:

[
  {
    "target": "Fly.io hosting the Go 1.24 HTTP control plane (REST + SSE + WebSocket, no durable disk, Postgres advisory-lock reconciler, Brazilian users)",
    "facts": [
      {
        "claim": "fly.toml top-level keys (verbatim set)",
        "detail": "app, primary_region, kill_signal, kill_timeout, console_command, swap_size_mb, host_dedication_id. Sections: [build] (+[build.args], [build.settings]), [deploy] (+[deploy.release_command_vm]), [env], [http_service] (+[http_service.concurrency], [http_service.http_options], [http_service.http_options.response], [http_service.tls_options], [[http_service.checks]], [[http_service.machine_checks]]), [[services]] (+services.ports/concurrency/tcp_checks/http_checks/machine_checks), [mounts], [[vm]], [[restart]], [checks], [processes], [[metrics]], [[statics]], [[files]], [experimental]. Note: `primary_region` sets the PRIMARY_REGION env var and overrides any value in [env].",
        "source": "https://fly.io/docs/reference/configuration/"
      },
      {
        "claim": "[build] has NO build-context key; context is the fly deploy positional argument",
        "detail": "Supported keys only: builder, buildpacks, image, dockerfile, ignorefile, build-target, [build.args]. Docs verbatim gotcha: \"dockerfile accepts a relative path to a Dockerfile, or a URL. By default, flyctl looks for Dockerfile in the application root... This option will not change the Docker context path, which is set to the project root directory by default. If you want the Dockerfile to use its containing directory as the context root, use fly deploy <directory>.\" So for a Dockerfile at go/Dockerfile with repo-root context: put `[build] dockerfile = \"go/Dockerfile\"` in a repo-root fly.toml and run `fly deploy` from the repo root (context = cwd = repo root). Also: \"application environment variables and secrets are not available to builds\" and \"build arguments are not available in the runtime container.\"",
        "source": "https://fly.io/docs/reference/configuration/"
      },
      {
        "claim": "The build context is literally the first positional arg to fly deploy",
        "detail": "\"The first argument to `fly deploy` is the path to the working directory for your app's source code. For Dockerfile and Buildpack builds, this is the build context sent to the Docker daemon. It defaults to the current working directory.\" `--config` and `--dockerfile` are resolved RELATIVE TO that working directory, not your cwd: `fly deploy ./my-app --config ../flyio/my-app.toml`. Flags: `fly deploy ./path/to/app`, `--config ./path/to/fly.toml`, `--dockerfile ./path/to/Dockerfile`, `--build-target web`.",
        "source": "https://fly.io/docs/launch/monorepo/"
      },
      {
        "claim": "[http_service] exact keys and auto_stop_machines values",
        "detail": "internal_port (default 8080), force_https (bool), auto_stop_machines = \"off\" | \"stop\" | \"suspend\" (\"off\"==false, \"stop\"==true; default when unset is \"off\"), auto_start_machines (bool, default true), min_machines_running (int, default 0, PRIMARY REGION ONLY, no effect unless auto_stop is stop/suspend), processes (array). [http_service.concurrency]: type = \"connections\"|\"requests\" (default connections), soft_limit (default 20), hard_limit (default unset/none).",
        "source": "https://fly.io/docs/reference/configuration/"
      },
      {
        "claim": "[[http_service.checks]] keys",
        "detail": "grace_period, interval, timeout, method (default \"get\"), path, protocol (\"http\"|\"https\", default http), tls_server_name, tls_skip_verify, and sub-table [http_service.checks.headers]. Times are milliseconds unless units given. Checks expect 2xx. Verbatim: \"The check runs against the service on the Machine over the app's private network, not against the public appname.fly.dev hostname.\" And: \"The health check will not automatically follow any HTTP 301 or 302 redirect... You may be able to avoid this redirect and continue using http for your health check by adding X-Forwarded-Proto = \\\"https\\\" to the [http_service.checks.headers] sub-section.\"",
        "source": "https://fly.io/docs/reference/configuration/"
      },
      {
        "claim": "Top-level [checks] is a different, named-table shape",
        "detail": "Use it \"If your app doesn't have public-facing services, or you want independent health checks that don't affect request routing\". Requires port, a unique name, and type (\"http\"|\"tcp\"). Shape: [checks] then [checks.your_name] with grace_period, interval, method, path, port, timeout, type, processes, and [checks.your_name.headers].",
        "source": "https://fly.io/docs/reference/configuration/"
      },
      {
        "claim": "[[vm]] sizing keys",
        "detail": "size (preset, e.g. \"shared-cpu-1x\"; lower precedence than all other keys), memory (\"512mb\" / \"2GB\" / integer MB), cpus (1,2,4,8,16 depending on cpu_kind), cpu_kind (\"shared\"|\"performance\"), kernel_args, host_dedication_id, persist_rootfs (\"never\" default | \"restart\" | \"always\"), processes. Default preset is shared-cpu-1x but is not enforced unless [[vm]] is present. Warning: if you `fly scale vm` while a [[vm]] block exists, \"the next fly deploy will reset your Machines to the configuration in the file.\"",
        "source": "https://fly.io/docs/reference/configuration/"
      },
      {
        "claim": "Release command that runs before the rollout",
        "detail": "[deploy] release_command = \"...\" — runs in a temporary Machine on the newly built image, once per deploy attempt, BEFORE any deployed Machines are created or updated. Replaces CMD but NOT ENTRYPOINT. Inherits env, secrets and network; gets no volumes; filesystem changes don't persist; Machine destroyed after. Non-zero exit stops the deploy. Default timeout 5 minutes, override with `release_command_timeout = \"10m\"` or `fly deploy --release-command-timeout=10m`. RELEASE_COMMAND=1 is set in that Machine. Size inherited from the largest Machine in the default process group; override with [deploy.release_command_vm] { size, memory }. Also in [deploy]: strategy (rolling default | immediate | canary | bluegreen), max_unavailable (default 0.33), wait_timeout (\"10m\").",
        "source": "https://fly.io/docs/reference/configuration/"
      },
      {
        "claim": "Secrets: runtime only, and setting one restarts every Machine",
        "detail": "`fly secrets set [flags] NAME=VALUE NAME=VALUE ...` — \"sets one or more app secrets, then updates each Machine belonging to that Fly App. This involves a restart of the Machine and a consequent reset of its ephemeral file system.\" `--stage` sets the vault value but skips the Machine update (applied on next `fly deploy` or `fly secrets deploy`). Also `fly secrets list` (name + digest only, never values), `fly secrets unset A B`, `fly secrets deploy`. Flags on set/import: -a, -c, --detach, --dns-checks (default true), --stage. Secrets are \"available as environment variables at runtime on every Machine\" — NOT at build time. Secrets take precedence over [env] with the same name.",
        "source": "https://fly.io/docs/apps/secrets/"
      },
      {
        "claim": "Setting many secrets at once from a file",
        "detail": "`fly secrets import` — \"Set one or more encrypted secrets for an application. Values are read from stdin as NAME=VALUE pairs.\" Usage: `fly secrets import [flags]`, so `fly secrets import < .env.production` (or `cat secrets.env | fly secrets import --stage`). Same flags as set (-a, -c, --detach, --dns-checks, --stage).",
        "source": "https://fly.io/docs/flyctl/secrets-import/"
      },
      {
        "claim": "Build-time secrets are a separate mechanism",
        "detail": "Docker BuildKit secrets: in the Dockerfile `RUN --mount=type=secret,id=MY_SUPER_SECRET  MY_SUPER_SECRET=\"$(cat /run/secrets/MY_SUPER_SECRET)\" some_command`, then `fly deploy --build-secret MY_SUPER_SECRET=some_value` (repeat the flag per secret). Values live in /run/secrets/<id> during the build only.",
        "source": "https://fly.io/docs/apps/build-secrets/"
      },
      {
        "claim": "Secrets can be materialized as files instead of env vars",
        "detail": "[[files]] with guest_path = \"/path/to/secret.txt\" and secret_name = \"SUPER_SECRET\"; the secret's value must be base64-encoded (`fly secrets set SUPER_SECRET=$(cat filename.txt | base64)`).",
        "source": "https://fly.io/docs/apps/secrets/"
      },
      {
        "claim": "Fly removed TCP idle-timeout killing in Sept 2023 — long-lived connections are not torn down for inactivity at the TCP layer",
        "detail": "Fly staff (jerome, 2023-09-01): \"We've removed our idle timeout detection -> closing mechanism for TCP connections... long-lived connections won't be closed anymore when there's no read/write activity happening on them. This is particularly useful for database connections that go through our proxy, but also for websockets and long-polling requests.\" Same post states the edge concurrency cap: \"That limit is presently set at 2048 concurrent connections per edge per app.\" Drops are visible as metrics fly_edge_tcp_connections_drop_count and fly_edge_tcp_rate_limited_count.",
        "source": "https://community.fly.io/t/tcp-idle-timeouts-restrictions-have-been-removed/15160"
      },
      {
        "claim": "There IS a configurable HTTP idle timeout key, in seconds",
        "detail": "[http_service.http_options] idle_timeout = 600 (and the equivalent [services.ports.http_options] idle_timeout). flyctl/fly-go types it as `IdleTimeout *uint32 `toml:\"idle_timeout\"`` alongside an undocumented `HeadersReadTimeout *uint32` and `Compress *bool`. Docs give only the example value 600 and the sentence \"Configure an idle-timeout for connections to your app\" — no default, no max is published.",
        "source": "https://fly.io/docs/reference/configuration/"
      },
      {
        "claim": "fly-proxy CAN stop/suspend a Machine that still has open WebSockets — it now just warns the client first",
        "detail": "Fly staff (pavel, 2026-04-09): \"fly-proxy will now send a WebSocket GoAway close frame to all open WebSocket connections before a Machine is stopped or suspended. This gives clients a signal to reconnect elsewhere rather than being left hanging.\" And on the shutdown sequence: \"when a stop or suspend is triggered, fly-proxy soft-cordons the Machine first and then waits a brief period before actually issuing the stop/suspend command. By that point, any in-flight short-lived HTTP requests have likely already completed.\" Pre-change behaviour with auto_stop_machines=stop relied on the app catching the kill signal itself.",
        "source": "https://community.fly.io/t/fly-proxy-now-gracefully-terminates-websocket-connections-before-stopping-suspending-a-machine/27544"
      },
      {
        "claim": "A background ticker is INVISIBLE to autostop — this is documented explicitly",
        "detail": "Fly's own blueprint (2026-06-15): \"how auto_stop_machines decides what to stop, why a background task is invisible to that decision... The proxy looks at inbound traffic. It does not look inside the container. From the proxy's point of view, a machine running a 20-minute job and a machine doing nothing look identical.\" And: \"'load' means traffic the proxy can see. Background work running inside the machine, whether that's async workers, cron-style loops, or anything else not driven by an inbound request, doesn't count. There's also no way for your application to tell the proxy, 'I'm busy, leave me alone.'\"",
        "source": "https://fly.io/docs/blueprints/long-running-tasks/"
      },
      {
        "claim": "Self-pinging does NOT keep a Machine alive",
        "detail": "Verbatim: \"Why doesn't a self-ping keep my machine alive? It won't... Empirically, sending a successful HTTP request every 60 seconds from a machine to its own <app>.fly.dev hostname does not prevent autostop. The proxy still stops the machine after 5 to 10 minutes. To keep a machine running through idle traffic, turn off autostop (Pattern A) or move the work into a process group without [http_service] (Pattern B).\"",
        "source": "https://fly.io/docs/blueprints/long-running-tasks/"
      },
      {
        "claim": "Exact autostop decision arithmetic and cadence",
        "detail": "\"The Fly Proxy's stop loop runs every few minutes and stops at most one Machine per region per pass.\" Multiple Machines in a region: excess = num_machines − (num_machines_over_soft_limit + 1); if excess >= 1 it stops/suspends exactly one. Single Machine in a region: \"the proxy checks if the Machine has any traffic; if the Machine has no traffic (a load of 0), then the proxy stops or suspends the Machine.\" Autostop/autostart never creates or destroys Machines. When it stops one it honours your kill_signal / kill_timeout.",
        "source": "https://fly.io/docs/reference/fly-proxy-autostop-autostart/"
      },
      {
        "claim": "The two supported patterns for background work, verbatim",
        "detail": "Pattern A — turn autostop off: `[http_service] auto_stop_machines = \"off\"` + `auto_start_machines = true`, and handle drain in-app. \"With autostop off, the proxy never stops your machines for being idle... You're paying for every machine 24/7.\" Pattern B — split process groups: `[processes] web = \"...\" / worker = \"...\"` and put `processes = [\"web\"]` on [http_service]; \"The worker process group has no [http_service] attached, so the proxy never touches its machines.\" Scale with `fly scale count web=2 worker=1`.",
        "source": "https://fly.io/docs/blueprints/long-running-tasks/"
      },
      {
        "claim": "Shutdown signal and drain window",
        "detail": "Blueprint table: kill_signal default SIGTERM (also SIGQUIT, SIGUSR1, SIGUSR2, SIGKILL, SIGSTOP), kill_timeout default 5s, max 300s. \"PID 1 receives the signal. In a Docker container running your app directly, that's your process. In a container running a shell wrapper (CMD [\\\"sh\\\", \\\"-c\\\", \\\"...\\\"]), the shell is PID 1 and SIGTERM doesn't propagate. Use the exec form: CMD [\\\"myapp\\\"].\" Sequence per the config reference: send kill_signal to the main process, wait up to kill_timeout, then send SIGTERM unconditionally. Applies to `fly deploy`, `fly machine stop`, and auto_stop_machines.",
        "source": "https://fly.io/docs/blueprints/long-running-tasks/"
      },
      {
        "claim": "suspend has hard constraints that disqualify it for a token/cookie-validating app",
        "detail": "\"Machines must have 4 GB of RAM or less. Swap and schedules are not supported. Machines updated before June 20, 2024 cannot be suspended. Suspend is not durable. Fly does not guarantee that a suspended machine will resume... Treat suspend as a faster version of stop, not a guaranteed warm restart. A few log lines may be lost across a suspend/resume cycle, and the system clock can take a second or two to re-synchronize after resume.\" The troubleshooting page adds: \"When a Machine resumes from suspend, the system clock is wrong for a brief period\" — which breaks JWT validation, cron, cache TTLs and certificate validation.",
        "source": "https://fly.io/docs/blueprints/long-running-tasks/"
      },
      {
        "claim": "Validate the config strictly or typos silently do nothing",
        "detail": "`fly config validate --strict` (-s, \"Enable strict validation to check for unrecognized sections and keys\"). Blueprint: \"By default, fly config validate silently accepts unrecognized sections and keys. A typo or outdated section name can pass validation and then do nothing at runtime.\"",
        "source": "https://fly.io/docs/flyctl/config-validate/"
      },
      {
        "claim": "Current recommended GitHub Actions workflow",
        "detail": ".github/workflows/fly-deploy.yml:\nname: Fly Deploy\non:\n  push:\n    branches:\n      - master\njobs:\n  deploy:\n    name: Deploy app\n    runs-on: ubuntu-latest\n    concurrency: deploy-group\n    steps:\n      - uses: actions/checkout@v4\n      - uses: superfly/flyctl-actions/setup-flyctl@master\n      - run: flyctl deploy --remote-only\n        env:\n          FLY_API_TOKEN: ${{ secrets.FLY_API_TOKEN }}\nThe repo secret is named FLY_API_TOKEN. `--remote-only` builds on Fly's remote builders so CI needs no Docker.",
        "source": "https://fly.io/docs/launch/continuous-deployment-with-github-actions/"
      },
      {
        "claim": "Deploy token scoping",
        "detail": "`fly tokens create deploy` (add `-a <app>` outside the app dir) creates an APP-scoped token. Options: `-a/--app`, `-c/--config`, `-x/--expiry duration` (default 175200h0m0s ≈ 20 years — the guide's `-x 999999h` is no longer needed), `-n/--name` (default \"flyctl deploy token\"), `-j/--json`. The guide contrasts this with `flyctl auth token`, which \"produces a token that can manage multiple applications\" (org-wide) — do not use that in CI. Copy the whole token including the leading \"FlyV1 \" and space.",
        "source": "https://fly.io/docs/flyctl/tokens-create-deploy/"
      },
      {
        "claim": "--remote-only is already the default, and --ha=true creates TWO machines",
        "detail": "From `fly deploy` flags: \"--remote-only  Perform builds on a remote builder instance instead of using the local docker daemon. This is the default. Use --local-only to build locally.\" \"--ha  Create spare machines that increases app availability (default true)\" — so a first deploy provisions 2 Machines unless you pass `--ha=false`. Also: `--depot string[=\"true\"]  Deploy using depot to build the image (default \"auto\")`, `--depot-scope org|app (default org)`, `--build-secret`, `--build-target`, `--dockerfile`, `--strategy`, `--wait-timeout` (default 5m0s), `--release-command-timeout` (default 5m0s), `--smoke-checks` (default true), `--vm-size/--vm-memory/--vm-cpus/--vm-cpu-kind`.",
        "source": "https://fly.io/docs/flyctl/deploy/"
      },
      {
        "claim": "Fly's entire current region list — gru is the only South American region",
        "detail": "18 regions: ams Amsterdam, arn Stockholm, bom Mumbai, cdg Paris, dfw Dallas, ewr Secaucus NJ, fra Frankfurt, gru Sao Paulo Brazil, iad Ashburn, jnb Johannesburg, lax Los Angeles, lhr London, nrt Tokyo, ord Chicago, sin Singapore, sjc San Jose, syd Sydney, yyz Toronto. gru has MPG but NO WireGuard Gateway checkmark (every other region except jnb has one). `fly platform regions` lists them live.",
        "source": "https://fly.io/docs/reference/regions/"
      },
      {
        "claim": "Supabase has a São Paulo region in the same metro as Fly gru",
        "detail": "Supabase specific regions include \"South America (São Paulo) sa-east-1\". AWS sa-east-1 is São Paulo, same metro as Fly's gru. If the existing Supabase project is in sa-east-1, gru is the obviously correct Fly region; if it is in us-east-1, every DB round trip from gru crosses the Atlantic-equivalent hop twice.",
        "source": "https://supabase.com/docs/guides/platform/regions"
      },
      {
        "claim": "Cloudflare R2 has no South American location — and it does not matter here",
        "detail": "R2 Location Hints are exactly: wnam (Western North America), enam (Eastern North America), weur, eeur, apac (Asia-Pacific), oc (Oceania). No South America. \"Location Hints are only honored the first time a bucket with a given name is created.\" Default is Automatic (\"chooses a bucket location in the closest available region to the create bucket request based on the location of the caller\"). Since uploads are browser-to-bucket via presigned URLs, the Go app signs locally (no network call) and R2's bucket region is off the control plane's hot path.",
        "source": "https://developers.cloudflare.com/r2/reference/data-location/"
      },
      {
        "claim": "Real gru (São Paulo) compute prices, always-on",
        "detail": "gru shared-cpu-1x: 256MB $0.0044/hr = $3.14/mo; 512MB $0.0072/hr = $5.16/mo; 1GB $0.0128/hr = $9.20/mo; 2GB $17.28/mo. gru shared-cpu-2x: 512MB $6.28/mo; 1GB $10.32/mo. gru performance-1x 2GB $50.08/mo. Same rows in iad: 256MB $1.94/mo, 512MB $3.19/mo, 1GB $5.70/mo. dfw 512MB $3.99/mo.",
        "source": "https://fly.io/docs/about/pricing/"
      },
      {
        "claim": "gru carries a 1.615x regional price markup",
        "detail": "The pricing page's own regionMarkups map contains \"gru\": 1.615384615. Baseline additional-RAM price is $5 per 30 days per GB; in gru that is $5 x 1.6154 = $8.08/GB/30 days. Concretely, the same shared-cpu-1x/512MB Machine is $5.16/mo in gru vs $3.19/mo in iad — a ~62% premium for being in Brazil.",
        "source": "https://fly.io/docs/about/pricing/"
      },
      {
        "claim": "Everything else in the bill for this shape of app",
        "detail": "Stopped Machines: only rootfs, $0.15 per GB per 30 days (a small Go scratch/distroless image is cents). Shared Anycast IPv4 + unlimited Anycast IPv6: free, and automatic on first deploy for apps serving HTTP:80 and TLS+HTTP:443 — which [http_service] does by default. Dedicated IPv4: $2/mo (opt-in only, not needed here). Managed SSL: $0.10/mo per single-hostname cert, \"Every organization's first 10 single hostname certificates are free\"; wildcard $1/mo. Egress: South America region group is $0.04/GB to the public internet, $0.015/GB private cross-region; all inbound is free. Volumes: $0.15/GB/mo and \"You'll be charged for volumes that you create, whether they are attached to a Machine or not\" — this app needs none.",
        "source": "https://fly.io/docs/about/pricing/"
      },
      {
        "claim": "There is no free tier",
        "detail": "\"There is no 'free account/free tier' on Fly.io.\" The Free Trial is \"2 hours of machine runtime or 7 days of access, whichever comes first\", 10 machines max, 2 vCPU / 4GB per machine, 20GB volumes, no dedicated IPv4, no performance vCPUs, and trial Machines \"are set to automatically stop after running for 5 minutes\". Adding a card ends the trial immediately.",
        "source": "https://fly.io/docs/about/free-trial/"
      },
      {
        "claim": "Fly's own cost advice contradicts leaning on scale-to-zero",
        "detail": "\"We recommend budgeting for the 'always-on' cost. You can get under that number with auto-stop or bursty usage, but don't depend on it to hit your budget.\" And: \"the most predictable way to save money isn't fiddling with auto-stop/start settings (since any random request might spin a machine up again), but by just...running fewer machines. Or smaller ones.\" Also \"Internal-only apps still count\" and there are no billing alerts yet.",
        "source": "https://fly.io/docs/about/cost-management/"
      },
      {
        "claim": "Concurrency defaults, and what 'requests' vs 'connections' means for load",
        "detail": "\"The default concurrency settings when not specified are a soft_limit of 20 and no hard_limit... connections is the default concurrency type.\" \"requests are HTTP requests and the recommended concurrency type for web services.\" \"connections are TCP connections... If you use connections for web services, then the proxy opens a new connection for each HTTP request, which is why requests is a better setting for HTTP apps.\" The proxy does not track exact counts — only below-soft / between / at-hard.",
        "source": "https://fly.io/docs/apps/concurrency/"
      },
      {
        "claim": "[[statics]] cannot set response headers and cannot serve index.html at the root",
        "detail": "\"You cannot set Cache-Control or any other headers on assets. If you need those, deliver them from your application and set the relevant headers.\" \"Serving an index document is only supported for statics served directly from Tigris... For statics served from your container, it will not find index.html at the root. The full path must be requested.\" Also \"Static assets are always served directly from your VM, not from the Fly edge or proxy host\" and \"If your machine is stopped, static files will not be served.\" Max 10 mappings; url_prefix values must not overlap.",
        "source": "https://fly.io/docs/reference/configuration/"
      },
      {
        "claim": "TLS/ALPN is configurable per app, which is the escape hatch for HTTP/2 streaming problems",
        "detail": "[http_service.tls_options] alpn = [\"h2\", \"http/1.1\"], versions = [\"TLSv1.2\", \"TLSv1.3\"], default_self_signed = false. Restricting alpn to [\"http/1.1\"] forces HTTP/1.1 between client and edge.",
        "source": "https://fly.io/docs/reference/configuration/"
      }
    ],
    "gotchas": [
      "Scale-to-zero is incompatible with your 60s reconciler, and Fly documents this in so many words. The proxy \"does not look inside the container\"; a Machine running your reconciler and a Machine doing nothing \"look identical\". With one Machine in gru and no HTTP traffic, load is 0 and the stop loop stops it within roughly 5-10 minutes. Your ticker then simply does not run again until the next inbound HTTP request wakes the Machine — you get a reconciler that sweeps only when someone happens to hit the API, which is the opposite of a sweeper. And no, you cannot self-ping your way out: Fly's blueprint says empirically a 60s self-request to <app>.fly.dev does not prevent autostop. Set auto_stop_machines = \"off\" with auto_start_machines = true (Pattern A), or move the reconciler into a separate process group with no [http_service] (Pattern B).",
      "An open SSE stream or WebSocket does NOT reliably pin a Machine. The April 2026 announcement that fly-proxy now sends a WebSocket GoAway frame before stopping/suspending exists precisely because the proxy stops Machines that still have live WebSockets. The proxy soft-cordons, waits \"a brief period\", then stops — Fly's own words are that by then \"in-flight short-lived HTTP requests have likely already completed\", which is exactly the guarantee an SSE stream does not qualify for. Your SSE clients get a mid-stream TCP close with no protocol-level goodbye (SSE has no GoAway equivalent), so the browser's EventSource auto-reconnect is doing real work in production, and your Go handler must be reconnect-safe (Last-Event-ID or idempotent replay).",
      "gru compute costs 61.5% more than baseline. The pricing page's own regionMarkups says \"gru\": 1.615384615. Same shared-cpu-1x/512MB Machine: $5.16/mo in gru vs $3.19/mo in iad. That is the price of the ~100ms+ you save for Brazilian users, and it is worth paying for an interactive app — but budget for it and don't be surprised when a 2-machine HA pair in São Paulo is $10.32/mo rather than the $6 you'd get in the US.",
      "`fly deploy` defaults to --ha=true and will silently create TWO Machines on your first deploy. For a low-traffic API that doubles the bill before you've served a request. Pass `--ha=false` on the first deploy (or `fly scale count 1` after) if you actually want one.",
      "Your Go binary must handle SIGINT as well as SIGTERM, because Fly's own docs disagree about which one you get. The fly.toml reference says \"When shutting down a Fly Machine, Fly.io sends a SIGINT signal to the running process by default\"; the June 2026 long-running-tasks blueprint says kill_signal default is SIGTERM. In Go, `signal.NotifyContext(ctx, os.Interrupt, syscall.SIGTERM)` covers both and the disagreement stops mattering. Also set kill_signal = \"SIGTERM\" and kill_timeout explicitly rather than relying on either default.",
      "kill_timeout defaults to 5 seconds, which is not enough to drain SSE and WebSocket clients cleanly or to release a Postgres advisory lock politely. Bump it (max 300s, e.g. \"30s\") and make your drain deadline a few seconds shorter than the timeout — Fly's blueprint warns that if you wait the full window, \"Fly's SIGKILL arrives before your exit(0) runs\". Also note kill_timeout is documented as best-effort.",
      "Use CMD [\"...\"] exec form in go/Dockerfile. \"In a container running a shell wrapper (CMD [\\\"sh\\\", \\\"-c\\\", \\\"...\\\"]), the shell is PID 1 and SIGTERM doesn't propagate.\" A shell-form CMD turns every graceful-shutdown setting above into decoration, and you'd only find out when SSE clients start seeing hard resets on each deploy.",
      "Do NOT use auto_stop_machines = \"suspend\" for this app. Suspend resume leaves the system clock wrong for a brief period, which Fly's troubleshooting page says breaks JWT validation, cron jobs and cache TTLs. You have SameSite=Strict session cookies and a time-based reconciler; a Machine that resumes with a skewed clock will reject valid sessions and mis-schedule sweeps. Suspend is also explicitly \"not durable\" — Fly does not guarantee a suspended Machine resumes at all.",
      "Do not serve the Next.js export through [[statics]]. Two blockers: \"You cannot set Cache-Control or any other headers on assets\" — so you cannot emit your strict CSP header with the build-time SHA-256 hashes for the HTML document — and \"For statics served from your container, it will not find index.html at the root. The full path must be requested.\" Embed the export in the Go binary (embed.FS) and serve it from your own handler. That also gives you the same-origin /api and /ws for free, which your SameSite=Strict cookie requires.",
      "An unresolved report says SSE over Fly's HTTP/2 edge is seconds-late specifically for iOS/WebKit clients. A detailed July 2026 thread ruled out the app, compression, HTTP/3 and service workers, reproduced instant delivery for the same iPhone via AWS ALB h2 and via Fly with ALPN pinned to http/1.1, and got no Fly staff reply before the thread auto-closed. Your users are Brazilian consumers, i.e. heavily iPhone-Safari, and your SSE payloads are probably in the same small 1-3KB range described. Test on a real iPhone early; the known workaround is [http_service.tls_options] alpn = [\"http/1.1\"], at the cost of h2 multiplexing for everyone.",
      "Set [http_service.http_options] idle_timeout explicitly rather than trusting the default, which Fly does not publish anywhere. TCP-layer idle killing was removed in 2023, but an HTTP-layer idle_timeout knob still exists (seconds, per flyctl's type) and the docs show only the example value 600. Set it to something comfortably longer than your SSE heartbeat interval, and send heartbeats every 15-25s regardless — that also clears any client-side or intermediate-NAT idle timeout you don't control.",
      "Use [http_service.concurrency] type = \"requests\", not the default. The default is \"connections\", and with connections \"the proxy opens a new connection for each HTTP request\". Combined with the documented 2048 concurrent connections per edge per app cap, a WebSocket-plus-SSE app on connections-type concurrency burns its connection budget far faster than it needs to. Raise soft_limit well above the default 20 too — 20 concurrent long-lived streams is nothing, and soft_limit is also what the autostop excess-capacity arithmetic reads.",
      "Your health check will 404 or redirect-fail if you're not careful. Checks run over the private network against the Machine, default to protocol http, and \"will not automatically follow any HTTP 301 or 302 redirect\". If your Go app has its own HTTP->HTTPS redirect middleware (redundant anyway, since force_https = true handles it at the proxy), the check fails forever. Either drop the app-level redirect or add X-Forwarded-Proto = \"https\" under [http_service.checks.headers].",
      "[build] cannot express your build context — there is no context key, and adding one would pass `fly config validate` silently. The context is the first positional argument to `fly deploy` (defaults to cwd). So: repo-root fly.toml, `[build] dockerfile = \"go/Dockerfile\"`, and always deploy from the repo root. If CI ever cds into go/ first, the build breaks in a confusing way. Also remember `.dockerignore` at the repo root now governs what gets uploaded — with a Next.js app in the tree, exclude node_modules and .next or every deploy ships hundreds of MB to the builder.",
      "Secrets are runtime-only, so nothing HIDEVIDEO_* can be baked into the image. Fine for the Go app, but note your Next.js build embeds the CSP SHA-256 hashes at build time — that build must not need any Fly secret, or you're into `--build-secret` territory. Separately, `fly secrets set` restarts every Machine immediately, which drops all live SSE/WebSocket connections; use `--stage` in CI and let the next `fly deploy` apply them.",
      "gru has no WireGuard Gateway (it is one of only two regions without one). `fly ssh console`, `fly proxy` and private-network access from your laptop tunnel in via another region's gateway, so interactive debugging against a São Paulo Machine is noticeably laggier than the app itself is.",
      "The advisory-lock reconciler is safe across instances but the deploy strategy still matters. With strategy = \"bluegreen\" (or canary) new Machines boot alongside old ones, so briefly two instances contend for the lock — correct, since that's what the advisory lock is for, but the new instance's first sweep may no-op until the old one exits. bluegreen also \"cannot be used for Machines with attached volumes\" (you have none, so it's available) and requires at least one health check configured. rolling is the default and is fine.",
      "Volume snapshot billing started January 2026 and volumes bill even when the Machine is stopped — irrelevant today since you need no durable disk, but do not let anyone add a [mounts] section \"just for logs\". A forgotten volume is the single most common surprise line item Fly itself calls out."
    ],
    "unverified": [
      "The DEFAULT value of [http_service.http_options] idle_timeout. Fly's docs show only the key and the example `idle_timeout = 600`, with the one-line description \"Configure an idle-timeout for connections to your app\" — no default and no maximum is published, and I confirmed the same by reading the docs source (superfly/docs reference/configuration.html.markerb). flyctl/fly-go types it as `IdleTimeout *uint32` so the unit is seconds. The widely repeated \"60 seconds\" figure traces to community threads from 2021-2022 that predate both the key and the 2023 removal of TCP idle-timeout killing. Set it explicitly; do not write a number for the default into the guide.",
      "Whether an in-flight SSE response counts as non-zero \"load\" for the autostop single-Machine check. The docs define the trigger only as \"a load of 0\" and never say what counts. With type = \"connections\" an open TCP connection plausibly registers; with type = \"requests\" it depends on whether the proxy counts a streaming response as an in-flight request. Fly's own blueprint concedes the reference \"doesn't specify what counts as load\". Given the WebSocket-GoAway announcement proves live WebSockets do not prevent a stop, I would not bet SSE does either — but I could not confirm the mechanism, so the guide should say \"do not rely on it\" rather than asserting either direction.",
      "Whether fly-proxy applies any default HTTP-level idle or total-duration limit specifically to text/event-stream responses. Community reports of SSE stalls and 60s cutoffs exist across 2022-2024 but none has a current Fly staff answer, and no docs page addresses streaming responses at all.",
      "The `compress` key under http_options. It appears in flyctl's own full-reference.toml fixture (`[http_service.http_options] compress = true`) and in fly-go as `Compress *bool`, but it is absent from the published fly.toml reference. I could not verify its default, nor whether the proxy would ever gzip a text/event-stream response (which would buffer it). Worth an explicit `compress = false` if you see SSE buffering, but I cannot cite a doc for the behaviour.",
      "Which kill_signal default is actually current. The fly.toml reference says SIGINT (\"Fly.io sends a SIGINT signal to the running process by default\"); the newer long-running-tasks blueprint (2026-06-15) says SIGTERM in a defaults table. Both are live official pages. I could not determine which reflects the platform today — hence the advice to set it explicitly and handle both.",
      "The iOS/WebKit SSE-over-HTTP/2 delay. This is one very well-instrumented user report (community.fly.io thread 28307, July 2026) with no Fly staff response before auto-close. Not confirmed by Fly, not reproduced by me, and possibly fixed since. Treat as a thing to test, not an established platform limitation.",
      "The current edge concurrency cap. The 2048-concurrent-connections-per-edge-per-app figure comes from a Fly staff post dated 2023-09-01 which itself said it had \"bet set that way for over 2 years\" and \"we probably should\" document it. It never made it into the docs, so the number may have changed. For a WebSocket-heavy app this is the one limit worth asking Fly support to confirm before launch.",
      "Whether an app-scoped deploy token (`fly tokens create deploy`) is permitted to run `fly secrets set` / `fly secrets import`. The token docs describe it as authorizing deploys and I found no statement about secrets-write scope. If your CI needs to push secrets, verify this rather than assuming, or set secrets out-of-band from a human session.",
      "Whether Fly's remote builders / Depot builds carry a separate charge. `--depot` now defaults to \"auto\" and builds happen off your account's Machines, but neither the pricing page nor the builders reference mentions a build-minutes line item. Assume it is free but confirm on the first invoice.",
      "Actual latency numbers. I did not measure RTT from Brazilian ISPs to gru, gru to Supabase sa-east-1, or gru to R2's likely enam bucket. The regional reasoning (gru and AWS sa-east-1 are both São Paulo; R2 has no South American region) is documented; the millisecond figures are not. Measure before writing any number into the guide — and first check which region the existing Supabase project is actually in, because a us-east-1 Supabase would undercut the whole case for gru.",
      "Whether Fly health checks count as proxy-visible traffic for autostop. Checks run \"over the app's private network, not against the public appname.fly.dev hostname\", which strongly implies they do not count (and is consistent with the documented fact that self-pings don't work), but no page states it outright."
    ],
    "cost": "\"Shape: pure usage-based, per organization, pro-rated, no plans and explicitly no free tier (only a 2-VM-hour / 7-day trial). For this app the bill is essentially one line — running Machine-seconds — plus rounding errors. Region is a real multiplier: gru (São Paulo) carries a 1.6154x markup baked into the pricing page's own regionMarkups map.\\n\\nCheapest configuration that ACTUALLY works, in gru, given the reconciler:\\n\\n  app = 'hidevideo-api'\\n  primary_region = 'gru'\\n  kill_signal = 'SIGTERM'\\n  kill_timeout = '30s'\\n  [build]        dockerfile = 'go/Dockerfile'      # deploy from repo root\\n  [deploy]       release_command = './migrate'     # if you need one\\n  [http_service] internal_port = 8080, force_https = true,\\n                 auto_stop_machines = 'off', auto_start_machines = true\\n  [http_service.concurrency] type = 'requests', soft_limit = 200\\n  [[vm]]         size = 'shared-cpu-1x', memory = '512mb'\\n  deployed with: fly deploy --ha=false\\n\\nReal numbers, always-on (the number to budget, per Fly's own advice):\\n  1x shared-cpu-1x / 512MB in gru ....... $0.0072/hr = $5.16/mo\\n  shared IPv4 + Anycast IPv6 ............ $0.00 (automatic for [http_service])\\n  1 managed SSL cert for your domain .... $0.00 (first 10 single-hostname free)\\n  volumes / snapshots ................... $0.00 (no durable disk needed)\\n  egress, South America group ........... $0.04/GB out, all inbound free\\n                                          (JSON + SSE control traffic only;\\n                                           media is browser<->R2, never through Fly)\\n  ---------------------------------------------------------------\\n  floor: ~$5.16/mo + a dollar or two of egress\\n\\nVariants worth pricing against it:\\n  256MB instead of 512MB ................ $3.14/mo (tight for pgx pools + WS buffers; I'd not)\\n  two Machines for HA (drop --ha=false) . $10.32/mo\\n  1GB if you outgrow 512MB .............. $9.20/mo\\n  same 512MB Machine in iad ............. $3.19/mo (the 1.6154x gru markup, made concrete)\\n  shared-cpu-2x / 1GB ................... $10.32/mo\\n\\nWhat scale-to-zero would have saved, and why you can't have it: a 512MB Machine stopped most of the month bills only rootfs at $0.15/GB/30 days — cents. But auto_stop_machines = 'off' is forced by the 60s reconciler, so the $5.16 is not avoidable while the sweeper lives in this binary. If that $5/mo ever matters, the move is Pattern B: keep [http_service] on a web process group with auto_stop_machines = 'stop', and put the reconciler in a worker process group with no [http_service] (invisible to the proxy, never autostopped) — but that is two Machines, so it costs more, not less. The honest framing for the guide is that ~$5/mo buys an always-on reconciler and there is no cheaper correct configuration.\\n\\nSources: https://fly.io/docs/about/pricing/ (gru matrix + regionMarkups + rootfs/IP/cert/egress rates), https://fly.io/docs/about/cost-management/ ('budget for the always-on cost'), https://fly.io/docs/about/free-trial/ (no free tier), https://fly.io/docs/blueprints/long-running-tasks/ (why autostop is off)\""
  },
  {
    "target": "Beam (beam.cloud) — six Python/PyTorch @task_queue deployments across cpu / cuda(RTX4090) / whisper profiles, invoked over HTTP by the Go control plane. Verified 2026-08-25 against docs.beam.cloud (the v2 docs, fetched as raw `.md`), www.beam.cloud/pricing, and the open-source engine/SDK the platform is built on (github.com/beam-cloud/beta9, `main`). Where the prose docs and the shipped code disagree I say so and give both.",
    "facts": [
      {
        "claim": "@task_queue's current full parameter list (authoritative: SDK source, not the docs page)",
        "detail": "TaskQueue.__init__(app=\"\", cpu=1.0, memory=128, gpu=GpuType.NoGPU, gpu_count=0, image=Image(), timeout=3600, retries=3, workers=1, keep_warm_seconds=10, max_pending_tasks=100, on_start=None, on_deploy=None, callback_url=None, volumes=None, disks=None, secrets=None, env={}, name=None, authorized=True, autoscaler=QueueDepthAutoscaler(), task_policy=TaskPolicy(), checkpoint_enabled=False, retry_for=None, pricing=None, inputs=None, outputs=None, pool=None, allow_marketplace=False). cpu: Union[int,float,str]; memory: Union[int,str] (MiB int or \"16Gi\"); gpu: str or List[str] (list = priority order).",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/taskqueue.py"
      },
      {
        "claim": "Every parameter this repo uses is current — none renamed or removed",
        "detail": "app ✅, cpu ✅, memory ✅ (\"4Gi\"/\"8Gi\"/\"16Gi\" strings valid), gpu ✅, gpu_count ✅, image ✅, volumes ✅, on_start ✅, autoscaler ✅, keep_warm_seconds ✅, timeout ✅, retries ✅. QueueDepthAutoscaler(max_containers=…, tasks_per_container=…, min_containers=…) — all three field names current (dataclass Autoscaler: max_containers=1, tasks_per_container=1, min_containers=0 defaults). The py-sdk reference page documents a ParamField named `max_tasks_per_container` — that name does NOT exist in the SDK; ignore it, `tasks_per_container` is correct (and is what the deployed stub config echoes back).",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/type.py"
      },
      {
        "claim": "timeout default is 3600s, not the 180s the docs page states",
        "detail": "SDK: `timeout: int = 3600`; -1 disables. The py-sdk page's Task Queue section says default 180 — stale (180s is the *endpoint* request ceiling, which is why long work belongs in a task queue). task_policy=TaskPolicy(max_retries, timeout, ttl) overrides timeout/retries only when non-zero: `TaskPolicy(max_retries=task_policy.max_retries or retries, timeout=task_policy.timeout or timeout, ttl=task_policy.ttl)`.",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/base/runner.py"
      },
      {
        "claim": "on_start is shipped to the container as the STRING \"module:function.__name__\" and re-imported there — a closure cannot work",
        "detail": "SDK: `_map_callable_to_attr` sets on_start = f\"{module_path}:{func.__name__}\" (module path = os.path.relpath(module.__file__).replace('/', '.')). Runner: `module, func = func.split(\":\"); target_module = importlib.import_module(module); method = getattr(target_module, func); result = method()`, and `except BaseException: raise RunnerException()`. A factory-returned closure resolves to `engine.beam_app:_start`, which is not a module attribute → AttributeError → RunnerException → the container dies before claiming any task.",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/runner/common.py"
      },
      {
        "claim": "Deploy commands",
        "detail": "One handler per invocation: `beam deploy [FILE:FUNCTION] --name [APP-NAME]` (alias `beam deploy create …`). Useful flags: `--name/-n`, `--url-type host|path`, `--json` (machine-readable result), `--replicas N`, `--rollout auto|blue-green|replace`, `--context/-c PROFILE`. List: `beam deployment list` (columns ID, Name, Active, Version, Created At, Updated At, Stub Name, Workspace Name; also `--filter`, `--limit`, `--format`). Also `beam deployment stop|start|delete [DEPLOYMENT-ID]`, `beam deployment scale`, `beam logs --deployment-id <id>`.",
        "source": "https://docs.beam.cloud/v2/reference/cli"
      },
      {
        "claim": "`beam deploy --json` returns the invoke URL — the clean way to wire the Go dispatcher in CI",
        "detail": "The deploy call returns {\"deployment_id\", \"deployment_name\", \"invoke_url\", \"version\", \"warning\", \"rollout_action\"}; with --json it is printed as JSON (plus a \"logs\" array). `beam deployment list` does NOT print URLs.",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/mixins.py"
      },
      {
        "claim": "URL shape and versioning: the un-versioned root URL is the stable one and keeps working across redeploys",
        "detail": "Format `https://[APP-NAME]-[APP-ID]-[VERSION].app.beam.cloud`. \"The latest version of your app will always be available at the root URL\" — e.g. https://multiply-712408b.app.beam.cloud always hits latest, while https://multiply-712408b-v3.app.beam.cloud pins version 3. Redeploying mints version N+1; older versions stay invokable at their -vN URL until you `beam deployment stop/delete` them. Store the root URL (no -vN) in the Go config.",
        "source": "https://docs.beam.cloud/v2/endpoint/versioning"
      },
      {
        "claim": "Invoking a deployed task queue over HTTP — the repo's shape is correct",
        "detail": "POST to the deployment URL (or the stub-id host, e.g. https://<stub-id>.app.beam.cloud), headers `Authorization: Bearer <token>` and `Content-Type: application/json`, body = a flat JSON object of the handler's keyword arguments. Server-side: SerializeHttpPayload decodes the body into map[string]interface{}; if it contains an \"args\" list that becomes positional args, if it contains a \"kwargs\" object that becomes kwargs, OTHERWISE the whole remaining object is used as kwargs. Query-string params are merged into kwargs too (numeric-looking values coerced to float64). Response: HTTP 200 `{\"task_id\": \"<uuid>\"}` — the key is `task_id`; `id` only appears in the /v2/task status response, so the Go fallback never fires.",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/task/serialize.go"
      },
      {
        "claim": "The invoke routes, including an undocumented-per-deployment warmup and a 429",
        "detail": "POST /taskqueue/id/:stubId, /taskqueue/:deploymentName, /taskqueue/:deploymentName/latest, /taskqueue/:deploymentName/v:version, /taskqueue/public/:stubId, plus a /warmup variant of each. Handler returns 400 {\"error\"} on an undecodable body, 429 Too Many Requests when the queue is at max_pending_tasks, 500 otherwise, 200 {\"task_id\"} on success.",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/abstractions/taskqueue/http.go"
      },
      {
        "claim": "Pre-warming a GPU container is a documented one-liner",
        "detail": "`curl -X POST 'https://<name>-<id>-v1.app.beam.cloud/warmup' -H 'Authorization: Bearer [TOKEN]'` — append /warmup to any deployment URL form (id/:stubId/warmup, /:deploymentName/warmup, /:deploymentName/latest/warmup, /:deploymentName/v:version/warmup).",
        "source": "https://docs.beam.cloud/v2/endpoint/keep-warm"
      },
      {
        "claim": "Reading a task's outcome / cancelling",
        "detail": "GET https://api.beam.cloud/v2/task/{TASK_ID}/ with `Authorization: Bearer [TOKEN]`. Returns id, status, created_at/started_at/ended_at, container_id, outputs[] (name/url/expires_in, default 3600s), stats.active_containers, stats.queue_depth, and the full stub.config. Statuses: PENDING, RUNNING, COMPLETE, RETRY, CANCELLED, TIMEOUT, EXPIRED, FAILED. Cancel: DELETE https://api.beam.cloud/v2/task/cancel/ with body {\"task_ids\":[…]}.",
        "source": "https://docs.beam.cloud/v2/task-queue/query-status"
      },
      {
        "claim": "Auth: one workspace token invokes every deployment in the workspace",
        "detail": "Token comes from the dashboard at https://platform.beam.cloud/settings/api-keys and is stored by the CLI in ~/.beam/config.ini. All APIs use bearer auth. The middleware does `strings.TrimPrefix(authHeader, \"Bearer \")` and falls back to a `?auth_token=` query param; the token row is scoped to a workspace (token_type workspace_primary / workspace / workspace_restricted / admin / machine), so a single workspace token authenticates all six deployments. `authorized=False` makes a queue public, at a different URL (https://app.beam.cloud/endpoint/public/[STUB-ID]).",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/auth/http.go"
      },
      {
        "claim": "CI auth + deploy",
        "detail": "`pip3 install beam-client` then `beam configure default --token $BEAM_TOKEN` (form used in the official CI doc) then `beam deploy file.py:function`. The CLI reference and SDK source instead document `beam config create [NAME] --token …` / `beam config select`; only `config` exists as a group in the SDK CLI source. Prefer `beam config create default --token $BEAM_TOKEN`.",
        "source": "https://docs.beam.cloud/v2/topics/ci"
      },
      {
        "claim": "Volumes: create, share, upload",
        "detail": "`Volume(name=…, mount_path=…)`; declaring it on a decorator creates it on deploy, or `beam volume create [NAME]` up front. \"By default, Volumes are shared across all apps in your Beam account\" — so several deployments mounting the same name get the same bytes. Upload from a laptop or CI: `beam cp ./weights beam://hidevideo-models-cuda/` (directories and files, with documented path semantics); download `beam cp beam://vol/file .`; inspect `beam ls [VOLUME]`, `beam volume list`; delete `beam volume delete`. Also available inside the container at ./{name} and /volumes/{name} in addition to mount_path.",
        "source": "https://docs.beam.cloud/v2/data/volume"
      },
      {
        "claim": "A Beam Volume has NO read-only mode; read_only exists only on CloudBucket and DurableDisk",
        "detail": "Volume.__init__(name, mount_path) — that is the whole signature. CloudBucketConfig has `read_only: bool = False` (for a mounted S3/R2 bucket) and the newer DurableDisk dataclass has `read_only: bool = False`. So the model-weights volume is read-write to every deployment that mounts it; enforce read-only by convention, or mount R2 via CloudBucket(read_only=True) instead.",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/volume.py"
      },
      {
        "claim": "on_start CAN rely on the volume being mounted",
        "detail": "The official cold-start guidance is exactly this pattern: `@endpoint(on_start=download_models, volumes=[Volume(name=\"weights\", mount_path=CACHE_PATH)])` with on_start reading/writing CACHE_PATH. Mounts are established with the container, before lifecycle code runs. Caveat from the same docs: \"It can take up to 60 seconds for any files written to a distributed volume to become available to other containers.\"",
        "source": "https://docs.beam.cloud/v2/topics/cold-start"
      },
      {
        "claim": "Images: python_packages, system packages, base_image, commands — all present",
        "detail": "Image(python_version=PythonVersion.Python3, python_packages=[] | \"requirements.txt\", commands=[], base_image=None, base_image_creds=None, env_vars=None, image_id=None), plus chainable .add_python_packages(), .add_commands(), .with_envs(), .with_secrets(), .micromamba()/.add_micromamba_packages(), .build_with_gpu(gpu=\"T4\"), .from_registry(), .from_dockerfile(), .from_id(). ffmpeg is the documented example: Image().add_commands([\"apt-get update -y\", \"apt-get install ffmpeg -y\"]). Default base is ubuntu:22.04 with Python 3.10 (the py-sdk page's \"default 3.8\" is stale).",
        "source": "https://docs.beam.cloud/v2/environment/custom-images"
      },
      {
        "claim": "Constructor `commands` run AFTER `python_packages`; only the chained methods preserve order",
        "detail": "SDK docstring: \"If the `python_packages` variable is set, it will always run before `commands`. To control the order of execution, use the `add_commands` and `add_python_packages` methods. These will be executed in the order they are added.\" So a system lib that a wheel needs at build time must go through .add_commands() chained before .add_python_packages().",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/image.py"
      },
      {
        "claim": "RTX4090 is a current, serverless-available GPU string",
        "detail": "Serverless today: T4 (16Gi), A10G (24Gi), RTX4090 (24Gi), RTX5090 (32Gi). H100, H200, A100-80, L40S, A6000 and others are dedicated on-demand only, reserved with `beam machine reserve --gpu <type>`. `beam machine list` prints live serverless availability and on-demand $/hr (doc snapshot shows RTX4090 ● ready, $0.66/hr on-demand). GpuType enum also accepts RTX5090, RTX6000Ada, RTXPro6000, B200, etc. `gpu=[\"T4\",\"A10G\",\"RTX4090\"]` is a priority-ordered fallback list. gpu_count>1 is gated: \"available by request only\" (gpu_count=1 is auto-set whenever gpu is non-empty, so the repo's explicit 1 is a no-op).",
        "source": "https://docs.beam.cloud/v2/environment/gpu"
      },
      {
        "claim": "Serverless price is per-second and additive: GPU + CPU cores + RAM",
        "detail": "RTX 4090 PCIE (24GB) $0.000191667/sec (= $0.69/hr). RTX 5090 $0.000303/sec, H100 PCIE $0.000986/sec, A100-80 SXM4 $0.000625/sec, L40S $0.000486/sec, A6000 $0.000227778/sec, H200 $0.001136/sec, B200 $0.001561/sec. CPU $0.0000125/sec per core (a \"core\" = 2 vCPU equivalent), RAM $0.0000021/sec per GiB. So process_cuda (RTX4090 + cpu=4 + 16Gi) ≈ $0.000275/sec ≈ $0.99/hr of container life; process_whisper / media_task_cuda (cpu=2 + 8Gi) ≈ $0.000234/sec ≈ $0.84/hr. T4 and A10G are not listed on the pricing page.",
        "source": "https://www.beam.cloud/pricing"
      },
      {
        "claim": "There is no cold-start charge, and scale-to-zero idle costs nothing but storage",
        "detail": "Charged for: on_start execution, your handler, and every keep_warm_seconds second. NOT charged for: \"Waiting for a machine to start\" and \"Pulling your container image\". Volumes are not billed as compute — free to 1 TB, then $0.021/GB/month; snapshots included. Billing is by the millisecond. Default keep-warm by type: endpoints/ASGI/realtime 180s, task queues 10s, pods 600s.",
        "source": "https://docs.beam.cloud/v2/resources/pricing-and-billing"
      },
      {
        "claim": "Cold-start composition and numbers",
        "detail": "Docs break a cold start into container start (\"typically under 1s\", custom runtime lazy-loading images from a distributed cache), image load (\"varies based on the size of your model and the dependencies you've added\"), and application start (your on_start, including moving weights onto the GPU). Beam's own published figure for itself is \"Cold Start: ~2–3 seconds\" (their provider comparison, methodology: 100 requests per provider over several days, workloads incl. Whisper and ffmpeg); the marketing site says \"Sub-second cold starts\". Per-task cold-start profiles are visible in the dashboard task breakdown. checkpoint_enabled=True snapshots memory after on_start and is supported on RTX4090, H100, A10G (snapshot takes up to 3 min to capture, 5 min to distribute; on failure it silently reverts to normal cold boots until you redeploy).",
        "source": "https://docs.beam.cloud/v2/topics/cold-start"
      },
      {
        "claim": "Queue depth limit: max_pending_tasks defaults to 100 and counts tasks IN FLIGHT, not merely waiting",
        "detail": "put() reads `tasksInFlight` and rejects when `tasksInFlight >= MaxPendingTasks`, returning ErrExceededTaskLimit → HTTP 429. So running tasks consume the same budget as queued ones; six queues each get their own 100.",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/abstractions/taskqueue/taskqueue.go"
      },
      {
        "claim": "A queued task expires after 2 hours by default — the queue-wait clock, separate from `timeout`",
        "detail": "`DefaultTaskQueueTaskTTL uint32 = 3600 * 2` is applied when task_policy.ttl == 0, and Expires = enqueue-time + TTL. The dispatcher sweeps in-flight tasks and, for any still UNCLAIMED past Expires, cancels it as TaskExpired (status EXPIRED). Raise it with task_policy=TaskPolicy(ttl=…), max 86400s (>0 and <24h). Note the docs state a different number — \"Tasks automatically timeout after 20 minutes if they haven't started running\".",
        "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/task/dispatch.go"
      },
      {
        "claim": "Concurrent-container caps are per plan, and they are small on the free tier",
        "detail": "Developer: 30 CPU containers / 5 GPU containers. Team ($89/mo): 1,000 CPU / 50 GPU. Growth: unlimited CPU / 1,000+ GPU. Exceeding it surfaces as `concurrency_limit_reached` or `cpu quota exceeded`. The open-source gateway also ships stubLimits of cpu 128000 millicores, memory 32768 MiB, maxReplicas 10, maxGpuCount 2 per stub — i.e. per-deployment max_containers above ~10 and memory above 32Gi may be clamped.",
        "source": "https://docs.beam.cloud/v2/resources/faq"
      },
      {
        "claim": "Payload size: no documented hard cap on the HTTP invoke path; ~20MB is the documented switch-to-bucket threshold",
        "detail": "Docs recommend a mounted bucket over base64 \"if you are sending large payloads (20+ MB)\". The open-source gateway registers no Echo BodyLimit middleware on the invoke route, but the gRPC path used by the SDK's `.put()` is capped by MaxRecvMsgSize/MaxSendMsgSize = 16 MB. This repo's payloads are small JSON, so this is a non-issue either way.",
        "source": "https://docs.beam.cloud/v2/endpoint/sending-file-payloads"
      },
      {
        "claim": "Secrets and env vars must be declared on the decorator or they are absent at runtime",
        "detail": "`beam secret create KEY VALUE` / `secret list|show|modify|delete`, then `@task_queue(secrets=[\"R2_ACCESS_KEY_ID\", …])` to inject them as environment variables; `env={\"K\":\"V\"}` for non-secret values. Secrets declared on the decorator are also visible to on_start. Explicitly: build-time `.with_envs()/.with_secrets()` on the Image do NOT carry into the runtime container — \"Runtime environment variables and secrets must be specified in the function decorator directly.\"",
        "source": "https://docs.beam.cloud/v2/environment/secrets"
      },
      {
        "claim": "Latest client version and install",
        "detail": "beam-client 0.2.207 on PyPI (requires_python >=3.8,<4.0). Install `uv tool install beam-client` (or `brew tap beam-cloud/beam && brew install beam` for the CLI alone); upgrade `uv tool upgrade beam-client`; `beam --version` to check. Credentials live in ~/.beam/config.ini.",
        "source": "https://docs.beam.cloud/v2/getting-started/installation"
      }
    ],
    "gotchas": [
      "BLOCKER — every `on_start=_on_start(pool)` in engine/beam_app.py will kill its container. Beam does not pickle or ship the callable; it records `f\"{module}:{func.__name__}\"` and the container does importlib.import_module + getattr. `_on_start(\"cuda\")` returns a closure named `_start`, so the config says `engine.beam_app:_start`, getattr fails, execute_lifecycle_method raises RunnerException, and the container exits before claiming a task. All three closures also share the name `_start`, so a single module-level `_start` could not disambiguate them. Fix: three module-level functions (`def on_start_cpu(): return _prepare(\"cpu\")` etc.) passed by reference. Nothing in the docs mentions this constraint — it is only visible in the SDK source. Note the same rule applies to `on_deploy`.",
      "BLOCKER — `retries=3` does NOT retry application exceptions, so two deliberate designs in engine/beam_app.py do not do what their comments say. The runner only asks for a retry when `retry_on_errors(retry_for, e)` is true, and that function is `any(err for err in errors if type(e) is err)` — an EXACT type match, not isinstance. With `retry_for` unset (as in all six decorators), a raised exception marks the task Error/FAILED and the gateway completes it; only TaskStatusRetry triggers retryTask. So (a) UploadValidationCallback's \"a failed post raises, which makes Beam retry the whole task\" is false — the upload stays stuck in uploaded_unverified forever, exactly the failure mode the docstring set out to prevent; (b) `_run_job`'s re-raise after `sink.report_failure` is a terminal failure, not a retry. To get retries you must list the exact classes, e.g. retry_for=[urllib.error.HTTPError, urllib.error.URLError, OSError] — `retry_for=[Exception]` will NOT catch a RuntimeError. `retries` on its own only covers container-level crashes (OOM/SIGKILL, detected via heartbeat loss). The running-tasks doc's claim that \"an application exception\" is retried three times contradicts the shipped code.",
      "BLOCKER — boto3 is in none of the three images. engine/storage/object_store.py imports boto3 lazily inside _build_client, so `ObjectStore.from_environment()` raises ImportError on first use in every handler (including validate_upload and media_task_cpu, which have no volume/readiness gate to fail first). Add boto3 (pinned) to _CPU_IMAGE, _CUDA_IMAGE and _WHISPER_IMAGE.",
      "BLOCKER — no `secrets=` or `env=` on any decorator, so every environment variable the workers read is missing. The handlers need R2_ENDPOINT_URL, R2_BUCKET, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY (engine/config.py raises ValueError listing whichever are absent), plus os.environ[\"HIDEVIDEO_API_BASE_URL\"] and os.environ[\"HIDEVIDEO_INTERNAL_API_TOKEN\"] (bare KeyError), plus optional HIDEVIDEO_WORKER_ID / HIDEVIDEO_MODEL_RELEASE. Create them with `beam secret create` and list them in secrets=[…] on all six queues (secrets reach on_start too, which _on_start needs for its ObjectStore).",
      "Six task queues means six `beam deploy` invocations, each with its own `--name` — and `app=\"hidevideo-cpu\"` does not supply that name. `app` only groups resources in the dashboard; the deployment name (and therefore the URL) comes from `--name` or the decorator's `name=`. With neither set, the name falls back to the working-directory name, so three cpu-profile queues deployed from the same repo would collide onto one deployment and overwrite each other. Give each function a distinct `name=` in the decorator (e.g. hidevideo-process-cpu, hidevideo-validate-upload, …) so CI cannot get it wrong, and keep those names stable — they are baked into the invoke URL.",
      "The GPU max_containers add up to 8 (2 media_task_cuda + 4 process_cuda + 2 process_whisper) but the Developer plan allows 5 concurrent GPU containers; you will hit `concurrency_limit_reached` under load with no signal in the task payload. Either move to the Team plan (50) or size the three GPU autoscalers to sum to ≤5. The three cpu queues sum to 24, inside the 30 CPU-container limit but only just — a burst that saturates cpu also starves nothing else, since GPU and CPU quotas are separate.",
      "The 2-hour default task TTL will silently expire real work. process_cuda has timeout=1800 and max_containers=4: a 100-task backlog (which is also exactly max_pending_tasks) drains in up to 100×1800/4 ≈ 12.5 h, so anything not started within 2 h is cancelled as EXPIRED, not FAILED. Set task_policy=TaskPolicy(ttl=…) up to the 86400s maximum, and make the Go reconciler treat EXPIRED as a terminal failure it can requeue — otherwise those jobs go quiet and only the sweeper notices.",
      "The Go dispatcher must handle HTTP 429 from the invoke POST. max_pending_tasks defaults to 100 and counts in-flight (running + queued) tasks, so a saturated cuda queue rejects enqueues with `{\"error\": …}` and no task_id. A dispatcher that only parses task_id out of a 200 will treat this as a malformed response rather than as backpressure; it deserves a retry with backoff (and, for the queue-full case specifically, leaving the job pending rather than failing it).",
      "The response key is `task_id` only. `id` appears in the GET /v2/task/{id} status body, never in the invoke response, so the Go dispatcher's `id` fallback is dead code — harmless, but do not rely on it. Conversely, avoid ever naming a handler kwarg `args` or `kwargs`: SerializeHttpPayload intercepts those two keys at the top level and re-interprets the payload. The current handlers (job_id, owner_id, video_id, input_key, config, attempt / upload_id, object_key, kind, expected_size / task_id, kind, params) are all safe.",
      "`Authorization: Basic [YOUR_AUTH_TOKEN]` appears in the task-queue docs' own curl example and will fail: the middleware does TrimPrefix(header, \"Bearer \") and then looks the remainder up as a token key, so \"Basic xyz\" is passed through verbatim and rejected. Bearer (what this repo already sends) is correct.",
      "ffmpeg is genuinely absent from all three images, so engine/core/ffmpeg_path.py falls through to the imageio-ffmpeg wheel's bundled binary for every re-encode, including media_task_cpu's compress/rescale. That works, but it is a static build with a narrower codec/filter set than a distro ffmpeg and it is not on PATH for anything that shells out by name. One line fixes it: Image(...).add_commands([\"apt-get update -y\", \"apt-get install -y ffmpeg\"]). Do it via .add_commands() rather than the constructor's commands= — constructor commands run AFTER python_packages.",
      "keep_warm_seconds=10 on the GPU queues is the right cost choice (keep-warm seconds are billed at the full RTX4090+CPU+RAM rate, ~$0.000275/s for process_cuda, so 300s of idle warmth per job would cost more than many jobs), but it means nearly every job pays a cold start: container start (<1s) + lazy image pull of a torch/ultralytics image + the on_start weight sync and GPU load. Two levers that do not raise idle cost: POST /warmup to the deployment the moment the control plane accepts a job (before the enqueue round-trip finishes), and checkpoint_enabled=True, which is supported on RTX4090 and snapshots memory after on_start — precisely the expensive part here. Beware that a checkpoint failure silently reverts to normal cold boots until you redeploy.",
      "Volume writes take up to 60 seconds to become visible to other containers. A CI job that runs `beam cp` for ~2GB of weights and then immediately deploys and invokes can have on_start's readiness gate fail on files it just uploaded — and because that gate raises, the failure mode is a crash-looping container, not a clean error. Put a verification step (`beam ls hidevideo-models-cuda`) plus a pause between the upload and the deploy, and make the readiness gate's error message name the missing artifacts.",
      "Three separate volumes (hidevideo-models-cpu/-cuda/-whisper) all mounted at /data/model_weights triples the stored bytes of any artifact shared between profiles. Volumes are shared across every app in the workspace by default, so one `hidevideo-models` volume mounted read-write by all six (with per-pool subdirectories) is both cheaper and simpler — there is no read-only mount for a Beam Volume, so the isolation the three-volume split buys is only against accidental writes, and only until someone mounts the wrong one. Storage is free to 1TB, so this is tidiness rather than money.",
      "process_cpu mounts a model volume and runs the readiness gate, but POOL_MODULES[\"cpu\"] is hide_video_2 / hide_image_1 / hide_image_2 / compress — the same no-weights work that validate_upload and media_task_cpu deliberately skip the gate for. If those modules really need no artifacts, dropping the volume and on_start from process_cpu removes an entire class of startup failure (and the crash-loop risk above) from the busiest queue.",
      "gpu_count=1 is redundant — the SDK sets gpu_count to 1 automatically whenever gpu is non-empty. Keep it if you like the explicitness, but know that any value >1 needs Beam to enable multi-GPU on the account by request, and the open-source gateway caps maxGpuCount at 2.",
      "The py-sdk reference page is materially behind the SDK for @task_queue: it omits app, gpu_count, on_start, autoscaler, task_policy, secrets, env, disks and pool from the Task Queue parameter list, states timeout default 180 (actually 3600), and documents an autoscaler field `max_tasks_per_container` that does not exist. Write the deployment guide against the SDK signature and the stub config that /v2/task/{id} echoes back, not that page."
    ],
    "unverified": [
      "Whether beam.cloud production behaves exactly like beta9 `main` on the code-derived points. Every fact I took from source — on_start's module:name serialization, retry_for's exact-type matching, the 7200s task TTL, the 429 on max_pending_tasks, `{\"task_id\": …}`, Bearer-only auth, stubLimits — comes from github.com/beam-cloud/beta9 (the open-source engine Beam's own docs point to as what runs the platform). The managed service could patch or lag any of these. The on_start and retry_for findings are worth confirming empirically with a `beam serve` run before the guide asserts them as platform behavior — both are cheap to test and both change what the code must look like.",
      "The exact hard cap on invoke payload size. Docs give only the ~20MB base64-vs-bucket recommendation; the open-source gateway sets no Echo body limit, and I could not find a documented edge/CDN limit. The 16MB figure I cite is the gRPC message size, which governs the SDK's .put(), not the HTTP POST path.",
      "Which of the two CLI auth forms is current. `beam configure default --token $BEAM_TOKEN` is what the official CI page prints; `beam config create [NAME] --token` is what the CLI reference and the SDK's click group define, and no `configure` command or alias exists in the SDK source. Both are official docs. I have not run either, so pick `beam config create default --token` and verify in a throwaway CI run.",
      "Realistic cold-start seconds for THESE images. Beam's ~2-3s figure and \"sub-second cold starts\" are their own published numbers, on their own workloads; the _CUDA_IMAGE (torch + torchvision + ultralytics + opencv) is a multi-GB image and the on_start syncs ~2GB of weights, neither of which those figures cover. The docs are explicit that image load time \"varies based on the size of your model and the dependencies you've added\" but give no scaling function. Measure it from the dashboard's per-task cold-start breakdown and put the measured number in the guide.",
      "Whether volume SIZE (as opposed to how much you read from it) worsens cold start. The docs only ever present volumes as a cold-start *optimization* versus downloading from the internet, and say nothing about a large volume costing mount time. The cost you can reason about is the bytes on_start actually reads over the network, not the volume's total size.",
      "Serverless per-second pricing for T4 and A10G — both are listed as serverless-available on the GPU page but neither appears on the pricing page. Also unverified: whether the GPU per-second rate is inclusive of some baseline CPU/RAM or strictly additive with the separately-listed CPU and RAM rates. I assumed additive (which is the pessimistic reading) in the cost figures below; confirm on a real invoice before quoting a per-job price to anyone.",
      "Whether old deployment versions keep serving indefinitely after a redeploy, or are reaped on some schedule. The versioning page documents that -vN URLs remain invokable and the keep-warm page warns you to explicitly stop old versions that have min_containers set (implying they stay alive), but no doc states a retention policy for inactive versions.",
      "The pinned wheels. torch==2.13.0, torchvision==0.28.0, ultralytics==8.4.14, openai-whisper==20250625 and pillow==12.3.0 all resolve on PyPI (torch/torchvision are also a consistent pairing); requests for opencv-python-headless==4.13.0.92, imageio-ffmpeg==0.6.0, numpy==2.0.2 and scipy==1.13.1 timed out rather than 404'd, so their existence is unconfirmed. Separately unverified: that the default CUDA wheels for torch 2.13 work against the RTX4090 host driver — the docs' snapshot (last verified 2026-07-30) puts that driver at 580.126.18 / max CUDA 13.0, which is permissive, but nvidia-smi in a container is the authoritative check."
    ],
    "cost": "\"Pure per-second consumption, additive across GPU + CPU cores + RAM, billed by the millisecond, with nothing charged for machine start or image pull (https://www.beam.cloud/pricing, https://docs.beam.cloud/v2/resources/pricing-and-billing). RTX 4090 is $0.000191667/sec ($0.69/hr); CPU is $0.0000125/sec per core, RAM $0.0000021/sec per GiB. So a running process_cuda container (RTX4090, cpu=4, memory=16Gi) costs 0.000191667 + 4×0.0000125 + 16×0.0000021 = $0.000275/sec ≈ $0.99/hr; process_whisper and media_task_cuda (cpu=2, 8Gi) ≈ $0.000234/sec ≈ $0.84/hr; a cpu-profile container (cpu=2, 4Gi, no GPU) ≈ $0.0000334/sec ≈ $0.12/hr — roughly 8× cheaper than the GPU pools, which is what makes the three-profile split pay for itself. What drives the bill is container LIFETIME, not task count: on_start (weight sync + GPU load) is billed, the handler is billed, and every keep_warm_seconds second after the last task is billed at the same full rate. Cold starts themselves are free (machine start and image pull are explicitly not charged), so keep_warm_seconds=10 on the GPU queues is the correct cost posture — 300s of warmth on process_cuda would add ~$0.083 of idle time per job, more than many jobs cost to run. Idle costs literally nothing: min_containers=0 everywhere means scale-to-zero is $0 of compute, and volumes are not billed as compute (free to 1TB, then $0.021/GB/month), so the ~6GB of model weights across three volumes is $0. The two ways this bill goes wrong: min_containers>0 anywhere (you pay ~$0.99/hr × 24 × 30 ≈ $712/mo for one always-on 4090), and forgetting to stop old deployment versions after a redeploy when min_containers is set — the docs warn about exactly that. Plan cost is separate and small: Developer $0/mo (5 concurrent GPU containers, which this config's max_containers already oversubscribe), Team $89/mo (50).\""
  },
  {
    "cost": "**Verified pricing, low-traffic HideVideo shape.**\n\nCloudflare zone (DNS + CDN + WAF): **Free plan $0/mo** — includes 1 rate limiting rule, 5 WAF custom rules, the Cloudflare Free Managed Ruleset, WebSockets on all plans. Pro adds 2 rate limiting rules / 20 custom rules / Cloudflare Managed + OWASP rulesets; Cloudflare's own plans page now redirects to developer-platform pricing and does not state the Pro monthly price (third-party sources say $20/mo — see `unverified`).\n\nWorkers (hosting the SPA + proxying /api and /ws):\n- Free: 100,000 requests/day, 10 ms CPU per invocation. **Static asset requests are free and unlimited on every plan, and asset storage costs nothing** — so the SPA itself is $0 forever. Only the `/api/*` and `/ws/*` requests that hit `run_worker_first` are billed/counted.\n- Workers Paid: **$5/mo minimum**, includes 10,000,000 requests + 30,000,000 CPU-ms; overage **$0.30 per additional million requests** and **$0.02 per additional million CPU-ms**. Subrequests from your Worker are not billed.\n- Recommendation: pay the $5. On Free, once you cross 100k requests/day the `run_worker_first` paths return **429** (assets keep serving), and one SSE stream or one WebSocket upgrade each count as a single request — so a handful of users with long-lived streams is fine, but a bot storm on /api/auth burns the daily budget and takes down the API while the site still loads. https://developers.cloudflare.com/workers/platform/pricing/ , https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/\n\nR2: free tier **10 GB-month storage, 1M Class A ops, 10M Class B ops, egress free**. Beyond: **$0.015/GB-month standard**, **Class A $4.50/million**, **Class B $0.36/million**, **egress $0**. Worked example: 50 GB of stored renders = 40 GB billable = **$0.60/mo**; 200k presigned GETs = Class B, inside the free 10M. https://developers.cloudflare.com/r2/pricing/\n\nRealistic monthly total for this system on Cloudflare: **$0 on pure free tiers, $5–6/mo as recommended** ($5 Workers Paid + ~$0.60 R2 over the free 10 GB). Cloudflare adds nothing per GB of video egress — the presigned-GET traffic leaves R2 free of charge. Fly and Supabase are billed separately and are not in this number.",
    "facts": [
      {
        "claim": "Cloudflare now tells new projects to use Workers, not Pages",
        "detail": "The Cloudflare Pages docs landing page carries the banner: \"Workers supports most Pages use cases and offers a broader feature set. It is Cloudflare's primary platform for building applications. Start new projects with Workers.\" Pages is not marked deprecated and keeps working, but it is not where the investment is. For HideVideo: build the SPA deployment as a Worker with static assets.",
        "source": "https://developers.cloudflare.com/pages/"
      },
      {
        "claim": "Workers vs Pages compatibility matrix exists and covers the features this repo uses",
        "detail": "`_headers` and `_redirects` are supported on both. Git integration is fuller on Pages (Workers is partial). `_routes.json` is a Pages concept; on Workers the equivalent is `assets.run_worker_first` and must be configured explicitly. Rate Limiting bindings, Cron Triggers, Queue consumers are Workers-only.",
        "source": "https://developers.cloudflare.com/workers/static-assets/migration-guides/migrate-from-pages/"
      },
      {
        "claim": "`_routes.json` is not the mechanism on Workers — `run_worker_first` is",
        "detail": "In `wrangler.jsonc`: `\"assets\": { \"directory\": \"./out\", \"binding\": \"ASSETS\", \"html_handling\": \"force-trailing-slash\", \"not_found_handling\": \"404-page\", \"run_worker_first\": [\"/api/*\", \"/ws/*\"] }`. `run_worker_first` accepts a boolean or an array of path patterns; a `!`-prefixed pattern excludes. Requires Wrangler >= 4.20.0. Paths not matched never reach your Worker code at all — they are served straight from the asset layer.",
        "source": "https://developers.cloudflare.com/workers/static-assets/routing/single-page-application/"
      },
      {
        "claim": "Exact `assets` keys and defaults in wrangler configuration",
        "detail": "`directory`, `binding`, `run_worker_first` (default `false`), `html_handling` (default `\"auto-trailing-slash\"`; also `force-trailing-slash`, `drop-trailing-slash`, `none`), `not_found_handling` (default `\"none\"`; also `single-page-application`, `404-page`).",
        "source": "https://developers.cloudflare.com/workers/wrangler/configuration/"
      },
      {
        "claim": "html_handling matches this repo's `trailingSlash: true` export exactly",
        "detail": "Default `auto-trailing-slash`: `folder/index.html` is served at `/folder/` (200) and `/folder` 307-redirects to `/folder/`. `force-trailing-slash` makes every canonical URL end in a slash. webapp/next.config.ts sets `trailingSlash: true` and the export is all `out/<route>/index.html`, so either the default or `force-trailing-slash` is correct. Use `not_found_handling: \"404-page\"` (the export contains `out/404.html`) — NOT `single-page-application`, since this is a multi-route SSG export, not a client-routed SPA.",
        "source": "https://developers.cloudflare.com/workers/static-assets/routing/advanced/html-handling/"
      },
      {
        "claim": "Attach the Worker to the public hostname with a Custom Domain, not a Route",
        "detail": "`\"routes\": [{ \"pattern\": \"hidevideo.pro\", \"custom_domain\": true }]`. Custom Domains are for when the Worker is the origin (this case) and support same-zone `fetch()` subrequests; Routes are for when an external origin sits behind the Worker and the docs state \"Routes cannot be the target of a same-zone `fetch()` call.\" Since the Worker fetches `https://<app>.fly.dev` (a different zone), either works, but Custom Domain is the documented fit and creates the DNS record for you.",
        "source": "https://developers.cloudflare.com/workers/configuration/routing/"
      },
      {
        "claim": "Origin Rules cannot do the /api and /ws split on any plan below Enterprise",
        "detail": "Origin Rules can override Host header, SNI, DNS record (resolved origin), and destination port — but the availability table gives Free/Pro/Business **only** the destination-port override. DNS-record override (the one that would send a path to another origin host) is Enterprise-only. Rule counts: Free 10, Pro 25, Business 50, Enterprise 300. So the pure-config path-to-another-origin approach is not available; the Worker proxy is the mechanism.",
        "source": "https://developers.cloudflare.com/rules/origin-rules/"
      },
      {
        "claim": "Snippets are also not an option here",
        "detail": "Snippets are available on Pro, Business, Enterprise — not Free. Limits: 5 ms execution, 2 MB memory, 32 KB package, 2/3/5 subrequests per request by plan. Too tight for a WebSocket proxy and unavailable on Free.",
        "source": "https://developers.cloudflare.com/rules/snippets/"
      },
      {
        "claim": "`_headers` file format and hard limits",
        "detail": "Plain text file named `_headers` in the assets directory (this repo writes `webapp/out/_headers`). Format: a URL pattern line, then indented `Name: value` lines. **Up to 100 header rules. Each line has a 2,000 character limit.** `!` prefix removes a header. A header applied twice is joined with a comma separator. One splat per URL pattern; one reference per placeholder.",
        "source": "https://developers.cloudflare.com/workers/static-assets/headers/"
      },
      {
        "claim": "`_headers` is NOT applied to responses your Worker generates",
        "detail": "Verbatim: \"Custom headers defined in the `_headers` file are not applied to responses generated by your Worker code, even if the request URL matches a rule defined in `_headers`.\" This explicitly includes the `assets.run_worker_first` case. Assets served directly by the asset layer DO get `_headers`; anything returned from your Worker (including `env.ASSETS.fetch()` results) does not.",
        "source": "https://developers.cloudflare.com/workers/static-assets/headers/"
      },
      {
        "claim": "This repo's generated CSP line is currently 778 characters with 9 script hashes",
        "detail": "Measured in /Users/user/hidevideo/webapp/out/_headers: longest line 778 chars, `grep -c sha256-` = 9, 10 HTML files in the export. Each additional distinct inline bootstrap adds roughly 55 chars (`'sha256-' + 44 base64 chars + space`), so there is headroom for about 22 more hashes before hitting the 2,000-char-per-line cap.",
        "source": "https://developers.cloudflare.com/workers/static-assets/headers/"
      },
      {
        "claim": "Static asset count and size limits",
        "detail": "25 MiB per individual file on all plans. 20,000 assets per Worker version on Free; 100,000 on paid plans (raised from 20,000 on 2025-09-04, and requires Wrangler >= 4.34.0 to actually use the higher ceiling).",
        "source": "https://developers.cloudflare.com/changelog/post/2025-09-02-increased-static-asset-limits/"
      },
      {
        "claim": "Static asset requests are free; only Worker invocations are billed",
        "detail": "\"Requests to static assets are free and unlimited.\" No storage cost for assets. Worker script invocations are billed at Workers pricing. Critical for `run_worker_first`: \"If you exceed your free tier request limits, these requests will receive a 429 (Too Many Requests) response instead of falling back to static asset serving.\"",
        "source": "https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/"
      },
      {
        "claim": "Workers platform limits relevant to SSE and WebSocket proxying",
        "detail": "Free: 100,000 requests/day (resets midnight UTC), 10 ms CPU per invocation. Paid: no request cap, 30 s CPU default and up to 5 min. Wall-clock duration: **no limit while the client stays connected** — long SSE and WebSocket connections are fine. Simultaneous open connections: 6 awaiting response headers per invocation (once headers arrive they stop counting). No enforced response-body size limit. Subrequests: 50/request Free, 10,000/request paid per the current limits page.",
        "source": "https://developers.cloudflare.com/workers/platform/limits/"
      },
      {
        "claim": "WebSockets must be enabled per zone and are on every plan",
        "detail": "Dashboard: Network → WebSockets → On (or API PATCH with `websockets: \"on\"`). \"WebSockets are supported on all Cloudflare plans.\" The upgrade request counts as a single HTTP request regardless of how many messages follow. Cloudflare enforces an idle timeout — it \"will close WebSocket connections that are idle\" when no data flows in either direction for a period — the value is not published for non-Enterprise plans; Enterprise can request a custom one. Cloudflare code releases can terminate existing connections, so the client must reconnect.",
        "source": "https://developers.cloudflare.com/network/websockets/"
      },
      {
        "claim": "WebSocket proxying in a Worker: the exact shape",
        "detail": "`const resp = await fetch(originUrl, { headers: { Upgrade: \"websocket\" }, ... })`; on a successful handshake the Response has a `webSocket` property. For a transparent proxy you return that Response (status 101) to the client. If you instead terminate and pump messages yourself, use `ws.accept({ allowHalfOpen: true })` — without it the automatic close behavior \"can interfere with WebSocket proxying, where a Worker sits between a client and a backend.\" Messages are capped at 32 MiB (33,554,432 bytes); larger closes the socket with code 1009. You cannot inspect data flowing over a pass-through WebSocket.",
        "source": "https://developers.cloudflare.com/workers/runtime-apis/websockets/"
      },
      {
        "claim": "Cloudflare's proxy read timeout is 125 s by default, with a 30 s write timeout",
        "detail": "Error 524 fires when \"the origin did not provide an HTTP response before the default 125 seconds\" Proxy Read Timeout; there is also a 30-second write timeout. Cloudflare's advice for requests over 125 s is to move them to a non-proxied subdomain. Enterprise can raise the 524 timeout to 6,000 s via Cache Rules or the zone-settings API. Practical rule for the SSE progress stream: emit a heartbeat comment or event every 15–30 s, well inside both windows.",
        "source": "https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-524/"
      },
      {
        "claim": "Cloudflare buffers a prefix of the response body by default, and that is now configurable",
        "detail": "As of 2026-01-27, Configuration Rules expose `request_body_buffering` (`standard` | `full` | `none`) and `response_body_buffering` (`standard` | `none`). Default is `standard`: \"Cloudflare can inspect a prefix of the response body for enabled functionality\" (WAF, Bot Management). `none` streams the body straight to the client with no inspection. Cloudflare warns that `none` \"may break security functionality that requires body inspection.\" The settings \"only take effect on zones running Cloudflare's latest CDN proxy.\" This is the lever to pull if the first SSE event arrives late.",
        "source": "https://developers.cloudflare.com/changelog/post/2026-01-27-body-buffering-settings/"
      },
      {
        "claim": "Workers stream `text/event-stream` responses without buffering",
        "detail": "A Worker that returns a Response whose body is a ReadableStream (which is what `return fetch(originRequest)` gives you) streams to the client as data becomes available; Cloudflare Workers have no effective limit on SSE response duration. Cloudflare's own SSE handlers send a `ping` event every 30 seconds specifically because long-running streams \"can be silently dropped by proxies.\"",
        "source": "https://developers.cloudflare.com/agents/api-reference/http-sse/"
      },
      {
        "claim": "R2 presigned URLs only work against the S3 endpoint, never a custom domain",
        "detail": "Supported presigned operations: GET, HEAD, PUT, DELETE (no POST/multipart-form). Expiry 1 second to 7 days (604,800 s). Verbatim: presigned URLs work with \"the S3 API domain (`<ACCOUNT_ID>.r2.cloudflarestorage.com`) and cannot be used with custom domains.\" For signed access on a custom domain you would need WAF HMAC token validation instead. So keep `HIDEVIDEO_BUCKET_ORIGIN` pointed at the `*.r2.cloudflarestorage.com` endpoint — which is exactly what the CSP `connect-src`/`img-src`/`media-src` in emit-headers.mjs already covers.",
        "source": "https://developers.cloudflare.com/r2/api/s3/presigned-urls/"
      },
      {
        "claim": "CORS is still required on the bucket even with a valid presigned URL",
        "detail": "\"Without a CORS policy, browser-based uploads and downloads using presigned URLs will fail, even though the presigned URL itself is valid.\" Fields: `AllowedOrigins`, `AllowedMethods`, `AllowedHeaders`, `ExposeHeaders`, `MaxAgeSeconds`. \"Origin values must match exactly\" — `scheme://host[:port]`, no trailing slash and no path component.",
        "source": "https://developers.cloudflare.com/r2/buckets/cors/"
      },
      {
        "claim": "Custom domains are the production answer for public R2 reads; r2.dev is not",
        "detail": "\"Public access through `r2.dev` subdomains is rate-limited and should only be used for development purposes.\" A custom domain \"allows you to use Cloudflare Cache to accelerate access to your R2 bucket\" and enables WAF custom rules, Bot Management and access controls; r2.dev enables none of those. Note the tension with the previous fact: presigned URLs require the S3 endpoint, so presigned GETs get no Cloudflare cache. Use a custom domain only for objects you are willing to make publicly readable.",
        "source": "https://developers.cloudflare.com/r2/buckets/public-buckets/"
      },
      {
        "claim": "Rate limiting rules: what you actually get per plan",
        "detail": "Number of rules: **Free 1, Pro 2, Business 5**, Enterprise-with-app-security 100. Counting characteristics: **Free and Pro can only count by IP**; Business/Enterprise add path, host, header, cookie, query, ASN, country. Counting periods: Free/Pro up to 1 minute (API values include 10, 60); Business/Enterprise up to 65,535 s. Free/Pro/Business \"cannot select a duration when using a challenge action — their rate limiting rule will always perform request throttling.\" Rules are zone-level; account-level rulesets are Enterprise. Rate limiting runs in the `http_ratelimit` phase, after custom rules.",
        "source": "https://developers.cloudflare.com/waf/rate-limiting-rules/"
      },
      {
        "claim": "WAF custom rules and managed rules on the cheap plans",
        "detail": "Custom rules: **Free 5**, Pro 20, Business 100, Enterprise 1,000; supported actions on Free/Pro/Business are \"All except Log\" (Block, Managed Challenge, JS Challenge, Skip are available). Managed rules: the **Cloudflare Free Managed Ruleset is available on all plans**; the Cloudflare Managed Ruleset and the OWASP Core Ruleset require Pro or above.",
        "source": "https://developers.cloudflare.com/waf/custom-rules/"
      },
      {
        "claim": "Concrete free-plan login protection for this app",
        "detail": "Spend the single Free rate limiting rule on the login POST, with a WAF custom rule as backup. Rate limiting rule expression: `(http.request.uri.path eq \"/api/auth/login\" and http.request.method eq \"POST\")`, characteristic IP, period 60, requests 10, action Block. Because Free counts by IP only and caps the period at 1 minute, this stops naive credential stuffing but not a distributed attempt. Note also: \"Cloudflare may count Workers subrequests on the same zone as separate requests, which will cause a rate limiting rule to trigger sooner than expected\" — exclude them with `cf.worker.upstream_zone` if you ever fetch back into your own zone (this design fetches fly.dev, so it does not apply).",
        "source": "https://developers.cloudflare.com/waf/rate-limiting-rules/best-practices/"
      },
      {
        "claim": "GitHub Actions deploy: cloudflare/wrangler-action, and a version discrepancy to be aware of",
        "detail": "Cloudflare's CI/CD docs page still shows `uses: cloudflare/wrangler-action@v3`. The action's own repository documents `uses: cloudflare/wrangler-action@v4` as current, and the GitHub releases API confirms **v4.0.0 published 2026-05-12** (latest v3 was v3.15.0, 2026-04-15). Pin `@v4` for a new project. Minimal workflow: `- uses: actions/checkout@v6` then `- uses: cloudflare/wrangler-action@v4` with `apiToken: ${{ secrets.CLOUDFLARE_API_TOKEN }}` and `accountId: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}`.",
        "source": "https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/"
      },
      {
        "claim": "How the deploy API token is scoped",
        "detail": "Dashboard → Account API tokens → Create Token → Permission policies → Custom → the **\"Edit Cloudflare Workers\"** template, which grants: Account · Account Settings (Read), Workers Scripts (Edit), Workers KV Storage (Edit), Workers R2 Storage (Edit); Zone · Workers Routes (Edit). Cloudflare's guidance is to scope it to the single account you deploy to and to narrow permissions further where possible — this project needs no KV, so drop Workers KV Storage; drop Workers R2 Storage too unless CI touches the bucket. Store the token as a repository secret, never in the repo: it \"gives access to deploy Workers on your account.\"",
        "source": "https://developers.cloudflare.com/fundamentals/api/reference/permissions/"
      }
    ],
    "gotchas": [
      "**The CSP will silently vanish if you ever serve assets through the Worker.** `_headers` applies only to responses the asset layer serves directly. The moment someone \"fixes\" routing by adding a catch-all Worker handler that calls `env.ASSETS.fetch(request)`, every security header emit-headers.mjs generates — the whole strict CSP with its script hashes — stops being sent, with no error and no build failure. Keep `run_worker_first` to exactly `[\"/api/*\", \"/ws/*\"]` and let the asset layer own `/`. Anything the Worker must return (an error page, a redirect) needs its headers set in code.",
      "**The 2,000-character-per-line cap on `_headers` sits directly on the CSP line, which is already 778 chars with 9 hashes.** Roughly 22 more inline-bootstrap hashes and it overflows. And the obvious workaround is a trap: `_headers` joins a repeated header \"with a comma separator\", and a browser treats a comma-separated CSP as *multiple policies that must all allow* the resource — so splitting the hash list across two rules would block every script rather than allow more. If you approach the cap, the fix is fewer distinct inline bootstraps (or moving the header into the Worker for HTML only, accepting the point above), not splitting the rule.",
      "**The Go WebSocket Origin check will reject every connection.** deploy/local-edge/proxy.inc forwards `Host: $http_host` verbatim, and the comment says the WS origin check \"compares the Host it is given against the Origin the browser sent\" — and asserts \"Cloudflare does the same in production.\" It does not. A Worker subrequest to `https://<app>.fly.dev/ws` carries `Host: <app>.fly.dev`; Workers derive the Host from the subrequest URL and you cannot spoof it to `hidevideo.pro`. The Origin header still says `https://hidevideo.pro`, so Host != Origin and the handshake is refused. Fix before cutover: compare Origin against a configured `HIDEVIDEO_ALLOWED_ORIGIN`, or have the Worker set `X-Forwarded-Host` and trust it only when a shared-secret header is present.",
      "**The public `*.fly.dev` hostname bypasses everything you configure at Cloudflare.** The one rate limiting rule on `/api/auth/login`, the WAF Free Managed Ruleset, and the 5 custom rules all live at the edge. `https://<app>.fly.dev/api/auth/login` is reachable directly and answers without any of it. Either bind the Go listener to a Fly private address and reach it over a Tunnel/private network, or require a long shared secret header on every request that the Worker injects and the Go app rejects when absent.",
      "**On the Workers Free plan an overage takes out your API while the site keeps loading.** Requests matching `run_worker_first` do not fall back to asset serving — they get a flat 429. So the SPA renders and every fetch fails, which reads as an app bug rather than a quota. A single SSE progress stream and a single WebSocket each count as one request against the 100k/day, so normal use is cheap, but any scripted hammering of `/api/auth` spends the budget. The $5 Workers Paid plan removes both the cap and the 10 ms CPU limit.",
      "**The strangler split cannot be expressed as configuration.** deploy/local-edge/nginx.conf routes `/api/export/` to Go or to the Python monolith *depending on the `resolution` query parameter*, plus a per-prefix list of cut-over routes. No Cloudflare rules product does query-param-based origin selection below Enterprise (DNS-record override in Origin Rules is Enterprise-only). This logic has to live in the Worker's JavaScript, and it has to be kept in step with `go/internal/httpapi/server.go` the same way the nginx location list is — the Worker is now a second copy of that list.",
      "**SSE can stall on the first event because of default response-body buffering.** `response_body_buffering: standard` means Cloudflare inspects a prefix of the body for WAF/Bot Management before releasing it. If the Go control plane's first progress event is small, it may sit in that prefix until more bytes arrive. Send an immediate padding comment (`: ` plus filler, then `\\n\\n`) as the first thing on the stream, or set `response_body_buffering: none` in a Configuration Rule scoped to `/api/*` streaming paths — accepting that WAF body inspection is then off for those paths.",
      "**Heartbeats are mandatory on both long-lived channels, for two different reasons.** SSE: the 125 s proxy read timeout (and 30 s write timeout) produce a 524, and Cloudflare's own SSE implementations ping every 30 s precisely because proxies drop silent streams. WebSocket: Cloudflare closes idle connections after an unpublished interval and its own code releases can terminate live connections. Ping every 15–30 s from the server, and make the browser client reconnect unconditionally on close — a dropped WS here is normal operation, not an error state.",
      "**R2's current CORS policy allows PUT only, so presigned GETs read from script will fail.** deploy/r2-cors-production.json lists `AllowedMethods: [\"PUT\"]` and `AllowedHeaders: [\"Content-Type\"]`. That covers the direct upload. It does not cover a presigned GET fetched with `fetch()`/XHR, or a `<video crossorigin>` element — those need `GET` and `HEAD` in AllowedMethods. Ranged video playback additionally needs `range` in AllowedHeaders and `Content-Range`, `Content-Length`, `Accept-Ranges` in ExposeHeaders (standard S3 practice; not spelled out in R2's CORS docs — see unverified). A plain top-level navigation or a `<video src>` without `crossorigin` is not a CORS request and works regardless, which is exactly why this gap can hide until someone adds an in-page preview.",
      "**Presigned URLs and Cloudflare's cache are mutually exclusive here.** Because presigned URLs only validate against `<ACCOUNT_ID>.r2.cloudflarestorage.com`, every result download is a Class B operation served from R2 with no edge cache and no WAF in front. Egress is free so it does not cost money, but it does cost latency, and it means the bucket endpoint — not your zone — absorbs any download hotspot. A custom domain would cache, but then access control has to become WAF HMAC validation instead of S3 presigning, which is a different signing implementation in the Go app.",
      "**Origin selection at the edge is the one thing Cloudflare will not sell you cheaply.** Coming from a mental model of \"DNS record plus path rules,\" the natural design here is Origin Rules — and the availability table gives Free/Pro/Business only the destination-*port* override. Do not plan around Origin Rules or Snippets (Pro+, 5 ms CPU); the Worker is the only mechanism at this price point, which means the proxy is code you own, test, and can break."
    ],
    "target": "Cloudflare (Workers with static assets serving the Next export at `/`, with `/api/*` and `/ws/*` proxied from the same Worker to the Go control plane on Fly), plus R2 for object storage",
    "unverified": [
      "**Where Workers execution sits relative to WAF custom rules and rate limiting rules.** I confirmed the WAF phase order (`http_request_firewall_custom` → `http_ratelimit` → `http_request_firewall_managed`) and that a terminating action stops the request, but I could not find a current official page that places Worker execution in that sequence — `/fundamentals/reference/traffic-sequence/` now 404s and the feature-interoperability page does not mention Workers. This matters: if rate limiting ran *after* the Worker, a blocked login attempt would still have been billed as a Worker request. My strong expectation from the phase model is that WAF and rate limiting run first, but treat it as unconfirmed and verify by watching Workers analytics while triggering the rule.",
      "**The exact Cloudflare WebSocket idle timeout for non-Enterprise plans.** The docs confirm a timeout exists and recommend keepalives, but publish no number. Do not put a specific figure in the guide; state the heartbeat requirement instead.",
      "**Whether Cloudflare honors `X-Accel-Buffering: no`.** No mention of this header appears anywhere in Cloudflare's documentation. It is an nginx directive; there is no evidence Cloudflare's proxy reads it. Do not tell someone to set it as the fix for SSE buffering — the documented lever is the Configuration Rules `response_body_buffering` setting.",
      "**Plan availability of the Configuration Rules body-buffering settings.** The changelog says they \"only take effect on zones running Cloudflare's latest CDN proxy\" and that Enterprise can request that proxy, but gives no Free/Pro/Business table. Whether a Free-plan zone can set `response_body_buffering: none` today is unconfirmed.",
      "**Whether a response that has already sent headers is exempt from the 125 s proxy read timeout.** The Error 524 page says nothing about streaming responses or WebSockets being exempt. In practice a streaming response resets the read timer per chunk, but the docs do not state it, so the safe guidance is heartbeats well under 100 s rather than a claim of exemption.",
      "**The official monthly price of the Cloudflare Pro zone plan.** `cloudflare.com/plans` now redirects to developer-platform pricing and `cloudflare.com/plans/pro/` lists features (20 WAF custom rules, OWASP + Cloudflare Managed rulesets, Super Bot Fight Mode) without a price. A third-party article dated 2026-08-22 says $20/mo Pro and $200/mo Business. Quote it as approximate or omit the figure.",
      "**The paid-plan subrequest limit.** The limits page as fetched today says 10,000 subrequests per request on paid plans (expandable), where the long-standing documented figure was 1,000. Irrelevant to a one-hop proxy, but do not repeat the number in a guide without re-reading the page.",
      "**R2 CORS specifics not covered by the CORS page:** maximum number of CORS rules per bucket, whether `\"*\"` is accepted in `AllowedOrigins`, and how Range requests / `Content-Range` interact with the policy. My Range-header recommendation is standard S3 practice, not something I confirmed in R2's docs.",
      "**Failure mode when `_headers` exceeds 100 rules or 2,000 chars on a line.** The docs state the limits but not whether the deploy is rejected, the offending rule dropped, or the line truncated. Worth testing deliberately before the CSP line grows, because a silently dropped CSP rule is the worst of the three outcomes.",
      "**Whether Cloudflare emits a duplicated `_headers` rule as one comma-joined header value.** The docs say values \"are joined with a comma separator.\" I did not verify the wire format, and the browser consequence for CSP specifically (comma = multiple policies, intersected) is my reading of the CSP spec rather than something Cloudflare documents. Either way, do not split a CSP across rules.",
      "**Cloudflare's request body size cap for the proxied `/api` paths.** The local nginx config sets `client_max_body_size 0` and notes \"Cloudflare will impose its own cap in production.\" I did not chase down the current per-plan upload limit for proxied requests. With uploads going browser-to-bucket this should not matter, but confirm before assuming any legacy through-the-API upload path still works."
    ]
  },
  {
    "target": "Data tier: Supabase Postgres + Cloudflare R2, as reached from a Fly.io Go 1.24/pgx control plane and from scale-to-zero Beam GPU workers",
    "facts": [
      {
        "claim": "Supabase direct connection: host, port, and what it is for",
        "detail": "`postgresql://postgres:[PASSWORD]@db.[PROJECT-REF].supabase.co:5432/postgres`. Docs: \"The direct connection string connects directly to your Postgres instance. It is ideal for persistent servers, such as virtual machines (VMs) and long-lasting containers.\" Supports every Postgres feature, including prepared statements and session state. IPv6-only by default: \"All Supabase databases provide a direct connection string that maps to an IPv6 address.\"",
        "source": "https://supabase.com/docs/guides/database/connecting-to-postgres"
      },
      {
        "claim": "Supabase shared pooler (Supavisor) SESSION mode: port 5432, IPv4",
        "detail": "`postgres://postgres.[PROJECT-REF]:[PASSWORD]@aws-[N]-[REGION].pooler.supabase.com:5432/postgres`. IPv4-only on all tiers (Free included). Session mode \"restricts the pooler, forcing it to grant an underlying direct connection exclusively to a single client connection\" — behaves like a direct connection, and \"unlike transaction mode, it supports prepared statements.\" I confirmed the hostname shape by DNS: `aws-0-us-east-1.pooler.supabase.com` and `aws-1-us-east-1.pooler.supabase.com` both resolve (A records to AWS ELBs; no AAAA record on either).",
        "source": "https://supabase.com/docs/guides/troubleshooting/supavisor-faq-YyP5tI"
      },
      {
        "claim": "Supabase shared pooler TRANSACTION mode: port 6543",
        "detail": "`...@aws-[N]-[REGION].pooler.supabase.com:6543/postgres`. \"Transaction mode does not support prepared statements. To avoid errors, turn off prepared statements for your connection library.\" Intended for \"serverless and edge functions requiring temporary connections.\"",
        "source": "https://supabase.com/docs/guides/database/connecting-to-postgres"
      },
      {
        "claim": "Session mode on port 6543 was removed in 2025 — 6543 is transaction-only now",
        "detail": "Supavisor deprecated session mode on port 6543 on February 28, 2025. Since then 6543 = transaction mode, 5432 = session mode (shared pooler) or direct (db.* host). Any guide still saying \"6543 with pool_mode=session\" is stale.",
        "source": "https://supabase.com/changelog/32755-supabase-connection-pooler-deprecating-session-mode-on-port-6543-on-february-28"
      },
      {
        "claim": "Dedicated Pooler (PgBouncer) is transaction-mode only",
        "detail": "Paid-tier `db.[PROJECT-REF].supabase.co:6543` runs PgBouncer, transaction mode only — \"session mode not available,\" prepared statements disabled. So it is also unusable for a session-level lock. Its `max pooler clients` budget is counted separately from Supavisor's.",
        "source": "https://supabase.com/docs/guides/database/connecting-to-postgres"
      },
      {
        "claim": "Transaction pooling releases the backend at COMMIT — which is exactly why pg_advisory_xact_lock is safe and pg_advisory_lock is not",
        "detail": "PgBouncer `pool_mode`: session = \"Server is released back to pool after client disconnects\"; transaction = \"Server is released back to pool after transaction finishes\"; statement = \"Server is released back to pool after query finishes.\" A transaction-scoped lock lives entirely inside the window where the client owns the backend; a session-scoped lock outlives it.",
        "source": "https://www.pgbouncer.org/config.html"
      },
      {
        "claim": "Session-level advisory locks are documented as NEVER supported under transaction pooling",
        "detail": "PgBouncer's SQL feature map, session vs transaction pooling: \"Session-level advisory locks: Yes / Never\". Also Never in transaction pooling: SET/RESET, LISTEN, WITH HOLD CURSOR, PREPARE/DEALLOCATE, temp tables with PRESERVE/DELETE ROWS. The page states transaction pooling \"breaks client expectations of the server by design.\"",
        "source": "https://www.pgbouncer.org/features.html"
      },
      {
        "claim": "Postgres semantics that make the failure silent: session advisory locks are re-entrant per session and survive rollback",
        "detail": "`pg_advisory_lock`/`pg_try_advisory_lock` are \"held until explicitly released or the session ends\", do not honour transaction semantics (survive ROLLBACK), and \"a lock can be acquired multiple times by its owning process; each lock request requires a corresponding unlock request before actual release.\" `pg_advisory_xact_lock`/`pg_try_advisory_xact_lock` are \"automatically released at the end of the transaction\" with no explicit unlock. `pg_advisory_unlock` returns false and raises an SQL warning if the lock was not held by that session.",
        "source": "https://www.postgresql.org/docs/current/functions-admin.html"
      },
      {
        "claim": "pgx v5 defaults to named prepared statements, which the transaction pooler rejects",
        "detail": "pgx v5.10.0 `conn.go`: `defaultQueryExecMode := QueryExecModeCacheStatement`. Doc comment: \"By default pgx automatically uses prepared statements. Prepared statements are incompatible with PgBouncer. This can be disabled by setting a different QueryExecMode... it may be preferable to use QueryExecModeExec or QueryExecModeSimpleProtocol.\"",
        "source": "https://pkg.go.dev/github.com/jackc/pgx/v5"
      },
      {
        "claim": "pgx accepts the exec mode and cache size as DSN query parameters (no code change needed)",
        "detail": "Verified in the vendored source at ~/go/pkg/mod/github.com/jackc/pgx/v5@v5.10.0/conn.go (ParseConfig doc, lines 224-236): `default_query_exec_mode` accepts \"cache_statement\" (default), \"cache_describe\", \"describe_exec\", \"exec\", \"simple_protocol\"; `statement_cache_capacity` (default 512); `description_cache_capacity` (default 512). Note `QueryExecModeDescribeExec` is explicitly documented as unsafe here: it \"may cause problems with connection poolers that switch the underlying connection between round trips.\"",
        "source": "https://pkg.go.dev/github.com/jackc/pgx/v5#ParseConfig"
      },
      {
        "claim": "pgx sslmode=verify-full with no sslrootcert falls back to the OS trust store — which will NOT work against Supabase",
        "detail": "In pgconn/config.go `configTLS`, `tlsConfig.RootCAs` is only populated when `sslrootcert` is set; `case \"verify-full\": tlsConfig.ServerName = host` and nothing else. With RootCAs nil, Go uses the system pool, so verify-full silently depends on public trust. pgx also supports `sslrootcert=system` (loads x509.SystemCertPool and forces sslmode to verify-full) and reads `PGSSLROOTCERT`/`PGSSLMODE` from the environment.",
        "source": "https://github.com/jackc/pgx/blob/master/pgconn/config.go"
      },
      {
        "claim": "Supabase's Postgres/pooler certificate is NOT publicly trusted — verified empirically today",
        "detail": "I ran the Postgres SSLRequest handshake against aws-0-us-east-1.pooler.supabase.com on both 5432 and 6543. Against the OS trust store: FAILED, `CERTIFICATE_VERIFY_FAILED: self signed certificate in certificate chain`. Leaf: CN=*.pooler.supabase.com, SAN = DNS:*.pooler.supabase.com, DNS:*.pooler.supabase.co, issued by CN=Supabase Intermediate 2021 CA. So sslmode=verify-full REQUIRES shipping the Supabase CA in the container image.",
        "source": "https://supabase.com/docs/guides/platform/ssl-enforcement"
      },
      {
        "claim": "The CA to bake into the image, with a fingerprint to pin in CI",
        "detail": "`curl -sS -o prod-ca-2021.crt https://supabase-downloads.s3-ap-southeast-1.amazonaws.com/prod/ssl/prod-ca-2021.crt` returns HTTP 200. Subject = Issuer = `/C=US/ST=Delware/L=New Castle/O=Supabase Inc/CN=Supabase Root 2021 CA` (self-signed root), notBefore Apr 28 2021, notAfter Apr 26 10:56:53 2031 GMT, SHA-256 fingerprint 80:70:25:AD:50:D4:ED:21:9D:2C:9C:7D:29:9C:00:4F:82:4E:B0:0C:F7:F6:5A:FE:F6:07:D0:7B:72:E6:CA:FA. I then re-ran the handshake with check_hostname=True, CERT_REQUIRED and this file as the only root: SUCCESS on both 5432 and 6543 (TLS 1.2). The dashboard path for the same file is Database Settings > SSL Configuration.",
        "source": "https://supabase.com/docs/guides/platform/ssl-enforcement"
      },
      {
        "claim": "Supabase's own migration guidance names the direct connection",
        "detail": "\"Use the direct connection string for single sessions or Postgres native commands. For example, database GUIs, client applications like pg_dump, migrations, backup-restore, or specifying connections for replication.\"",
        "source": "https://supabase.com/docs/guides/database/connecting-to-postgres"
      },
      {
        "claim": "Concrete DDL-through-transaction-pooler failure, documented in the wild",
        "detail": "`prisma migrate deploy` and Supabase CLI `db push` both fail over the transaction pooler because they internally execute `SET session_replication_role = 'replica'` — and SET is \"Never\" supported in transaction pooling. Any migration tool that sets a session GUC, or that wraps its run in a session-level lock, breaks the same way.",
        "source": "https://www.pgbouncer.org/features.html"
      },
      {
        "claim": "Connections per compute size (direct and pooler clients)",
        "detail": "Nano (Free) 60 direct / 200 pooler clients; Micro 60 / 200; Small 90 / 400; Medium 120 / 600; Large 160 / 800; XL 240 / 1,000; 2XL 380 / 1,500; 4XL 480 / 3,000; 8XL 490 / 6,000; 12XL 500 / 9,000; 16XL 500 / 12,000. \"Max pooler clients\" is counted separately for Supavisor and PgBouncer.",
        "source": "https://supabase.com/docs/guides/platform/compute-and-disk"
      },
      {
        "claim": "Supavisor pool size and client limit are dashboard settings, and the backend budget is shared across modes",
        "detail": "Dashboard > Database > Settings exposes \"Default Pool Size\" and \"Max Client Connections\". Pool size is per user+database+mode; if pool size is 30, Supavisor opens at most 30 backend connections and \"session and transaction modes can split these 30 connections... but combined cannot exceed 30.\" Supavisor does not pre-open the max pool size — it scales on demand.",
        "source": "https://supabase.com/docs/guides/troubleshooting/how-do-i-update-connection-pool-settings-in-my-dashboard-wAxTJ_"
      },
      {
        "claim": "Supabase's own pool-sizing rule of thumb",
        "detail": "\"If you are heavily using the PostgREST database API, you should be conscientious about raising your pool size past 40% of the Database Max Connections. Otherwise, you can commit 80% to the pool.\" Live view via `pg_stat_activity`.",
        "source": "https://supabase.com/docs/guides/database/connection-management"
      },
      {
        "claim": "IPv4 add-on price, if you choose the direct connection from Fly",
        "detail": "\"$0.0055 per hour ($4 per month).\" Applies per database; read replicas each get one and each is charged. Enabling it swaps the project's AAAA record for an A record — it is not dual-stack.",
        "source": "https://supabase.com/docs/guides/platform/manage-your-usage/ipv4"
      },
      {
        "claim": "R2 S3 endpoint form and region",
        "detail": "`https://<ACCOUNT_ID>.r2.cloudflarestorage.com`. Region must be `auto`; \"an empty value and us-east-1 will alias to the auto region.\" Jurisdictional variants: `https://<ACCOUNT_ID>.eu.r2.cloudflarestorage.com`, `.us.`, `.fedramp.`. Location Hints (`LocationConstraint` at bucket creation): wnam, enam, weur, eeur, apac, oc — best-effort placement, not residency.",
        "source": "https://developers.cloudflare.com/r2/api/s3/api/"
      },
      {
        "claim": "R2 scoped API tokens: permissions, scoping, and how the keys map",
        "detail": "Dashboard-created; two kinds — Account API tokens (Super Administrator only, valid until revoked) and User API tokens (inherit the user's permissions, die with the user). Permissions: Admin Read & Write, Admin Read only, Object Read & Write, Object Read only. Object-level permissions can be scoped to specific buckets. On creation you get Access Key ID = the token's `id`, and Secret Access Key = the SHA-256 hash of the token's `value`, shown once.",
        "source": "https://developers.cloudflare.com/r2/api/tokens/"
      },
      {
        "claim": "R2 temporary credentials: prefix/object-scoped, short-TTL keys derived from a parent token",
        "detail": "`POST https://api.cloudflare.com/client/v4/accounts/<ACCOUNT_ID>/r2/temp-access-credentials` with `Authorization: Bearer <PARENT_API_TOKEN>`; body `{bucket, parentAccessKeyId, permission, ttlSeconds, objects[], prefixes[]}`. `permission` enum: object-read-only, object-read-write, admin-read-only, admin-read-write. `parentAccessKeyId` is the R2 access key ID, not the API token. Response: `{accessKeyId, secretAccessKey, sessionToken}` — the session token must be passed as `X-Amz-Security-Token`. Can also be minted locally by signing a JWT with the parent secret.",
        "source": "https://developers.cloudflare.com/r2/examples/authenticate-r2-temp-credentials/"
      },
      {
        "claim": "R2 multipart limits",
        "detail": "Minimum part size 5 MiB (except the last part); maximum part size 5 GiB; \"all parts except the last must be the same size\"; maximum 10,000 parts. Max single-part upload 5 GiB; max multipart upload 4.995 TiB; max object size 5 TiB. Re-uploading the same part number replaces it — \"if a subsequent upload to the same part fails, the original part is lost and must be re-uploaded.\" Incomplete multipart uploads are aborted after 7 days by default.",
        "source": "https://developers.cloudflare.com/r2/objects/multipart-objects/"
      },
      {
        "claim": "Other R2 limits that matter for a result-object writer",
        "detail": "Object key length 1,024 bytes; custom metadata 8,192 bytes; unlimited objects and bytes per bucket; 1,000,000 buckets per account; bucket-management operations capped at 50/sec per bucket; \"maximum concurrent writes to the same object name (key): 1 per second\"; the Cloudflare REST API (not the S3 API) is limited to 1,200 requests per five minutes per account; `r2.dev` is rate-limited and not for production.",
        "source": "https://developers.cloudflare.com/r2/platform/limits/"
      },
      {
        "claim": "R2 presigned URLs: SigV4, 7-day ceiling, S3 host only",
        "detail": "AWS Signature Version 4; expiry \"from 1 second to 7 days\" (604,800 s max). Presignable: GET, HEAD, PUT, DELETE. \"POST (multipart form uploads via HTML forms) is not currently supported.\" Presigned URLs only work against `<ACCOUNT_ID>.r2.cloudflarestorage.com`, NOT custom domains. If you sign `ContentType`, an upload with a different content type gets 403.",
        "source": "https://developers.cloudflare.com/r2/api/s3/presigned-urls/"
      },
      {
        "claim": "R2 CORS: current JSON format and how to apply it",
        "detail": "A JSON array of rules: `[{\"AllowedOrigins\":[\"https://example.com\"],\"AllowedMethods\":[\"GET\",\"PUT\",\"HEAD\",\"DELETE\"],\"AllowedHeaders\":[\"Content-Type\"],\"ExposeHeaders\":[\"ETag\"],\"MaxAgeSeconds\":3600}]`. AllowedOrigins must be `scheme://host[:port]` with no path and must match the Origin header exactly. MaxAgeSeconds max 86,400. Apply via dashboard (Settings > CORS Policy), `npx wrangler r2 bucket cors set <BUCKET> --file cors.json`, or S3 PutBucketCors. Caveat: an expired presigned URL returns 403 with no CORS headers, so browser JS cannot read the error.",
        "source": "https://developers.cloudflare.com/r2/buckets/cors/"
      },
      {
        "claim": "R2 lifecycle rules: day granularity only, and delete latency on top",
        "detail": "Rule types: expiration by age-in-days or absolute date, transition to Infrequent Access, abort incomplete multipart uploads. \"Rules operate at day-level only (no hourly precision).\" Prefix filters supported. Max 1,000 rules per bucket. \"Objects will typically be removed from a bucket within 24 hours\" of becoming eligible. Objects stop being billable once deleted. Where an expiration and an IA transition land within 24 hours of each other, deletion wins.",
        "source": "https://developers.cloudflare.com/r2/buckets/object-lifecycles/"
      },
      {
        "claim": "Exact wrangler lifecycle/CORS command syntax",
        "detail": "`npx wrangler r2 bucket lifecycle add [BUCKET] [NAME] [PREFIX]` with `--expire-days`, `--expire-date`, `--ia-transition-days`, `--ia-transition-date`, `--abort-multipart-days`, `--jurisdiction/-J`, `--force/-y`. Also `lifecycle list [BUCKET]`, `lifecycle remove [BUCKET] --name <id>`, `lifecycle set [BUCKET] --file <json>` (--file required). CORS: `cors set [BUCKET] --file <json>` (required), `cors list [BUCKET]`, `cors delete [BUCKET]`. `r2 bucket create [NAME]` takes `--location`, `--storage-class/-s`, `--jurisdiction/-J`.",
        "source": "https://developers.cloudflare.com/workers/wrangler/commands/r2/"
      },
      {
        "claim": "R2 pricing, with the Class A/Class B split spelled out",
        "detail": "Standard storage $0.015/GB-month; Infrequent Access $0.010/GB-month. Class A $4.50/million (Standard), $9.00/million (IA). Class B $0.36/million (Standard), $0.90/million (IA). Egress: free. Free tier (Standard only): 10 GB-month storage, 1M Class A, 10M Class B per month. IA: 30-day minimum duration plus $0.01/GB retrieval. Class A includes PutObject, CopyObject, CreateMultipartUpload, UploadPart, UploadPartCopy, CompleteMultipartUpload, ListParts, ListObjects, ListMultipartUploads, PutBucketCors, PutBucketLifecycleConfiguration, LifecycleStorageTierTransition. Class B includes GetObject, HeadObject, HeadBucket, GetBucketCors, GetBucketLifecycleConfiguration. Free: DeleteObject, DeleteBucket, AbortMultipartUpload.",
        "source": "https://developers.cloudflare.com/r2/pricing/"
      },
      {
        "claim": "Supabase egress: what counts, and that pooler traffic is counted separately",
        "detail": "Egress covers Database, Auth, Storage, Edge Functions, Realtime and Log Drains. \"When using the shared connection pooler, we do not count database egress, as this would otherwise count double\" — it is billed as Shared Pooler Egress instead. Included: Free 5 GB; Pro and Team 250 GB. Overage $0.09/GB uncached, $0.03/GB cached.",
        "source": "https://supabase.com/docs/guides/platform/manage-your-usage/egress"
      },
      {
        "claim": "Supabase plan and compute pricing",
        "detail": "Free $0; Pro $25/mo; Team $599/mo; Enterprise custom. Pro/Team include $10/month of compute credits. Micro $10/mo (1 GB RAM, 60 direct connections); Small $15/mo (2 GB); Medium $60/mo (4 GB). Disk: 8 GB included on Pro/Team, $0.125/GB beyond; General Purpose disk includes 3,000 IOPS ($0.024 per extra IOPS) and 125 MB/s throughput ($0.095 per extra MB/s).",
        "source": "https://supabase.com/pricing"
      },
      {
        "claim": "Fly.io charges for the bytes your app sends to Supabase and R2; inbound is free",
        "detail": "Egress to the internet: $0.02/GB North America and Europe, $0.04/GB Asia Pacific/Oceania/South America, $0.12/GB Africa and India. Private cross-region transfer $0.006/$0.015/$0.050 per GB respectively. \"All inbound data transfer\" is free. Organizations created after 18 July 2024 use these granular rates.",
        "source": "https://fly.io/docs/about/pricing/"
      },
      {
        "claim": "Beam has no egress fees, and bills only while a task runs",
        "detail": "\"There are no egress or bandwidth fees on any plan.\" RTX 4090 PCIE $0.000191667/sec (≈$0.69/hr); CPU $0.0000125/sec per physical core (= 2 vCPU); RAM $0.0000021/sec per GiB. Volume storage included to 1 TB, then $0.021/GB-month. Billing is millisecond-granular for serverless; \"we don't charge for the time to spin up a server,\" only for loading your application code. $30 free credit per month.",
        "source": "https://www.beam.cloud/pricing"
      },
      {
        "claim": "Beam secret mechanics, for the R2 credentials the workers do need",
        "detail": "`beam secret create <KEY> <VALUE>`, consumed via the decorator's `secrets=[...]` list and read from `os.environ`; also passable to an `on_start` function. Secrets can be scoped globally to all apps or to one app. Special characters need escaping (`a$b` -> `a\\$b`). Injected at container runtime.",
        "source": "https://docs.beam.cloud/v2/environment/secrets"
      }
    ],
    "gotchas": [
      "THE SILENT BUG, precisely. `go/internal/jobs/lease.go` takes `pool.Acquire(ctx)` then `select pg_try_advisory_lock(884220)`, holds it across many transactions, and releases with `pg_advisory_unlock`. Point DATABASE_URL at port 6543 and this breaks in two ways that both return success. (a) The backend goes back to Supavisor's pool the moment the implicit transaction around the SELECT commits, so `pg_advisory_unlock` at the end of the sweep very likely runs on a *different* backend: it returns false, Postgres logs a warning your code discards (`_, _ =`), and the lock leaks on the original backend until Supavisor recycles it. (b) Worse, because session advisory locks are re-entrant *per session*, another instance's `pg_try_advisory_lock` routed onto that same leaked backend returns TRUE — two or more reconcilers sweep concurrently while every health signal says the lease is working. Nothing errors, nothing logs. Use session mode (5432) or the direct connection for DATABASE_URL, and never 6543.",
      "The three `pg_advisory_xact_lock` call sites (desktopauth/postgres.go:158, uploads/uploads.go:210, jobs/create.go:79) are fine through any pooler mode — the backend is assigned to the client for the whole transaction and the lock is released at COMMIT either way. Do not let a blanket 'advisory locks break through poolers' rule push you into rewriting those; the split is session-scoped vs transaction-scoped, not 'advisory locks'.",
      "pgx's default `QueryExecModeCacheStatement` breaks on 6543 too, so if anyone ever tries the transaction pooler they will hit noisy prepared-statement errors *before* they notice the silent lock bug — and the temptation is to 'fix' it by appending `default_query_exec_mode=exec` to the DSN, which silences the loud symptom and leaves the dangerous one. If a DSN in your deploy config contains both `:6543` and `default_query_exec_mode`, treat that as a bug, not a configuration.",
      "Do not use `QueryExecModeDescribeExec` as the pooler workaround: pgx's own docs say it takes two round trips and \"may cause problems with connection poolers that switch the underlying connection between round trips.\" On session mode you want the default `cache_statement` anyway.",
      "Direct connection is IPv6-only. From Fly that is a real risk, not a theoretical one — Fly has had regional IPv6 egress outages (fra lost public IPv6 egress around 2026-05-06). Either pay $4/mo for the IPv4 add-on (which swaps AAAA for A, so it is one or the other, not dual-stack) or use the IPv4-only session pooler at 5432. The session pooler is the cheaper and more robust choice here and preserves the session lock.",
      "verify-full against Supabase does NOT work from a bare container. The chain is Supabase Root 2021 CA (self-signed) -> Supabase Intermediate 2021 CA -> *.pooler.supabase.com; I confirmed the OS trust store rejects it. Your config.go already demands both `sslmode=verify-full` and a non-empty `PGSSLROOTCERT`, which is correct — the deployment guide's job is making sure prod-ca-2021.crt is actually COPYed into the image and the path matches. If PGSSLROOTCERT were dropped, pgx would fall back to the system pool and fail closed at connect time rather than silently downgrade, which is the good failure — but only because verify-full is pinned; `sslmode=require` with no root cert skips verification entirely.",
      "Root CA expiry is a scheduled outage: Supabase Root 2021 CA is valid to 2031-04-26. Pin the SHA-256 fingerprint in CI so a swapped file is caught, and put the expiry somewhere a human will see it.",
      "If you switch DATABASE_URL between the direct host and the pooler host, verify-full re-checks the hostname against the SAN. The pooler leaf covers only `*.pooler.supabase.com` and `*.pooler.supabase.co` — same CA, different SAN from `db.<ref>.supabase.co`. Both verify under prod-ca-2021.crt, but a `host=` that does not match what you connect to fails on ServerName, and the error looks like a cert problem rather than a config typo.",
      "Alembic: run migrations on the direct connection or session mode, never 6543. Your repo already has a separate MIGRATION_DATABASE_URL, so use it — this is the one place where paying for the IPv4 add-on is not needed either, since CI is not a scale-to-zero fleet and session mode handles DDL fine. Two specific hazards through a transaction pooler: any `SET`/session GUC in a migration or in the tool itself is 'Never' supported (this is exactly what breaks `prisma migrate deploy` and `supabase db push`), and a migration that takes a session-level lock to serialize concurrent runners will appear to succeed while serializing nothing.",
      "Connection budget math: `cfg.MaxConns = 8` in db.go, times N Fly instances, plus the Python app's 5+2 per process, all draw on the same Supavisor pool size — and in session mode each of those 8 Go connections pins one backend connection for as long as it is open, not just while querying. On Nano/Micro (60 direct) with Supabase's own advice to stay under 40-80% of max connections, four Go instances at MaxConns=8 is already 32 backends before Python. `MinConns = 0` plus `MaxConnIdleTime = 5m` helps a lot here; keep it. Also note session and transaction mode share one pool-size budget, so a stray 6543 client steals from the same 30.",
      "Giving the GPU workers no DATABASE_URL is the right call, and the numbers back it: six @task_queue deployments that scale to zero mean connection count tracks concurrent GPU tasks, and each cold container would open a fresh pool against a 60-direct/200-pooler-client budget. Twenty concurrent whisper tasks with a modest pool of 5 is 100 connections — past Nano's 200 pooler clients only in aggregate, but far past 60 direct, and it would evict the control plane rather than degrade gracefully. Scale-to-zero also means no warm pool to reuse: every burst pays full connection setup including the TLS handshake. Keep the workers talking HTTP to the Go control plane and let the control plane own the only pool.",
      "The workers do still need R2 credentials, and that is the credential to scope hard. Prefer having the Go control plane mint temporary credentials (`ttlSeconds`, `prefixes`/`objects`, `object-read-write`) per task over baking a long-lived Object Read & Write token into `beam secret create` — a Beam secret is a static key in six deployments' environments with no expiry. If you do use a static token, scope it to the one bucket and to Object Read & Write, never Admin.",
      "R2 lifecycle cannot express '24-hour retention'. Day-level granularity plus 'typically removed within 24 hours' of eligibility means a 1-day rule deletes somewhere in the 24-48h range, not at 24h. If the 24-hour retention is a promise to users rather than a housekeeping preference, enforce it in the app (the reconciler already sweeps) and use the lifecycle rule as the backstop. Note DeleteObject is a free operation, so app-side deletion costs nothing in ops.",
      "Browser-to-bucket multipart needs three things aligned that are easy to get wrong separately: presigned PUT per part (POST form uploads are not supported at all), `ExposeHeaders: [\"ETag\"]` in the CORS rule or the browser cannot read the ETags it must send to CompleteMultipartUpload, and parts of identical size except the last with a 5 MiB floor. Presigned URLs also only work on the `<ACCOUNT_ID>.r2.cloudflarestorage.com` host — if the CSP/proxy story pushes uploads through a custom domain, presigning stops working entirely.",
      "Presigned URL expiry is capped at 7 days by SigV4 and R2 enforces it. Anything longer fails at signing time, not at use time. Keep the TTLs short anyway: an expired URL returns 403 *without* CORS headers, so the browser sees an opaque network error rather than your message — build the retry/refresh path in the client rather than relying on a readable error.",
      "'Maximum concurrent writes to the same object name: 1 per second' will bite a reconciler that retries a result write, or two workers racing on the same derived key. Make result keys unique per attempt rather than overwriting a canonical key.",
      "Egress is billed twice on the Fly->Supabase leg and zero times on the R2 legs. Every row the Go app reads costs Fly $0.02/GB outbound on the request side and Supabase Shared Pooler Egress on the response side (250 GB included on Pro, then $0.09/GB). Meanwhile Beam charges no egress and R2 charges no egress, so the browser-to-bucket and worker-to-bucket paths are genuinely free of transfer cost. That inverts the usual instinct: it is chatty SQL, not the video bytes, that shows up on the bill.",
      "Supabase's compute credits are a trap for cost estimates: Pro is $25/mo including only $10 of compute credit, so Micro is covered but Small ($15) and Medium ($60) bill the difference on top of the $25. And the IPv4 add-on is billed hourly in arrears per database *including each read replica*."
    ],
    "unverified": [
      "No Supabase document anywhere I searched states what happens to advisory locks through Supavisor — the word 'advisory' does not appear on the connecting-to-postgres page (I asked for a verbatim quote and confirmed its absence). The transaction-mode breakage for session-level locks is documented for PgBouncer, whose feature map says 'Session-level advisory locks: Never'. Supavisor is a different implementation (Elixir), so the *mechanism* is inferred from pool semantics plus Postgres lock semantics rather than read off Supavisor's docs. The conclusion is sound and I would bet the guide on it, but the specific re-entrancy failure mode (instance B's pg_try_advisory_lock returning true on a backend where instance A leaked the lock) is my reasoning from documented Postgres re-entrancy, not something a vendor doc spells out. I did not test it against a live Supabase project.",
      "One earlier fetch summary claimed the connecting-to-postgres page says transaction mode does not support 'session-level state and advisory locks'. A targeted verbatim re-read of the same page contradicted that — it only says prepared statements. Treat the advisory-lock claim as NOT sourced to Supabase, and do not cite that URL for it in the guide.",
      "Supavisor's default pool size value. The dashboard exposes 'Default Pool Size' and 'Max Client Connections' but I could not find the shipped default number in the docs. Read it off the project's own dashboard before doing the connection-budget arithmetic.",
      "Whether Supavisor session mode has a client-idle timeout that could drop a client connection mid-sweep and thereby silently release the session lock. Docs mention a ~1 minute *queueing* window for clients waiting on a slot, which is a different thing. I found no documented idle-client timeout. This matters: a long reconciler sweep on a session-mode pooler connection assumes the pooler holds the client link open indefinitely. Worth testing empirically with a sweep longer than your slowest realistic pass, and worth making the sweep re-check the lock rather than assuming it.",
      "I verified the cert chain only for the pooler host (aws-0-us-east-1.pooler.supabase.com, ports 5432 and 6543). I did not verify the direct-connection host db.<ref>.supabase.co because that needs a real project ref. Docs say the same CA covers both; the SAN will differ. Confirm with the SSLRequest probe against your own project before pinning anything.",
      "Min/max for R2 `ttlSeconds` on temporary credentials. The docs show 900 in the example and one third-party source says the default is 1 hour; Cloudflare's own reference page did not render the constraint table for me. Check the API error response empirically before hardcoding a TTL near any boundary.",
      "Whether Beam's `@task_queue` decorator takes `secrets=[...]` identically to `@function` and `@endpoint`. The secrets page only demonstrates the latter two. Almost certainly the same parameter, but the guide should not print a `@task_queue(secrets=[...])` snippet as verified.",
      "R2 pricing 'Egress: Free' is stated for direct R2 access. I did not verify the interaction with serving through a custom domain / Cloudflare CDN, or whether any Cloudflare-side charge applies on that path.",
      "Supabase Team plan price and the compute credit amount come from the rendered pricing page rather than a stable docs URL. Re-check at deploy time; Supabase reprices more often than it re-documents.",
      "I did not verify current Fly.io Machine CPU/RAM pricing or whether a Fly-to-Supabase path could use private networking to get the cheaper $0.006/GB rate (it cannot, Supabase is not on Fly's private network — but I did not confirm there is no peering arrangement)."
    ],
    "cost": "Shape: the data tier is close to free at this scale, and the two things that could make it expensive are both avoidable by design.\n\nR2 (https://developers.cloudflare.com/r2/pricing/) — storage $0.015/GB-month Standard, $0.010 Infrequent Access; Class A (writes, lists, every UploadPart and CompleteMultipartUpload) $4.50/million; Class B (GetObject, HeadObject) $0.36/million; egress FREE. Free tier: 10 GB-month, 1M Class A, 10M Class B. Because the app writes result objects with 24-hour retention, storage is a rolling window, not a growing total: 24h of derived artifacts is what you pay for, so at even 500 GB/day of churn that is ~$0.25/day of storage. What actually drives R2 spend is Class A operations from multipart — a 5 GiB upload at the 5 MiB floor is 1,024 UploadPart calls plus Create and Complete, i.e. ~1,026 Class A ops (~$0.0046) for ONE upload. Using larger parts (64 MiB puts the same file at 80 parts) cuts that ~13x. Deletes are free, so app-side cleanup costs nothing. IA is a trap for 24-hour artifacts: 30-day minimum duration plus $0.01/GB retrieval means you would pay 30 days of storage for objects that live one day.\n\nSupabase (https://supabase.com/pricing, https://supabase.com/docs/guides/platform/manage-your-usage/egress) — Pro $25/mo including $10 of compute credit; Micro $10/mo is covered, Small $15 and Medium $60 bill the difference on top. 250 GB egress included, then $0.09/GB uncached; pooler traffic bills as Shared Pooler Egress instead of database egress so it is not double-counted. Disk 8 GB included, $0.125/GB beyond. Optional IPv4 add-on $0.0055/hr = $4/mo per database, per replica.\n\nFly (https://fly.io/docs/about/pricing/) — outbound $0.02/GB in NA/EU, inbound free. This is the one leg where bytes are billed on both ends: the Go app's queries cost Fly egress on the way out and Supabase egress on the way back. Chatty SQL and oversized SELECTs are the real bill driver in the data tier, not media.\n\nBeam (https://www.beam.cloud/pricing) — no egress or bandwidth fees on any plan, millisecond billing, RTX 4090 at $0.000191667/sec (~$0.69/hr) only while a task executes, volume storage included to 1 TB. Combined with R2's free egress, the worker-to-bucket and browser-to-bucket paths carry zero transfer cost, which is why keeping video bytes off the Fly-Supabase leg is worth architecting for.\n\nNet: expect the data tier to sit near $25-30/mo (Pro + Micro, R2 inside free tier) unless multipart part sizes are left at the 5 MiB floor or the control plane starts pulling large result sets over the pooler."
  }
]

Your job is to find what is MISSING or WRONG, not to summarise. Answer:
1. Which questions were answered vaguely or with a fact that looks remembered rather than cited?
2. What does this specific architecture need that nobody asked about? Think about the seams:
   who holds which secret, what the first deploy order has to be (migrations before the Go
   rollout, weights in the volume before the first job), what breaks if one piece is deployed and
   another is not, how a rollback works when the schema moved, and how someone verifies the whole
   thing end to end the first time.
3. Where do two researchers contradict each other?
4. What is the single most likely way a person following this guide gets stuck?

Use ToolSearch to load WebSearch and WebFetch and go verify the two or three most important gaps
yourself rather than only listing them.
````
