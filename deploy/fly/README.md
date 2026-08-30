# Fly.io — the Go control plane

The runbook for the app `fly.toml` at the repository root describes. Read
`fly.toml` itself for *why* each value is what it is; this file is what to type,
in what order, and what to do when it does not work.

Nothing here has been run. There is no Fly account, no Supabase project and no
R2 bucket attached to this repository yet, so every command below is written
from Fly's current documentation and from flyctl's source, not from a terminal
that executed it. The one thing that has been checked mechanically is
`tests/test_fly_config.py`, which pins `fly.toml` against the Go build.

## What this app is, and what it is not

One machine in `gru` running the distroless Go binary from `go/Dockerfile`. It
holds the database credential and the bucket credential, admits and dispatches
work, streams progress, and sweeps for lost worker callbacks. It does not run
migrations, does not serve the SPA, and does not perform any video work.

Three things live elsewhere and are assumed here:

- **The SPA and the public origin.** A Cloudflare Worker serves the static
  export at `/` and proxies `/api/*` and `/ws/*` to this app. That is not an
  aesthetic choice: the session cookie is `SameSite=Strict; Secure`, so the SPA
  and the API must be one origin or sign-in breaks — the cookie is minted and
  then withheld on the next request. `https://hidevideo-api.fly.dev` works and
  is useful for debugging, but it is not where users go, and it is *behind*
  nothing: every WAF rule and rate limit you configure at Cloudflare is
  bypassed on that hostname.
- **Postgres.** Supabase, `sa-east-1`, reached through the shared pooler in
  session mode on port **5432**. Not 6543. See "The DSN" below; this is the one
  configuration mistake in the whole deployment that produces a wrong answer
  instead of an error.
- **The workers.** Beam, holding no database credential at all. They report
  state back to `/internal/*` on this app with `HIDEVIDEO_INTERNAL_API_TOKEN`.
  That path must never be published through Cloudflare.

## First deploy, from zero

### 1. Create the app without deploying it

```sh
fly apps create hidevideo-api            # matches `app` in fly.toml
```

Every app gets a shared Anycast IPv4 and unlimited Anycast IPv6 for free; a
dedicated IPv4 is $2/mo and this app has no use for one (no raw TCP, no UDP, no
non-TLS protocol). Nothing needs allocating by hand.

### 2. Set the secrets

Everything account-specific is a secret, including a few values that are not
strictly confidential — the R2 account id, the bucket name, the Beam deployment
URLs. The dividing line is not secrecy: `fly.toml` holds what is true for every
deployment of this repository, and secrets hold what is true for one account.
A placeholder committed to git is a value that is wrong in every checkout.

Secrets are **runtime only**. They are not present during the Docker build, and
they do not need to be — the build compiles Go and runs `go test`.

`fly secrets set` restarts the machine each time it is called, so set them in
one shot with `import`, which reads `NAME=VALUE` pairs from stdin:

```sh
fly secrets import --app hidevideo-api <<'EOF'
DATABASE_URL=postgresql://postgres.PROJECTREF:PASSWORD@aws-0-sa-east-1.pooler.supabase.com:5432/postgres?sslmode=verify-full
AUTH_SECRET_KEY=...
TOTP_ENCRYPTION_KEY=...
HIDEVIDEO_INTERNAL_API_TOKEN=...
HIDEVIDEO_EDGE_AUTH_TOKEN=...
R2_ENDPOINT_URL=https://ACCOUNTID.r2.cloudflarestorage.com
R2_BUCKET=hidevideo-prod
R2_ACCESS_KEY_ID=...
R2_SECRET_ACCESS_KEY=...
HIDEVIDEO_BEAM_TOKEN=...
HIDEVIDEO_BEAM_URL_CPU=https://hidevideo-process-cpu-XXXXXXX.app.beam.cloud
HIDEVIDEO_BEAM_URL_CUDA=https://hidevideo-process-cuda-XXXXXXX.app.beam.cloud
HIDEVIDEO_BEAM_URL_WHISPER=https://hidevideo-process-whisper-XXXXXXX.app.beam.cloud
HIDEVIDEO_BEAM_URL_VALIDATE=https://hidevideo-validate-upload-XXXXXXX.app.beam.cloud
HIDEVIDEO_BEAM_URL_MEDIA_CPU=https://hidevideo-media-cpu-XXXXXXX.app.beam.cloud
HIDEVIDEO_BEAM_URL_MEDIA_CUDA=https://hidevideo-media-cuda-XXXXXXX.app.beam.cloud
EOF
```

