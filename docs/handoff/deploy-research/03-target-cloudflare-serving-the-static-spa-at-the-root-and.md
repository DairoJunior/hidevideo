# TARGET: Cloudflare, serving the static SPA at the root and proxying /api and /ws to the Fly app

- **Group:** `deploy-research` (workflow run `wf_cf827926-25f`)
- **Agent id:** `a0e0edf0c826ce27f`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 95
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_cf827926-25f/agent-a0e0edf0c826ce27f.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## What it returned

```json
{
  "cost": "**Verified pricing, low-traffic HideVideo shape.**\n\nCloudflare zone (DNS + CDN + WAF): **Free plan $0/mo** \u2014 includes 1 rate limiting rule, 5 WAF custom rules, the Cloudflare Free Managed Ruleset, WebSockets on all plans. Pro adds 2 rate limiting rules / 20 custom rules / Cloudflare Managed + OWASP rulesets; Cloudflare's own plans page now redirects to developer-platform pricing and does not state the Pro monthly price (third-party sources say $20/mo \u2014 see `unverified`).\n\nWorkers (hosting the SPA + proxying /api and /ws):\n- Free: 100,000 requests/day, 10 ms CPU per invocation. **Static asset requests are free and unlimited on every plan, and asset storage costs nothing** \u2014 so the SPA itself is $0 forever. Only the `/api/*` and `/ws/*` requests that hit `run_worker_first` are billed/counted.\n- Workers Paid: **$5/mo minimum**, includes 10,000,000 requests + 30,000,000 CPU-ms; overage **$0.30 per additional million requests** and **$0.02 per additional million CPU-ms**. Subrequests from your Worker are not billed.\n- Recommendation: pay the $5. On Free, once you cross 100k requests/day the `run_worker_first` paths return **429** (assets keep serving), and one SSE stream or one WebSocket upgrade each count as a single request \u2014 so a handful of users with long-lived streams is fine, but a bot storm on /api/auth burns the daily budget and takes down the API while the site still loads. https://developers.cloudflare.com/workers/platform/pricing/ , https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/\n\nR2: free tier **10 GB-month storage, 1M Class A ops, 10M Class B ops, egress free**. Beyond: **$0.015/GB-month standard**, **Class A $4.50/million**, **Class B $0.36/million**, **egress $0**. Worked example: 50 GB of stored renders = 40 GB billable = **$0.60/mo**; 200k presigned GETs = Class B, inside the free 10M. https://developers.cloudflare.com/r2/pricing/\n\nRealistic monthly total for this system on Cloudflare: **$0 on pure free tiers, $5\u20136/mo as recommended** ($5 Workers Paid + ~$0.60 R2 over the free 10 GB). Cloudflare adds nothing per GB of video egress \u2014 the presigned-GET traffic leaves R2 free of charge. Fly and Supabase are billed separately and are not in this number.",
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
      "claim": "`_routes.json` is not the mechanism on Workers \u2014 `run_worker_first` is",
      "detail": "In `wrangler.jsonc`: `\"assets\": { \"directory\": \"./out\", \"binding\": \"ASSETS\", \"html_handling\": \"force-trailing-slash\", \"not_found_handling\": \"404-page\", \"run_worker_first\": [\"/api/*\", \"/ws/*\"] }`. `run_worker_first` accepts a boolean or an array of path patterns; a `!`-prefixed pattern excludes. Requires Wrangler >= 4.20.0. Paths not matched never reach your Worker code at all \u2014 they are served straight from the asset layer.",
      "source": "https://developers.cloudflare.com/workers/static-assets/routing/single-page-application/"
    },
    {
      "claim": "Exact `assets` keys and defaults in wrangler configuration",
      "detail": "`directory`, `binding`, `run_worker_first` (default `false`), `html_handling` (default `\"auto-trailing-slash\"`; also `force-trailing-slash`, `drop-trailing-slash`, `none`), `not_found_handling` (default `\"none\"`; also `single-page-application`, `404-page`).",
      "source": "https://developers.cloudflare.com/workers/wrangler/configuration/"
    },
    {
      "claim": "html_handling matches this repo's `trailingSlash: true` export exactly",
      "detail": "Default `auto-trailing-slash`: `folder/index.html` is served at `/folder/` (200) and `/folder` 307-redirects to `/folder/`. `force-trailing-slash` makes every canonical URL end in a slash. webapp/next.config.ts sets `trailingSlash: true` and the export is all `out/<route>/index.html`, so either the default or `force-trailing-slash` is correct. Use `not_found_handling: \"404-page\"` (the export contains `out/404.html`) \u2014 NOT `single-page-application`, since this is a multi-route SSG export, not a client-routed SPA.",
      "source": "https://developers.cloudflare.com/workers/static-assets/routing/advanced/html-handling/"
    },
    {
      "claim": "Attach the Worker to the public hostname with a Custom Domain, not a Route",
      "detail": "`\"routes\": [{ \"pattern\": \"hidevideo.pro\", \"custom_domain\": true }]`. Custom Domains are for when the Worker is the origin (this case) and support same-zone `fetch()` subrequests; Routes are for when an external origin sits behind the Worker and the docs state \"Routes cannot be the target of a same-zone `fetch()` call.\" Since the Worker fetches `https://<app>.fly.dev` (a different zone), either works, but Custom Domain is the documented fit and creates the DNS record for you.",
      "source": "https://developers.cloudflare.com/workers/configuration/routing/"
    },
    {
      "claim": "Origin Rules cannot do the /api and /ws split on any plan below Enterprise",
      "detail": "Origin Rules can override Host header, SNI, DNS record (resolved origin), and destination port \u2014 but the availability table gives Free/Pro/Business **only** the destination-port override. DNS-record override (the one that would send a path to another origin host) is Enterprise-only. Rule counts: Free 10, Pro 25, Business 50, Enterprise 300. So the pure-config path-to-another-origin approach is not available; the Worker proxy is the mechanism.",
      "source": "https://developers.cloudflare.com/rules/origin-rules/"
    },
    {
      "claim": "Snippets are also not an option here",
      "detail": "Snippets are available on Pro, Business, Enterprise \u2014 not Free. Limits: 5 ms execution, 2 MB memory, 32 KB package, 2/3/5 subrequests per request by plan. Too tight for a WebSocket proxy and unavailable on Free.",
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
      "detail": "Free: 100,000 requests/day (resets midnight UTC), 10 ms CPU per invocation. Paid: no request cap, 30 s CPU default and up to 5 min. Wall-clock duration: **no limit while the client stays connected** \u2014 long SSE and WebSocket connections are fine. Simultaneous open connections: 6 awaiting response headers per invocation (once headers arrive they stop counting). No enforced response-body size limit. Subrequests: 50/request Free, 10,000/request paid per the current limits page.",
      "source": "https://developers.cloudflare.com/workers/platform/limits/"
    },
    {
      "claim": "WebSockets must be enabled per zone and are on every plan",
      "detail": "Dashboard: Network \u2192 WebSockets \u2192 On (or API PATCH with `websockets: \"on\"`). \"WebSockets are supported on all Cloudflare plans.\" The upgrade request counts as a single HTTP request regardless of how many messages follow. Cloudflare enforces an idle timeout \u2014 it \"will close WebSocket connections that are idle\" when no data flows in either direction for a period \u2014 the value is not published for non-Enterprise plans; Enterprise can request a custom one. Cloudflare code releases can terminate existing connections, so the client must reconnect.",
      "source": "https://developers.cloudflare.com/network/websockets/"
    },
    {
      "claim": "WebSocket proxying in a Worker: the exact shape",
      "detail": "`const resp = await fetch(originUrl, { headers: { Upgrade: \"websocket\" }, ... })`; on a successful handshake the Response has a `webSocket` property. For a transparent proxy you return that Response (status 101) to the client. If you instead terminate and pump messages yourself, use `ws.accept({ allowHalfOpen: true })` \u2014 without it the automatic close behavior \"can interfere with WebSocket proxying, where a Worker sits between a client and a backend.\" Messages are capped at 32 MiB (33,554,432 bytes); larger closes the socket with code 1009. You cannot inspect data flowing over a pass-through WebSocket.",
      "source": "https://developers.cloudflare.com/workers/runtime-apis/websockets/"
    },
    {
      "claim": "Cloudflare's proxy read timeout is 125 s by default, with a 30 s write timeout",
      "detail": "Error 524 fires when \"the origin did not provide an HTTP response before the default 125 seconds\" Proxy Read Timeout; there is also a 30-second write timeout. Cloudflare's advice for requests over 125 s is to move them to a non-proxied subdomain. Enterprise can raise the 524 timeout to 6,000 s via Cache Rules or the zone-settings API. Practical rule for the SSE progress stream: emit a heartbeat comment or event every 15\u201330 s, well inside both windows.",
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
      "detail": "Supported presigned operations: GET, HEAD, PUT, DELETE (no POST/multipart-form). Expiry 1 second to 7 days (604,800 s). Verbatim: presigned URLs work with \"the S3 API domain (`<ACCOUNT_ID>.r2.cloudflarestorage.com`) and cannot be used with custom domains.\" For signed access on a custom domain you would need WAF HMAC token validation instead. So keep `HIDEVIDEO_BUCKET_ORIGIN` pointed at the `*.r2.cloudflarestorage.com` endpoint \u2014 which is exactly what the CSP `connect-src`/`img-src`/`media-src` in emit-headers.mjs already covers.",
      "source": "https://developers.cloudflare.com/r2/api/s3/presigned-urls/"
    },
    {
      "claim": "CORS is still required on the bucket even with a valid presigned URL",
      "detail": "\"Without a CORS policy, browser-based uploads and downloads using presigned URLs will fail, even though the presigned URL itself is valid.\" Fields: `AllowedOrigins`, `AllowedMethods`, `AllowedHeaders`, `ExposeHeaders`, `MaxAgeSeconds`. \"Origin values must match exactly\" \u2014 `scheme://host[:port]`, no trailing slash and no path component.",
      "source": "https://developers.cloudflare.com/r2/buckets/cors/"
    },
    {
      "claim": "Custom domains are the production answer for public R2 reads; r2.dev is not",
      "detail": "\"Public access through `r2.dev` subdomains is rate-limited and should only be used for development purposes.\" A custom domain \"allows you to use Cloudflare Cache to accelerate access to your R2 bucket\" and enables WAF custom rules, Bot Management and access controls; r2.dev enables none of those. Note the tension with the previous fact: presigned URLs require the S3 endpoint, so presigned GETs get no Cloudflare cache. Use a custom domain only for objects you are willing to make publicly readable.",
      "source": "https://developers.cloudflare.com/r2/buckets/public-buckets/"
    },
    {
      "claim": "Rate limiting rules: what you actually get per plan",
      "detail": "Number of rules: **Free 1, Pro 2, Business 5**, Enterprise-with-app-security 100. Counting characteristics: **Free and Pro can only count by IP**; Business/Enterprise add path, host, header, cookie, query, ASN, country. Counting periods: Free/Pro up to 1 minute (API values include 10, 60); Business/Enterprise up to 65,535 s. Free/Pro/Business \"cannot select a duration when using a challenge action \u2014 their rate limiting rule will always perform request throttling.\" Rules are zone-level; account-level rulesets are Enterprise. Rate limiting runs in the `http_ratelimit` phase, after custom rules.",
      "source": "https://developers.cloudflare.com/waf/rate-limiting-rules/"
    },
    {
      "claim": "WAF custom rules and managed rules on the cheap plans",
      "detail": "Custom rules: **Free 5**, Pro 20, Business 100, Enterprise 1,000; supported actions on Free/Pro/Business are \"All except Log\" (Block, Managed Challenge, JS Challenge, Skip are available). Managed rules: the **Cloudflare Free Managed Ruleset is available on all plans**; the Cloudflare Managed Ruleset and the OWASP Core Ruleset require Pro or above.",
      "source": "https://developers.cloudflare.com/waf/custom-rules/"
    },
    {
      "claim": "Concrete free-plan login protection for this app",
      "detail": "Spend the single Free rate limiting rule on the login POST, with a WAF custom rule as backup. Rate limiting rule expression: `(http.request.uri.path eq \"/api/auth/login\" and http.request.method eq \"POST\")`, characteristic IP, period 60, requests 10, action Block. Because Free counts by IP only and caps the period at 1 minute, this stops naive credential stuffing but not a distributed attempt. Note also: \"Cloudflare may count Workers subrequests on the same zone as separate requests, which will cause a rate limiting rule to trigger sooner than expected\" \u2014 exclude them with `cf.worker.upstream_zone` if you ever fetch back into your own zone (this design fetches fly.dev, so it does not apply).",
      "source": "https://developers.cloudflare.com/waf/rate-limiting-rules/best-practices/"
    },
    {
      "claim": "GitHub Actions deploy: cloudflare/wrangler-action, and a version discrepancy to be aware of",
      "detail": "Cloudflare's CI/CD docs page still shows `uses: cloudflare/wrangler-action@v3`. The action's own repository documents `uses: cloudflare/wrangler-action@v4` as current, and the GitHub releases API confirms **v4.0.0 published 2026-05-12** (latest v3 was v3.15.0, 2026-04-15). Pin `@v4` for a new project. Minimal workflow: `- uses: actions/checkout@v6` then `- uses: cloudflare/wrangler-action@v4` with `apiToken: ${{ secrets.CLOUDFLARE_API_TOKEN }}` and `accountId: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}`.",
      "source": "https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/"
    },
    {
      "claim": "How the deploy API token is scoped",
      "detail": "Dashboard \u2192 Account API tokens \u2192 Create Token \u2192 Permission policies \u2192 Custom \u2192 the **\"Edit Cloudflare Workers\"** template, which grants: Account \u00b7 Account Settings (Read), Workers Scripts (Edit), Workers KV Storage (Edit), Workers R2 Storage (Edit); Zone \u00b7 Workers Routes (Edit). Cloudflare's guidance is to scope it to the single account you deploy to and to narrow permissions further where possible \u2014 this project needs no KV, so drop Workers KV Storage; drop Workers R2 Storage too unless CI touches the bucket. Store the token as a repository secret, never in the repo: it \"gives access to deploy Workers on your account.\"",
      "source": "https://developers.cloudflare.com/fundamentals/api/reference/permissions/"
    }
  ],
  "gotchas": [
    "**The CSP will silently vanish if you ever serve assets through the Worker.** `_headers` applies only to responses the asset layer serves directly. The moment someone \"fixes\" routing by adding a catch-all Worker handler that calls `env.ASSETS.fetch(request)`, every security header emit-headers.mjs generates \u2014 the whole strict CSP with its script hashes \u2014 stops being sent, with no error and no build failure. Keep `run_worker_first` to exactly `[\"/api/*\", \"/ws/*\"]` and let the asset layer own `/`. Anything the Worker must return (an error page, a redirect) needs its headers set in code.",
    "**The 2,000-character-per-line cap on `_headers` sits directly on the CSP line, which is already 778 chars with 9 hashes.** Roughly 22 more inline-bootstrap hashes and it overflows. And the obvious workaround is a trap: `_headers` joins a repeated header \"with a comma separator\", and a browser treats a comma-separated CSP as *multiple policies that must all allow* the resource \u2014 so splitting the hash list across two rules would block every script rather than allow more. If you approach the cap, the fix is fewer distinct inline bootstraps (or moving the header into the Worker for HTML only, accepting the point above), not splitting the rule.",
    "**The Go WebSocket Origin check will reject every connection.** deploy/local-edge/proxy.inc forwards `Host: $http_host` verbatim, and the comment says the WS origin check \"compares the Host it is given against the Origin the browser sent\" \u2014 and asserts \"Cloudflare does the same in production.\" It does not. A Worker subrequest to `https://<app>.fly.dev/ws` carries `Host: <app>.fly.dev`; Workers derive the Host from the subrequest URL and you cannot spoof it to `hidevideo.pro`. The Origin header still says `https://hidevideo.pro`, so Host != Origin and the handshake is refused. Fix before cutover: compare Origin against a configured `HIDEVIDEO_ALLOWED_ORIGIN`, or have the Worker set `X-Forwarded-Host` and trust it only when a shared-secret header is present.",
    "**The public `*.fly.dev` hostname bypasses everything you configure at Cloudflare.** The one rate limiting rule on `/api/auth/login`, the WAF Free Managed Ruleset, and the 5 custom rules all live at the edge. `https://<app>.fly.dev/api/auth/login` is reachable directly and answers without any of it. Either bind the Go listener to a Fly private address and reach it over a Tunnel/private network, or require a long shared secret header on every request that the Worker injects and the Go app rejects when absent.",
    "**On the Workers Free plan an overage takes out your API while the site keeps loading.** Requests matching `run_worker_first` do not fall back to asset serving \u2014 they get a flat 429. So the SPA renders and every fetch fails, which reads as an app bug rather than a quota. A single SSE progress stream and a single WebSocket each count as one request against the 100k/day, so normal use is cheap, but any scripted hammering of `/api/auth` spends the budget. The $5 Workers Paid plan removes both the cap and the 10 ms CPU limit.",
    "**The strangler split cannot be expressed as configuration.** deploy/local-edge/nginx.conf routes `/api/export/` to Go or to the Python monolith *depending on the `resolution` query parameter*, plus a per-prefix list of cut-over routes. No Cloudflare rules product does query-param-based origin selection below Enterprise (DNS-record override in Origin Rules is Enterprise-only). This logic has to live in the Worker's JavaScript, and it has to be kept in step with `go/internal/httpapi/server.go` the same way the nginx location list is \u2014 the Worker is now a second copy of that list.",
    "**SSE can stall on the first event because of default response-body buffering.** `response_body_buffering: standard` means Cloudflare inspects a prefix of the body for WAF/Bot Management before releasing it. If the Go control plane's first progress event is small, it may sit in that prefix until more bytes arrive. Send an immediate padding comment (`: ` plus filler, then `\\n\\n`) as the first thing on the stream, or set `response_body_buffe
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


TARGET: Cloudflare, serving the static SPA at the root and proxying /api and /ws to the Fly app
on the same origin.

Find out, current as of now:
1. Cloudflare Pages vs Cloudflare Workers Static Assets - which is the current recommended way to
   host a static site, whether Pages is still being developed or is in maintenance, and which one
   a new project should choose in 2026. This matters: do not recommend a deprecated product.
2. Serving a static export at / while routing /api/* and /ws/* to an origin on ANOTHER host, on
   the same public hostname. Give the concrete mechanism as it exists now - is it a _routes.json,
   a Worker in front, Origin Rules, a DNS record plus path-based rules, or something else? Give
   the exact configuration.
3. Custom headers for a static deployment: the current file format and its limits (this repo
   generates headers including a strict Content-Security-Policy with script hashes - see
   webapp/scripts/emit-headers.mjs). Are there size or count limits on the headers file?
4. WebSockets through Cloudflare's proxy to a non-Cloudflare origin: what is required, what
   timeouts apply, and anything about Server-Sent Events specifically - buffering, the
   X-Accel-Buffering header, and whether Cloudflare holds a streamed response.
5. The R2 side: serving objects with presigned S3-style GET URLs to a browser from a different
   origin - CORS requirements, and whether the S3 endpoint or a custom domain is preferred now.
6. Rate limiting and WAF on the free or cheapest paid plan: what is actually available, and how
   to protect a login endpoint.
7. Deploying from GitHub Actions: current recommended action, and how the API token is scoped.
8. Cost, in real numbers, for a low-traffic site.
````
