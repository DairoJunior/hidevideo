# TARGET: the data tier - Supabase Postgres and Cloudflare R2 - as reached from Fly and from Beam.

- **Group:** `deploy-research` (workflow run `wf_cf827926-25f`)
- **Agent id:** `a847ec2ce893aff39`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 97
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_cf827926-25f/agent-a847ec2ce893aff39.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/pgtls.py`
- `chain.py`
- `verify.py`

## What it returned

```json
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
      "detail": "`postgres://postgres.[PROJECT-REF]:[PASSWORD]@aws-[N]-[REGION].pooler.supabase.com:5432/postgres`. IPv4-only on all tiers (Free included). Session mode \"restricts the pooler, forcing it to grant an underlying direct connection exclusively to a single client connection\" \u2014 behaves like a direct connection, and \"unlike transaction mode, it supports prepared statements.\" I confirmed the hostname shape by DNS: `aws-0-us-east-1.pooler.supabase.com` and `aws-1-us-east-1.pooler.supabase.com` both resolve (A records to AWS ELBs; no AAAA record on either).",
      "source": "https://supabase.com/docs/guides/troubleshooting/supavisor-faq-YyP5tI"
    },
    {
      "claim": "Supabase shared pooler TRANSACTION mode: port 6543",
      "detail": "`...@aws-[N]-[REGION].pooler.supabase.com:6543/postgres`. \"Transaction mode does not support prepared statements. To avoid errors, turn off prepared statements for your connection library.\" Intended for \"serverless and edge functions requiring temporary connections.\"",
      "source": "https://supabase.com/docs/guides/database/connecting-to-postgres"
    },
    {
      "claim": "Session mode on port 6543 was removed in 2025 \u2014 6543 is transaction-only now",
      "detail": "Supavisor deprecated session mode on port 6543 on February 28, 2025. Since then 6543 = transaction mode, 5432 = session mode (shared pooler) or direct (db.* host). Any guide still saying \"6543 with pool_mode=session\" is stale.",
      "source": "https://supabase.com/changelog/32755-supabase-connection-pooler-deprecating-session-mode-on-port-6543-on-february-28"
    },
    {
      "claim": "Dedicated Pooler (PgBouncer) is transaction-mode only",
      "detail": "Paid-tier `db.[PROJECT-REF].supabase.co:6543` runs PgBouncer, transaction mode only \u2014 \"session mode not available,\" prepared statements disabled. So it is also unusable for a session-level lock. Its `max pooler clients` budget is counted separately from Supavisor's.",
      "source": "https://supabase.com/docs/guides/database/connecting-to-postgres"
    },
    {
      "claim": "Transaction pooling releases the backend at COMMIT \u2014 which is exactly why pg_advisory_xact_lock is safe and pg_advisory_lock is not",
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
      "claim": "pgx sslmode=verify-full with no sslrootcert falls back to the OS trust store \u2014 which will NOT work against Supabase",
      "detail": "In pgconn/config.go `configTLS`, `tlsConfig.RootCAs` is only populated when `sslrootcert` is set; `case \"verify-full\": tlsConfig.ServerName = host` and nothing else. With RootCAs nil, Go uses the system pool, so verify-full silently depends on public trust. pgx also supports `sslrootcert=system` (loads x509.SystemCertPool and forces sslmode to verify-full) and reads `PGSSLROOTCERT`/`PGSSLMODE` from the environment.",
      "source": "https://github.com/jackc/pgx/blob/master/pgconn/config.go"
    },
    {
      "claim": "Supabase's Postgres/pooler certificate is NOT publicly trusted \u2014 verified empirically today",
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
      "detail": "`prisma migrate deploy` and Supabase CLI `db push` both fail over the transaction pooler because they internally execute `SET session_replication_role = 'replica'` \u2014 and SET is \"Never\" supported in transaction pooling. Any migration tool that sets a session GUC, or that wraps its run in a session-level lock, breaks the same way.",
      "source": "https://www.pgbouncer.org/features.html"
    },
    {
      "claim": "Connections per compute size (direct and pooler clients)",
      "detail": "Nano (Free) 60 direct / 200 pooler clients; Micro 60 / 200; Small 90 / 400; Medium 120 / 600; Large 160 / 800; XL 240 / 1,000; 2XL 380 / 1,500; 4XL 480 / 3,000; 8XL 490 / 6,000; 12XL 500 / 9,000; 16XL 500 / 12,000. \"Max pooler clients\" is counted separately for Supavisor and PgBouncer.",
      "source": "https://supabase.com/docs/guides/platform/compute-and-disk"
    },
    {
      "claim": "Supavisor pool size and client limit are dashboard settings, and the backend budget is shared across modes",
      "detail": "Dashboard > Database > Settings exposes \"Default Pool Size\" and \"Max Client Connections\". Pool size is per user+database+mode; if pool size is 30, Supavisor opens at most 30 backend connections and \"session and transaction modes can split these 30 connections... but combined cannot exceed 30.\" Supavisor does not pre-open the max pool size \u2014 it scales on demand.",
      "source": "https://supabase.com/docs/guides/troubleshooting/how-do-i-update-connection-pool-settings-in-my-dashboard-wAxTJ_"
    },
    {
      "claim": "Supabase's own pool-sizing rule of thumb",
      "detail": "\"If you are heavily using the PostgREST database API, you should be conscientious about raising your pool size past 40% of the Database Max Connections. Otherwise, you can commit 80% to the pool.\" Live view via `pg_stat_activity`.",
      "source": "https://supabase.com/docs/guides/database/connection-management"
    },
    {
      "claim": "IPv4 add-on price, if you choose the direct connection from Fly",
      "detail": "\"$0.0055 per hour ($4 per month).\" Applies per database; read replicas each get one and each is charged. Enabling it swaps the project's AAAA record for an A record \u2014 it is not dual-stack.",
      "source": "https://supabase.com/docs/guides/platform/manage-your-usage/ipv4"
    },
    {
      "claim": "R2 S3 endpoint form and region",
      "detail": "`https://<ACCOUNT_ID>.r2.cloudflarestorage.com`. Region must be `auto`; \"an empty value and us-east-1 will alias to the auto region.\" Jurisdictional variants: `https://<ACCOUNT_ID>.eu.r2.cloudflarestorage.com`, `.us.`, `.fedramp.`. Location Hints (`LocationConstraint` at bucket creation): wnam, enam, weur, eeur, apac, oc \u2014 best-effort placement, not residency.",
      "source": "https://developers.cloudflare.com/r2/api/s3/api/"
    },
    {
      "claim": "R2 scoped API tokens: permissions, scoping, and how the keys map",
      "detail": "Dashboard-created; two kinds \u2014 Account API tokens (Super Administrator only, valid until revoked) and User API tokens (inherit the user's permissions, die with the user). Permissions: Admin Read & Write, Admin Read only, Object Read & Write, Object Read only. Object-level permissions can be scoped to specific buckets. On creation you get Access Key ID = the token's `id`, and Secret Access Key = the SHA-256 hash of the token's `value`, shown once.",
      "source": "https://developers.cloudflare.com/r2/api/tokens/"
    },
    {
      "claim": "R2 temporary credentials: prefix/object-scoped, short-TTL keys derived from a parent token",
      "detail": "`POST https://api.cloudflare.com/client/v4/accounts/<ACCOUNT_ID>/r2/temp-access-credentials` with `Authorization: Bearer <PARENT_API_TOKEN>`; body `{bucket, parentAccessKeyId, permission, ttlSeconds, objects[], prefixes[]}`. `permission` enum: object-read-only, object-read-write, admin-read-only, admin-read-write. `parentAccessKeyId` is the R2 access key ID, not the API token. Response: `{accessKeyId, secretAccessKey, sessionToken}` \u2014 the session token must be passed as `X-Amz-Security-Token`. Can also be minted locally by signing a JWT with the parent secret.",
      "source": "https://developers.cloudflare.com/r2/examples/authenticate-r2-temp-credentials/"
    },
    {
      "claim": "R2 multipart limits",
      "detail": "Minimum part size 5 MiB (except the last part); maximum part size 5 GiB; \"all parts except the last must be the same size\"; maximum 10,000 parts. Max single-part upload 5 GiB; max multipart upload 4.995 TiB; max object size 5 TiB. Re-uploading the same part number replaces it \u2014 \"if a subsequent upload to the same part fails, the original part is lost and must be re-uploaded.\" Incomplete multipart uploads are aborted after 7 days by default.",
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
      "detail": "Egress covers Database, Auth, Storage, Edge Functions, Realtime and Log Drains. \"When using the shared connection pooler, we do not count database egress, as this would otherwise count double\" \u2014 it is billed as Shared Pooler Egress instead. Included: Free 5 GB; Pro and Team 250 GB. Overage $0.09/GB uncached, $0.03/GB cached.",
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
      "detail": "\"There are no egress or bandwidth fees on any plan.\" RTX 4090 PCIE $0.000191667/sec (\u2248$0.69/hr); CPU $0.0000125/sec per physical core (= 2 vCPU); RAM $0.0000021/sec per GiB. Volume storage included to 1 TB, then $0.021/GB-month. Billing is millisecond-granular for serverless; \"we don't charge for the time to spin up a server,\" only for loading your application code. $30 free credit per month.",
      "source": "https://www.beam.cloud/pricing"
    },
    {
      "claim": "Beam secret mechanics, for the R2 credentials the workers do need",
      "detail": "`beam secret create <KEY> <VALUE>`, consumed via the decorator's `secrets=[...]` list and read from `os.environ`; also passable to an `on_start` function. Secrets can be scoped globally to all apps or to one app. Special characters need escaping (`a$b` -> `a\\$b`). Injected at container runtime.",
      "source": "https://docs.beam.cloud/v2/environment/secrets"
    }
  ],
  "gotchas": [
    "THE SILENT BUG, precisely. `go/internal/jobs/lease.go` takes `pool.Acquire(ctx)` then `select pg_try_advisory_lock(884220)`, holds it across many transactions, and releases with `pg_advisory_unlock`. Point DATABASE_URL at port 6543 and this breaks in two ways that both return success. (a) The backend goes back to Supavisor's pool the moment the implicit transaction around the SELECT commits, so `pg_advisory_unlock` at the end of the sweep very likely runs on a *different* backend: it returns false, Postgres logs a warning your code discards (`_, _ =`), and the lock leaks on the original backend until Supavisor recycles it. (b) Worse, because session advisory locks are re-entrant *per session*, another instance's `pg_try_advisory_lock` routed onto that same leaked backend returns TRUE \u2014 two or more reconcilers sweep concurrently while every health signal says the lease is working. Nothing errors, nothing logs. Use session mode (5432) or the direct connection for DATABASE_URL, and never 6543.",
    "The three `pg_advisory_xact_lock` call sites (desktopauth/postgres.go:158, uploads/uploads.go:210, jobs/create.go:79) are fine through any pooler mode \u2014 the backend is assigned to the client for the whole transaction and the lock is released at COMMIT either way. Do not let a blanket 'advisory locks break through poolers' rule push you into rewriting those; the split is session-scoped vs transaction-scoped, not 'advisory locks'.",
    "pgx's default `QueryExecModeCacheStatement` breaks on 6543 too, so if anyone ever tries the transaction pooler they will hit noisy prepared-statement errors *before* they notice the silent lock bug \u2014 and the temptation is to 'fix' it by appending `default_query_exec_mode=exec` to the DSN, which silences the loud symptom and leaves the dangerous one. If a DSN in your deploy config contains both `:6543` and `default_query_exec_mode`, treat that as a bug, not a configuration.",
    "Do not use `QueryExecModeDescribeExec` as the pooler workaround: pgx's own docs say it takes two round trips and \"may cause problems with connection poolers that switch the underlying connection between round trips.\" On session mode you want the default `cache_statement` anyway.",
    "Direct connection is IPv6-only. From Fly that is a real risk, not a theoretical one \u2014 Fly has had regional IPv6 egress outages (fra lost public IPv6 egress around 2026-05-06). Either pay $4/mo for the IPv4 add-on (which swaps AAAA for A, so it is one or the other, not dual-stack) or use the IPv4-only session pooler at 5432. The session pooler is the cheaper and more robust choice here and preserves the session lock.",
    "verify-full against Supabase does NOT work from a bare container. The chain is Supabase Root 2021 CA (self-signed) -> Supabase Intermediate 2021 CA -> *.pooler.supabase.com; I confirmed the OS trust store rejects it. Your config.go already demands both `sslmode=verify-full` and a non-empty `PGSSLROOTCERT`, which is correct \u2014 the deployment guide's job is making sure prod-ca-2021.crt is actually COPYed into the image and the path matches. If PGSSLROOTCERT were dropped, pgx would fall back to the system pool and fail closed at connect time rather than silently downgrade, which is the good failure \u2014 but only because verify-full is pinned; `sslmode=require` with no root cert skips verification entirely.",
    "Root CA expiry is a scheduled outage: Supabase Root 2021 CA is v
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


TARGET: the data tier - Supabase Postgres and Cloudflare R2 - as reached from Fly and from Beam.

Find out, current as of now:
1. Supabase connection strings: the current difference between the direct connection, the
   transaction-mode pooler and the session-mode pooler, which port each uses, and which one a Go
   app using pgx should use. This app takes BOTH a transaction-scoped advisory lock
   (pg_advisory_xact_lock) and a SESSION-level advisory lock held on a single acquired connection
   for the duration of a reconciler sweep. Say clearly which pooler modes break each of those and
   why - a session-level lock through a transaction pooler is a silent correctness bug.
2. TLS: how to get sslmode=verify-full working against Supabase from a container - where the CA
   certificate comes from, and whether the Supabase-issued cert chains to a public root.
3. Running Alembic migrations against Supabase from CI: which connection mode, and any gotcha
   about DDL through a pooler.
4. Connection limits by plan, and what a scale-to-zero worker fleet would do to them. Note that
   this architecture deliberately gives the GPU workers NO database credentials for exactly this
   reason - confirm that is the right call and quantify it.
5. Cloudflare R2: current S3-compatible endpoint form, how to create scoped API tokens, multipart
   upload limits (minimum part size, maximum parts, maximum object size), presigned URL maximum
   expiry, and the current CORS configuration format.
6. R2 lifecycle rules for expiring derived artifacts automatically, since this app writes result
   objects with a 24-hour retention.
7. Egress and operation pricing for both, in real numbers, and what drives the bill.
````