Where each value comes from:

| Secret | Source |
|---|---|
| `DATABASE_URL` | Supabase → Project Settings → Database → **Connection pooling**, *session* mode. See "The DSN". |
| `AUTH_SECRET_KEY` | The existing deployment's value. **Not a fresh one.** Both stacks sign session tokens with it and Go reimplements Python's HS256 byte-for-byte; a new secret logs every user out. |
| `TOTP_ENCRYPTION_KEY` | The existing deployment's Fernet key. It opens `users.totp_secret_encrypted`; without the right one, every account with 2FA enrolled is locked out. The app warns at boot when it is absent rather than refusing to start, because a deployment with nobody enrolled has nothing to open. |
| `HIDEVIDEO_INTERNAL_API_TOKEN` | Invent one; any long random string. It is the only thing between a stranger and a job-state write, and the same value must be given to the Beam deployments. With it unset the `/internal/*` routes refuse every request — which is a refusal, not a failure, and is what you want until the workers exist. |
| `HIDEVIDEO_EDGE_AUTH_TOKEN` | Invent one; any long random string, different from the one above. The Cloudflare Worker injects it on every request it forwards to this Go app and this app refuses anything on `/api/` or `/ws/` that arrives without it, which is what stops the public `*.fly.dev` hostname from being a way around the WAF and the login rate limit. **Set `wrangler secret put EDGE_AUTH_TOKEN` to the same value first** — with this set and the Worker's missing, every request 403s. Unset here, the check is off, which is the local stack's arrangement and the behaviour of every deploy before it existed. It is deliberately not sent to the Python origin and is not a control on `/internal/*`: see `deploy/cloudflare/README.md`. |
| `R2_ENDPOINT_URL` | `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`. The S3 endpoint, never a custom domain: presigned URLs only validate against this host. |
| `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | Cloudflare → R2 → Manage API tokens. Object Read & Write, scoped to this bucket. On creation the Access Key ID is the token id and the Secret is shown once. |
| `HIDEVIDEO_BEAM_TOKEN` | platform.beam.cloud → Settings → API keys. One workspace token invokes every deployment in the workspace. |
| `HIDEVIDEO_BEAM_URL_*` | `deploy/beam/deploy.sh` prints the whole `fly secrets set` line, having read each deployment's `invoke_url` out of `beam deploy --json`. The host contains the deployment's name, which is why the names above are the ones in `deploy/beam/deployments.py` and not something shorter. Store the **root** URL with no `-vN` suffix: the root always resolves to the latest version, so redeploying a worker needs no secret change here. |

Two things to know about the shape of that list:

- `config.Load` refuses to boot if any `HIDEVIDEO_BEAM_URL_*` is set while
  `HIDEVIDEO_BEAM_TOKEN` is empty. A URL with no token would dispatch every job
  into a 401, and it is louder to refuse at boot than to fail one job at a time.
- A **missing** `R2_*` secret does not refuse to boot. `main.go` logs an error
  and simply does not register `/api/multipart/*`, and `/health/ready` reports
  `direct_r2_upload: false`. That is why step 5 checks that field instead of
  assuming.

Billing (`HUBLA_WEBHOOK_TOKEN`, `HUBLA_PRODUCT_*`) is deliberately absent. The
edge still sends the webhook to Python, and `HIDEVIDEO_BILLING_SHADOW=1` in
`fly.toml` means that even a fully configured route here would only record what
it would have done.

### 3. Migrate, before anything is rolled out

`backend/persistence/database.py` and `go/internal/config/config.go` both pin
Alembic revision `0011` and both refuse to serve traffic on a revision they do
not agree with. So the schema moves first, always:

```sh
export MIGRATION_DATABASE_URL='postgresql+psycopg://postgres.PROJECTREF:PASSWORD@aws-0-sa-east-1.pooler.supabase.com:5432/postgres?sslmode=verify-full'
export DATABASE_URL="$MIGRATION_DATABASE_URL"
export PGSSLMODE=verify-full
export PGSSLROOTCERT=deploy/fly/prod-ca-2021.crt

python -m alembic current
python -m alembic upgrade head
```

In CI this is the `migrate` job in `.github/workflows/deploy.yml`, and the
`deploy` job depends on it.

Alembic is not in the deployed image and cannot be. `fly.toml` has no
`release_command`, and the long comment there explains both halves of the
reason: the image is distroless with a single static Go binary, so
`release_command = "alembic upgrade head"` would run `/hidevideo-api alembic
upgrade head` — the server would start, the release machine would never exit,
and the deploy would die on a timeout that mentions nothing about migrations.
And a release command re-runs on `fly deploy --image`, which means a rollback
across a migration would migrate *forward* again.

### 4. Deploy

```sh
fly deploy ./go --config ../fly.toml --remote-only
```

Type it exactly. `./go` is the Docker build context, because `go/Dockerfile`
copies `go.mod`, `cmd/` and `internal/` relative to it and flyctl has no
build-context key — it `chdir`s into its first argument, and `--config` and the
`[[files]]` `local_path` are resolved after that. That is also why the
certificate path in `fly.toml` begins with `../`.

A bare `fly deploy` from the repository root builds the **root** `Dockerfile`,
which is the Python monolith, and ships it as the control plane. It would build,
boot, and pass the `/health/live` check, because FastAPI serves that path too.
The workflow exists partly so this line is written down once.

### 5. Confirm it is serving, not merely running

"Running" is `fly status` showing a started machine. That is not the same thing.

```sh
fly status --app hidevideo-api
fly checks list --app hidevideo-api
```

Then the app's own answer, which is the one that matters:

```sh
curl -s https://hidevideo-api.fly.dev/health/ready | python -m json.tool
```

```json
{
  "ready": true,
  "reason": "",
  "revision": "0011",
  "direct_r2_upload": true,
  "desktop_pairing": false
}
```

Read all five fields:

- `ready: true` and `revision: "0011"` — the database is reachable *and* on the
  revision this build expects.
- `direct_r2_upload: true` — the multipart routes are mounted, which means the
  flag is on **and** all four `R2_*` secrets are present. `false` here with a
  200 is the signature of a missing R2 secret.
- `desktop_pairing: false` — expected. `HIDEVIDEO_DESKTOP_PAIRING=0` in
  `fly.toml` because the edge still routes `/api/desktop/` to Python.

Then prove the two things a status page cannot tell you. That a request that
needs the database succeeds:

```sh
curl -si -X POST https://hidevideo-api.fly.dev/api/auth/login \
  -H 'Content-Type: application/json' -d '{"username":"nobody","password":"wrong"}'
```

A `401` is success here — it means the handler reached Postgres, found no user,
and refused. A `503` with `Retry-After` means the maintenance gate is holding
traffic and `ready` is lying to you somewhere; re-read `/health/ready`.

And that a long-lived stream survives the proxy. Fly's proxy closes a
connection after 60 seconds with no bytes in either direction, and this app
heartbeats every 15. Watch a real job's stream for more than a minute:

```sh
curl -N -H "Cookie: adv_session=$SESSION" \
  https://hidevideo-api.fly.dev/api/progress/$JOB_ID/events
```

Comment frames (`:` lines) arriving every ~15 s past the one-minute mark is the
pass. A clean disconnect at almost exactly 60 s means the heartbeat is not
firing, and the fix is in the app, not in `fly.toml` — see the note there about
deliberately *not* raising `idle_timeout`.

The WebSocket is the same test through the other channel, and it has one extra
failure mode that is worth expecting: `/ws/progress/{job_id}` rejects a
handshake whose `Origin` does not match the `Host` it arrived on. Through
Cloudflare, `Host` is `hidevideo-api.fly.dev` and `Origin` is
`https://hidevideo.pro`, so it will be refused. That is a change in `go/`, not
here; it is written up at the end of this file.

## The DSN

The single most consequential line in the whole deployment.

Use the **shared pooler in session mode, port 5432**:

```
postgresql://postgres.<PROJECT-REF>:<PASSWORD>@aws-0-sa-east-1.pooler.supabase.com:5432/postgres?sslmode=verify-full
```

Three reasons, in descending order of how badly you want to get them right.

**Session mode, because the reconciler holds a session-level lock.**
`go/internal/jobs/lease.go` acquires one pooled connection, takes
`pg_try_advisory_lock(884220)` on it, holds it across many transactions, and
releases it with `pg_advisory_unlock`. Under transaction pooling the backend is
handed back at every COMMIT, so that lock is taken on one backend and released
on another — or never. PgBouncer's own feature table lists session-level
advisory locks as "Never" supported under transaction pooling. Both calls still
return success. The observable result is two instances sweeping at once and a
job dispatched twice, or a lock nobody holds and nobody can take. Nothing logs
an error. Port 6543 is transaction mode and only transaction mode — Supavisor
removed session mode from 6543 in February 2025, so any guide that says
`6543` with `pool_mode=session` is stale.

The three `pg_advisory_xact_lock` call sites elsewhere in the codebase
(`desktopauth/postgres.go`, `uploads/uploads.go`, `jobs/create.go`) are fine
under any pooler mode, because the backend is held for the whole transaction and
the lock is released at COMMIT either way. Do not let "advisory locks are fine"
be the conclusion drawn from those.

**Port 5432 and not the direct connection, because of IPv4.** Supabase's direct
connection (`db.<ref>.supabase.co`) is IPv6-only unless you pay $4/mo for the
IPv4 add-on — and that add-on swaps the AAAA record for an A record rather than
giving you both. The shared pooler is IPv4 on every tier, including Free. Fly
machines do have IPv6 egress, so the direct connection is not impossible, but it
makes the database reachable only over a path that has had regional outages,
for no feature this app uses: session mode supports prepared statements, which
is the only pgx default that transaction mode would have broken.

**`sslmode=verify-full`, because both stacks refuse anything less** — and
verify-full against Supabase does not work from the OS trust store. The chain is
a self-signed *Supabase Root 2021 CA*, and the pooler leaf is
`CN=*.pooler.supabase.com`. `fly.toml` installs
`deploy/fly/prod-ca-2021.crt` at `/etc/ssl/supabase/prod-ca-2021.crt` and points
`PGSSLROOTCERT` at it; pgx reads that variable as `sslrootcert` and loads the
file. The certificate expires **2031-04-26**, and the `migrate` job pins its
SHA-256 fingerprint so a swapped file is caught rather than trusted.

If you would rather the deploy not depend on the file being in the checkout,
replace the `local_path` in `fly.toml` with a secret:

```sh
fly secrets set --app hidevideo-api SUPABASE_ROOT_CA="$(base64 < deploy/fly/prod-ca-2021.crt)"
```

```toml
[[files]]
  guest_path = "/etc/ssl/supabase/prod-ca-2021.crt"
  secret_name = "SUPABASE_ROOT_CA"
```

The secret must be base64-encoded; `local_path` must not be.

**Connection budget.** `db.go` sets `MaxConns = 8`, and in session mode each of
those pins one real Postgres backend for as long as it is open — not merely
while it is querying. The Python app adds 5 + 2 per process on the same
Supavisor pool. A Nano or Micro instance gives 60 direct connections, so one Go
machine is comfortable and four are not. Read the current pool size off the
Supabase dashboard (Database → Settings → *Default Pool Size*) before scaling
this app past two machines.

## Reading logs

```sh
fly logs --app hidevideo-api                       # live tail
fly logs --app hidevideo-api --no-tail             # what is buffered, then exit
fly logs --app hidevideo-api -m <machine-id>       # one machine
```

The app logs JSON to stdout through `log/slog`, so the lines are greppable.
The ones worth knowing by sight:

- `configuration loaded` with `environment`, `addr` and `expected_revision` —
  the first line of a healthy boot.
- `starting without a ready database; serving maintenance until it recovers` —
  the process came up, could not reach Postgres, and is serving 503 on
  everything but the health endpoints. It recovers on its own; it does not need
  a restart. This is deliberate, and it matches the Python app.
- `readiness check failed` with `reason`, `revision` and `expected` — the
  revision mismatch, spelled out. See the next section.
- `direct bucket upload enabled` / `HIDEVIDEO_DIRECT_R2_UPLOAD is set but the
  R2_* configuration is incomplete` — which of the two the multipart routes did.
- `no worker platform configured; jobs stay pending for a lease worker` — the
  Beam secrets did not arrive. Jobs will be admitted and never dispatched.
- `billing webhook is APPLYING` — a `Warn` on the happy path, on purpose. If you
  see this and did not mean it, `HIDEVIDEO_BILLING_SHADOW` is `0`.

`fly ssh console` will not help you here: the image is distroless and has no
shell. Everything you can learn from inside the machine, you learn from these
logs and from `/health/ready`.

## When `/health/ready` reports 503

This is the failure you will actually meet, and it has two causes that look
identical from the outside and are told apart by one field.

```sh
curl -s https://hidevideo-api.fly.dev/health/ready | python -m json.tool
```

**`revision` is a string, and it is not `"0011"`.** The database is reachable
and is on a different schema revision than this build expects. Both stacks fail
closed on this on purpose: serving traffic against a schema you disagree with
is how you get a write that no later migration can repair.

- `revision` is *older* than what the build expects — a rollout happened before
  its migration. Run the migration (step 3), and readiness clears within the
  5-second cache. No redeploy needed.
- `revision` is *newer* — you rolled the image back across a migration, or
  somebody migrated ahead of the deploy. Rolling the image back does not roll
  the schema back. Either deploy the build that matches the schema (forward is
  almost always the shorter path), or downgrade the schema deliberately and with
  a plan, which is not a thing to improvise during an incident.

**`revision` is `null`.** The database could not be read at all: wrong DSN,
wrong password, TLS refused, or Supabase itself down. `reason` says which. Check
the logs for `starting without a ready database`; if the process is otherwise
healthy it will start serving the moment Postgres answers.

A third case, only during a deploy: the rollout hangs and then fails. The
top-level `schema` check in `fly.toml` is counted by flyctl when it waits for a
machine to become healthy, so a deploy onto the wrong revision will not go
green — it will sit until `wait_timeout` (5 minutes by default) and fail. That
is the interlock working. It also means a database outage during a deploy fails
the deploy, which is the price of it; `fly logs` distinguishes the two in one
line.

## Rolling back

There is no rollback command. You redeploy the image that worked.

```sh
fly releases --app hidevideo-api --image
fly deploy --image registry.fly.io/hidevideo-api:deployment-<ID> --strategy immediate
```

Three things that redeploy does **not** undo, in order of how much trouble they
cause:

1. **Migrations.** The image goes back; the schema does not. The rolled-back
   build reads `alembic_version`, finds a revision *ahead* of the one it was
   written against, and serves — because the readiness gate asks for "at least
   this revision", not for equality. That is what makes this section a list of
   three annoyances rather than an outage, and it is why the next section exists:
   the rule holds only while migrations are additive. If the bad release carried
   a migration that dropped or renamed something the previous build reads, the
   gate will admit it and the queries will fail instead. Migrations are still a
   separate CI step rather than a `release_command`, so the schema and the
   rollout can be reasoned about, and reversed, independently.
2. **`fly.toml`.** `fly deploy --image` uses the config in your working tree,
   not the config the old release shipped with. Check out the matching commit
   before rolling back, or you will pair an old binary with new health checks.
3. **Secrets.** Current values, always. If the bad release came with a secret
   change, unset or re-set it by hand.

## Migrations are additive

The readiness gate in both stacks admits a schema at or ahead of the revision
the build was written against (`go/internal/db/db.go`'s `revisionAtLeast`,
`backend/persistence/database.py`'s `_revision_at_least`). Everything good about
the deploy order above follows from that: the schema moves first and nothing goes
out of service, a build rolls back across a migration and still serves, and there
is no window where a running machine 503s every request.

The condition is that a build can now meet a schema newer than it knows, so a
migration must not remove or rename anything a running build still reads. In
practice, two releases:

1. **Expand.** Add the column, table or constraint. Deploy the build that writes
   it as well as the old shape, or that reads the new shape and tolerates its
   absence.
2. **Contract.** Once no machine running the previous build is left — check
   `fly status` and the release list, not the clock — a later migration drops
   the old shape.

A rename is an expand and a contract, never an `ALTER ... RENAME`. A `NOT NULL`
column needs a default or a backfill in the expand step, because the previous
build does not know to write it.

What the gate no longer catches, and nothing else does either, is a contract
migration run too early. That is the one failure this choice bought, and it is
why the two steps are worth separating in the same way the migration and the
rollout are.

## What `HIDEVIDEO_TRUSTED_PROXIES` is worth while this hostname is public

`fly.toml` now sets it, and the value is in two halves that do different jobs:
the private ranges are the *direct peer* — Fly Proxy, which is what the app
actually accepts connections from — and the Cloudflare ranges are the hop after
the client, which the `X-Forwarded-For` walk has to step over to reach the
caller. Without the first half nothing is believed at all, because
`httpapi.clientIP` refuses to read any header from an untrusted peer.

With it set, a real user arriving through `hidevideo.pro` is keyed on their own
address instead of on Cloudflare's, which is the whole point: the per-IP half of
the login lockout starts working.

**It is not a boundary, and it is worth being exact about why.** This app also
answers on `https://hidevideo-api.fly.dev`, and a request that reaches it
through *any* Cloudflare zone — someone else's Worker, pointed here — arrives
from an address in the trusted list. So a determined attacker can route through
Cloudflare and present whatever client address they like, and get a fresh
lockout key per attempt.

Compare the two states honestly:

| | Per-IP lockout for real users | Attacker who routes through Cloudflare |
| --- | --- | --- |
| Unset | broken — everyone shares Cloudflare's address | irrelevant; already one bucket |
| Set (now) | works | can rotate keys |

Set is better on the axis that affects users and no worse on the axis that
affects an attacker, which is why it ships. What closes the second column is
closing this hostname, and that is the open decision recorded in
`deploy/cloudflare/README.md`: Fly private networking with Flycast, so only the
Worker can reach the app, or a secret header the Worker injects and this app
requires. Until one of those exists, do not read this setting as protection
against someone who is trying.

### Refreshing the Cloudflare half

Cloudflare adds ranges occasionally. A stale list is not a hole — a caller
through a new range is keyed on the edge, which is the old behaviour for those
requests — but it is worth re-reading at the same time as any other edge change:

```sh
{ curl -s https://www.cloudflare.com/ips-v4; curl -s https://www.cloudflare.com/ips-v6; } \
  | tr '\n' ',' | sed 's/,$//'
```

Compare that against the tail of `HIDEVIDEO_TRUSTED_PROXIES` in `fly.toml`; the
two private ranges at the front are not Cloudflare's and stay.

## Cost, in real numbers

At the configuration in `fly.toml`, in `gru`, from Fly's pricing page today:

| Item | Monthly |
|---|---|
| 1 × shared-cpu-1x, 512 MB, always on, gru | $5.16 |
| Shared Anycast IPv4 + Anycast IPv6 | $0 |
| Managed TLS certificate (if you attach a hostname here) | $0 — first 10 single-hostname certs per org are free |
| Volumes | $0 — there are none; nothing is written to disk |
| Egress | $0.04/GB to the internet from South America |

So **about $5/month plus egress**, and the egress is small: results are
downloaded from R2 through presigned URLs, so the bytes never pass through this
app. What passes through is JSON, SSE frames and WebSocket pings.

The cheaper configurations, and why they are not here:

- **256 MB instead of 512** saves $2.02/mo. The binary is 20 MB, but resident
  memory scales with open streams, and an OOM kill takes the reconciler down
  with the API.
- **`iad` instead of `gru`** saves $1.97/mo and pays ~120 ms of Atlantic
  latency on every one of the several database round trips each request makes.
- **Scale to zero** saves nearly all of it — and disables the reconciler for as
  long as nobody is holding a request open, which is exactly when a lost
  callback needs noticing. `fly.toml` argues this at length. It is the one
  saving that changes what the system does rather than how much it costs.
- **A machine reservation block** is a real 40% discount for a fixed
  commitment, and worth revisiting once this has run for a month.

Stopped machines still cost $0.15 per GB of rootfs per 30 days, which for a
20 MB image rounds to nothing.

## GitHub Actions

`.github/workflows/deploy.yml`, `workflow_dispatch` only. A merge to `main`
should not migrate a production database as a side effect.

The token is app-scoped:

```sh
fly tokens create deploy -x 8760h --app hidevideo-api
```

Copy the whole output, `FlyV1` and the following space included, into the
repository secret `FLY_API_TOKEN`. A deploy token authorises one app; do not use
`fly auth token`, which is your whole account. The workflow's other secret is
`MIGRATION_DATABASE_URL`, and both live in the `production` environment so a
fork cannot reach them.

`-x 8760h` is a year. flyctl's default is `175200h` — twenty years — and Fly's
continuous-deployment guide prints `-x 999999h`. Both are non-expiring
credentials wearing an expiry; pick a horizon you will actually rotate on.

## Changes needed outside this directory

Three, found while writing this and not fixable from here. Two are now done;
the third is not.

**~~The WebSocket and admin origin checks will reject every request that comes
through Cloudflare.~~ Fixed.** The diagnosis was right and worth keeping: both
checks compared `Origin` against `r.Host`, which is correct only behind an edge
that preserves `Host`. Cloudflare's Worker `fetch()` does not, and cannot be made
to — the outbound `Host` follows the URL, and overriding the resolved origin is
an Enterprise-only feature — so `Host` would have been `hidevideo-api.fly.dev`
while `Origin` stayed `https://hidevideo.pro`, and `/ws/progress/{job_id}` and
every admin mutation would have been refused.

`ADVERSARIAL_VIDEO_ALLOWED_ORIGINS` is now read for exactly this, as that
paragraph suggested: `config.go` normalises each entry to the `scheme://host`
form a browser sends, and `httpapi.originAllowed` is the single comparison both
checks make. With the variable unset the old host-to-host comparison still
applies, so nothing changes for a deployment that has not set it — but `fly.toml`
does set it, to `https://hidevideo.pro`, so this app is on the new path from the
first deploy. A malformed entry now aborts the boot, which is a change for
anything that had one and got away with it while nothing read the variable.

One deliberate asymmetry: a request with **no** `Origin` header is still refused
for an admin mutation and still allowed for a WebSocket upgrade, which is
gorilla's default. Only a browser can be made to issue a request its user did not
intend, and a browser always sends `Origin` on a handshake, so a handshake
without one is a non-browser client that no hostile page can drive. It is still
authenticated by its session cookie.

**~~`HIDEVIDEO_RECONCILE_VALIDATION_SEC` is read by nothing.~~ Fixed.** Kept
because the diagnosis is the useful part. `reconcilerConfig` in
`go/internal/config/config.go` built its `seconds` map from five names and
`HIDEVIDEO_RECONCILE_VALIDATION_SEC` was not one of them, so `ValidationTimeout`
was the missing-key zero and the variable could not change it.
`sweepValidations` then called `FindUnvalidated(ctx, now.Add(-0), batch)` —
every upload awaiting a verdict is older than *now*, so up to `Batch` (25) of
them were re-dispatched to `validate_upload` on every 60-second sweep, forever,
until the verdict landed or retention expired the row. On a platform billed by
the second that is a real bill, and there was no error anywhere.

The name is in the map now with a default of 300 seconds, the same grace the
queued sweep gives, because it is the same failure: a task the platform accepted
and no container reported on. Two tests in `go/internal/config` hold it — one
that every reconciler timeout has a non-zero default, one that every one of them
is settable — checked as a family rather than as this one field, because the
defect was a name missing from a list and pinning only the name that went
missing would not catch the next one.

**`go/Dockerfile` carries no CA bundle for Supabase.** `fly.toml` works around
it with `[[files]]`, which is arguably the better home for a certificate with an
expiry date. But it means a plain `docker run` of that image against Supabase
fails TLS verification with nothing in the image to point at, and
`deploy/local-edge/README.md` does not mention it because local Postgres is
trusted without TLS. If the image is ever run outside Fly, it needs the
certificate baked in or mounted.
