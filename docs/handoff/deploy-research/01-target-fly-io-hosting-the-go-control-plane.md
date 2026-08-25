# TARGET: Fly.io, hosting the Go control plane.

- **Group:** `deploy-research` (workflow run `wf_cf827926-25f`)
- **Agent id:** `a2b5733e5e5b3fd36`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 159
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_cf827926-25f/agent-a2b5733e5e5b3fd36.jsonl`
- **Superseded attempts** (same task, retried): `a7018c1ba9b645b4c`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `fetch.sh`
- `md.sh`

## What it returned

```json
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
      "detail": "[deploy] release_command = \"...\" \u2014 runs in a temporary Machine on the newly built image, once per deploy attempt, BEFORE any deployed Machines are created or updated. Replaces CMD but NOT ENTRYPOINT. Inherits env, secrets and network; gets no volumes; filesystem changes don't persist; Machine destroyed after. Non-zero exit stops the deploy. Default timeout 5 minutes, override with `release_command_timeout = \"10m\"` or `fly deploy --release-command-timeout=10m`. RELEASE_COMMAND=1 is set in that Machine. Size inherited from the largest Machine in the default process group; override with [deploy.release_command_vm] { size, memory }. Also in [deploy]: strategy (rolling default | immediate | canary | bluegreen), max_unavailable (default 0.33), wait_timeout (\"10m\").",
      "source": "https://fly.io/docs/reference/configuration/"
    },
    {
      "claim": "Secrets: runtime only, and setting one restarts every Machine",
      "detail": "`fly secrets set [flags] NAME=VALUE NAME=VALUE ...` \u2014 \"sets one or more app secrets, then updates each Machine belonging to that Fly App. This involves a restart of the Machine and a consequent reset of its ephemeral file system.\" `--stage` sets the vault value but skips the Machine update (applied on next `fly deploy` or `fly secrets deploy`). Also `fly secrets list` (name + digest only, never values), `fly secrets unset A B`, `fly secrets deploy`. Flags on set/import: -a, -c, --detach, --dns-checks (default true), --stage. Secrets are \"available as environment variables at runtime on every Machine\" \u2014 NOT at build time. Secrets take precedence over [env] with the same name.",
      "source": "https://fly.io/docs/apps/secrets/"
    },
    {
      "claim": "Setting many secrets at once from a file",
      "detail": "`fly secrets import` \u2014 \"Set one or more encrypted secrets for an application. Values are read from stdin as NAME=VALUE pairs.\" Usage: `fly secrets import [flags]`, so `fly secrets import < .env.production` (or `cat secrets.env | fly secrets import --stage`). Same flags as set (-a, -c, --detach, --dns-checks, --stage).",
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
      "claim": "Fly removed TCP idle-timeout killing in Sept 2023 \u2014 long-lived connections are not torn down for inactivity at the TCP layer",
      "detail": "Fly staff (jerome, 2023-09-01): \"We've removed our idle timeout detection -> closing mechanism for TCP connections... long-lived connections won't be closed anymore when there's no read/write activity happening on them. This is particularly useful for database connections that go through our proxy, but also for websockets and long-polling requests.\" Same post states the edge concurrency cap: \"That limit is presently set at 2048 concurrent connections per edge per app.\" Drops are visible as metrics fly_edge_tcp_connections_drop_count and fly_edge_tcp_rate_limited_count.",
      "source": "https://community.fly.io/t/tcp-idle-timeouts-restrictions-have-been-removed/15160"
    },
    {
      "claim": "There IS a configurable HTTP idle timeout key, in seconds",
      "detail": "[http_service.http_options] idle_timeout = 600 (and the equivalent [services.ports.http_options] idle_timeout). flyctl/fly-go types it as `IdleTimeout *uint32 `toml:\"idle_timeout\"`` alongside an undocumented `HeadersReadTimeout *uint32` and `Compress *bool`. Docs give only the example value 600 and the sentence \"Configure an idle-timeout for connections to your app\" \u2014 no default, no max is published.",
      "source": "https://fly.io/docs/reference/configuration/"
    },
    {
      "claim": "fly-proxy CAN stop/suspend a Machine that still has open WebSockets \u2014 it now just warns the client first",
      "detail": "Fly staff (pavel, 2026-04-09): \"fly-proxy will now send a WebSocket GoAway close frame to all open WebSocket connections before a Machine is stopped or suspended. This gives clients a signal to reconnect elsewhere rather than being left hanging.\" And on the shutdown sequence: \"when a stop or suspend is triggered, fly-proxy soft-cordons the Machine first and then waits a brief period before actually issuing the stop/suspend command. By that point, any in-flight short-lived HTTP requests have likely already completed.\" Pre-change behaviour with auto_stop_machines=stop relied on the app catching the kill signal itself.",
      "source": "https://community.fly.io/t/fly-proxy-now-gracefully-terminates-websocket-connections-before-stopping-suspending-a-machine/27544"
    },
    {
      "claim": "A background ticker is INVISIBLE to autostop \u2014 this is documented explicitly",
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
      "detail": "\"The Fly Proxy's stop loop runs every few minutes and stops at most one Machine per region per pass.\" Multiple Machines in a region: excess = num_machines \u2212 (num_machines_over_soft_limit + 1); if excess >= 1 it stops/suspends exactly one. Single Machine in a region: \"the proxy checks if the Machine has any traffic; if the Machine has no traffic (a load of 0), then the proxy stops or suspends the Machine.\" Autostop/autostart never creates or destroys Machines. When it stops one it honours your kill_signal / kill_timeout.",
      "source": "https://fly.io/docs/reference/fly-proxy-autostop-autostart/"
    },
    {
      "claim": "The two supported patterns for background work, verbatim",
      "detail": "Pattern A \u2014 turn autostop off: `[http_service] auto_stop_machines = \"off\"` + `auto_start_machines = true`, and handle drain in-app. \"With autostop off, the proxy never stops your machines for being idle... You're paying for every machine 24/7.\" Pattern B \u2014 split process groups: `[processes] web = \"...\" / worker = \"...\"` and put `processes = [\"web\"]` on [http_service]; \"The worker process group has no [http_service] attached, so the proxy never touches its machines.\" Scale with `fly scale count web=2 worker=1`.",
      "source": "https://fly.io/docs/blueprints/long-running-tasks/"
    },
    {
      "claim": "Shutdown signal and drain window",
      "detail": "Blueprint table: kill_signal default SIGTERM (also SIGQUIT, SIGUSR1, SIGUSR2, SIGKILL, SIGSTOP), kill_timeout default 5s, max 300s. \"PID 1 receives the signal. In a Docker container running your app directly, that's your process. In a container running a shell wrapper (CMD [\\\"sh\\\", \\\"-c\\\", \\\"...\\\"]), the shell is PID 1 and SIGTERM doesn't propagate. Use the exec form: CMD [\\\"myapp\\\"].\" Sequence per the config reference: send kill_signal to the main process, wait up to kill_timeout, then send SIGTERM unconditionally. Applies to `fly deploy`, `fly machine stop`, and auto_stop_machines.",
      "source": "https://fly.io/docs/blueprints/long-running-tasks/"
    },
    {
      "claim": "suspend has hard constraints that disqualify it for a token/cookie-validating app",
      "detail": "\"Machines must have 4 GB of RAM or less. Swap and schedules are not supported. Machines updated before June 20, 2024 cannot be suspended. Suspend is not durable. Fly does not guarantee that a suspended machine will resume... Treat suspend as a faster version of stop, not a guaranteed warm restart. A few log lines may be lost across a suspend/resume cycle, and the system clock can take a second or two to re-synchronize after resume.\" The troubleshooting page adds: \"When a Machine resumes from suspend, the system clock is wrong for a brief period\" \u2014 which breaks JWT validation, cron, cache TTLs and certificate validation.",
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
      "detail": "`fly tokens create deploy` (add `-a <app>` outside the app dir) creates an APP-scoped token. Options: `-a/--app`, `-c/--config`, `-x/--expiry duration` (default 175200h0m0s \u2248 20 years \u2014 the guide's `-x 999999h` is no longer needed), `-n/--name` (default \"flyctl deploy token\"), `-j/--json`. The guide contrasts this with `flyctl auth token`, which \"produces a token that can manage multiple applications\" (org-wide) \u2014 do not use that in CI. Copy the whole token including the leading \"FlyV1 \" and space.",
      "source": "https://fly.io/docs/flyctl/tokens-create-deploy/"
    },
    {
      "claim": "--remote-only is already the default, and --ha=true creates TWO machines",
      "detail": "From `fly deploy` flags: \"--remote-only  Perform builds on a remote builder instance instead of using the local docker daemon. This is the default. Use --local-only to build locally.\" \"--ha  Create spare machines that increases app availability (default true)\" \u2014 so a first deploy provisions 2 Machines unless you pass `--ha=false`. Also: `--depot string[=\"true\"]  Deploy using depot to build the image (default \"auto\")`, `--depot-scope org|app (default org)`, `--build-secret`, `--build-target`, `--dockerfile`, `--strategy`, `--wait-timeout` (default 5m0s), `--release-command-timeout` (default 5m0s), `--smoke-checks` (default true), `--vm-size/--vm-memory/--vm-cpus/--vm-cpu-kind`.",
      "source": "https://fly.io/docs/flyctl/deploy/"
    },
    {
      "claim": "Fly's entire current region list \u2014 gru is the only South American region",
      "detail": "18 regions: ams Amsterdam, arn Stockholm, bom Mumbai, cdg Paris, dfw Dallas, ewr Secaucus NJ, fra Frankfurt, gru Sao Paulo Brazil, iad Ashburn, jnb Johannesburg, lax Los Angeles, lhr London, nrt Tokyo, ord Chicago, sin Singapore, sjc San Jose, syd Sydney, yyz Toronto. gru has MPG but NO WireGuard Gateway checkmark (every other region except jnb has one). `fly platform regions` lists them live.",
      "source": "https://fly.io/docs/reference/regions/"
    },
    {
      "claim": "Supabase has a S\u00e3o Paulo region in the same metro as Fly gru",
      "detail": "Supabase specific regions include \"South America (S\u00e3o Paulo) sa-east-1\". AWS sa-east-1 is S\u00e3o Paulo, same metro as Fly's gru. If the existing Supabase project is in sa-east-1, gru is the obviously correct Fly region; if it is in us-east-1, every DB round trip from gru crosses the Atlantic-equivalent hop twice.",
      "source": "https://supabase.com/docs/guides/platform/regions"
    },
    {
      "claim": "Cloudflare R2 has no South American location \u2014 and it does not matter here",
      "detail": "R2 Location Hints are exactly: wnam (Western North America), enam (Eastern North America), weur, eeur, apac (Asia-Pacific), oc (Oceania). No South America. \"Location Hints are only honored the first time a bucket with a given name is created.\" Default is Automatic (\"chooses a bucket location in the closest available region to the create bucket request based on the location of the caller\"). Since uploads are browser-to-bucket via presigned URLs, the Go app signs locally (no network call) and R2's bucket region is off the control plane's hot path.",
      "source": "https://developers.cloudflare.com/r2/reference/data-location/"
    },
    {
      "claim": "Real gru (S\u00e3o Paulo) compute prices, always-on",
      "detail": "gru shared-cpu-1x: 256MB $0.0044/hr = $3.14/mo; 512MB $0.0072/hr = $5.16/mo; 1GB $0.0128/hr = $9.20/mo; 2GB $17.28/mo. gru shared-cpu-2x: 512MB $6.28/mo; 1GB $10.32/mo. gru performance-1x 2GB $50.08/mo. Same rows in iad: 256MB $1.94/mo, 512MB $3.19/mo, 1GB $5.70/mo. dfw 512MB $3.99/mo.",
      "source": "https://fly.io/docs/about/pricing/"
    },
    {
      "claim": "gru carries a 1.615x regional price markup",
      "detail": "The pricing page's own regionMarkups map contains \"gru\": 1.615384615. Baseline additional-RAM price is $5 per 30 days per GB; in gru that is $5 x 1.6154 = $8.08/GB/30 days. Concretely, the same shared-cpu-1x/512MB Machine is $5.16/mo in gru vs $3.19/mo in iad \u2014 a ~62% premium for being in Brazil.",
      "source": "https://fly.io/docs/about/pricing/"
    },
    {
      "claim": "Everything else in the bill for this shape of app",
      "detail": "Stopped Machines: only rootfs, $0.15 per GB per 30 days (a small Go scratch/distroless image is cents). Shared Anycast IPv4 + unlimited Anycast IPv6: free, and automatic on first deploy for apps serving HTTP:80 and TLS+HTTP:443 \u2014 which [http_service] does by default. Dedicated IPv4: $2/mo (opt-in only, not needed here). Managed SSL: $0.10/mo per single-hostname cert, \"Every organization's first 10 single hostname certificates are free\"; wildcard $1/mo. Egress: South America region group is $0.04/GB to the public internet, $0.015/GB private cross-region; all inbound is free. Volumes: $0.15/GB/mo and \"You'll be charged for volumes that you create, whether they are attached to a Machine or not\" \u2014 this app needs none.",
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
      "detail": "\"The default concurrency settings when not specified are a soft_limit of 20 and no hard_limit... connections is the default concurrency type.\" \"requests are HTTP requests and the recommended concurrency type for web services.\" \"connections are TCP connections... If you use connections for web services, then the proxy opens a new connection for each HTTP request, which is why requests is a better setting for HTTP apps.\" The proxy does not track exact counts \u2014 only below-soft / between / at-hard.",
      "source": "https://fly.io/docs/apps/concurrency/"
    },
    {
      "claim": "[[statics]] cannot set response headers and cannot serve index.html at the root",
      "detail": "\"You cannot set Cache-Control or any other headers on assets. If you need those, deliver them from your application and set the relevant headers.\" \"Serving an index document is only supported for statics served directly from Tigris... For statics served from your container, it will not find index.html at the root. The full path must be requested.\" Also \"Static assets are always served directly from your VM, not from the Fly edge or proxy host\" and \"If your machine is stopped, static files will not be served.\" M
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
You are researching a deployment target so a hand-written deployment guide is accurate rather
than remembered. Assume your own training data may be out of date: VERIFY everything against
current official documentation.

FIRST: call ToolSearch with query "select:WebSearch,WebFetch" to load the web tools, then use
them. Prefer the vendor's own docs over blog posts. If you cannot verify a claim, mark it
unverified rather than filling it in from memory - a confidently wrong CLI flag in a deployment
guide costs someone an afternoon.

For every fact, give the URL you got it from. Today's date is 2026-08-25.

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


TARGET: Fly.io, hosting the Go control plane.

Find out, current as of now:
1. The fly.toml schema as it stands today - the exact top-level sections and keys for: app name,
   primary region, the [build] section for a Dockerfile at a non-root path (the Dockerfile is at
   go/Dockerfile and the build context needs to include the repo root), [http_service] with
   internal_port, force_https, auto_stop_machines and auto_start_machines and min_machines_running,
   [[vm]] sizing, [checks] or [[http_service.checks]] for an HTTP health check, and how to set a
   release command that runs before a rollout.
2. How secrets work: the exact commands to set them, whether they are available at build time or
   only at runtime, and how to set many at once from a file.
3. Long-lived connections. This app streams Server-Sent Events and holds WebSockets. What does
   Fly's proxy do to idle connections, is there a timeout, and what has to be configured for
   both to survive? Include anything about auto_stop_machines suspending a machine that still
   has an open stream.
4. Whether auto_stop_machines / scale-to-zero is safe for an app that runs a background ticker
   (a reconciler sweeping every 60s). Say plainly what happens to that ticker.
5. Deploying from GitHub Actions: the current recommended action or CLI invocation, and how the
   deploy token is scoped.
6. Regions: which are closest to Brazil (the users are Brazilian; the copy is Portuguese) and
   whether Supabase/R2 latency should drive the choice.
7. The cheapest configuration that actually works for a low-traffic API, in real numbers.
````
