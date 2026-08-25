# The public edge

One Cloudflare Worker serves `https://hidevideo.pro`: the Next static export at
`/`, and a proxy to the Go control plane on Fly for `/api/*` and `/ws/*`.

- [`wrangler.toml`](wrangler.toml) — the asset layer, the route list, the origins.
- [`worker.js`](worker.js) — the proxy, and the same route list a second time.
- [`../../tests/test_cloudflare_edge.py`](../../tests/test_cloudflare_edge.py) —
  checks the two lists agree, that neither publishes `/internal/*`, and that
  every route the Go server registers is one the edge admits.

## Deploying

```sh
cd webapp && npm run build && cd ..
npx wrangler deploy --config deploy/cloudflare/wrangler.toml
```

The build has to come first. `[assets] directory` is uploaded as it is found, so
an empty or stale `webapp/out` deploys an empty or stale site and says nothing.

Two settings that are not in this directory and have to be on:

- **WebSockets**, zone-wide: Network → WebSockets → On. Supported on every plan,
  off by nothing but the switch. `/ws/progress/{job_id}` is dead without it.
- **The Worker's route**, which `wrangler deploy` creates from the
  `[[routes]] custom_domain = true` entry, along with the DNS record.

## Why a Worker and not Pages, or Rules

Cloudflare's Pages landing page now says "Start new projects with Workers", and
Workers is where static assets, `run_worker_first` and the WebSocket APIs are.
Pages still works; it is not where the investment is.

The pure-configuration alternatives cannot do this split. Origin Rules can
override the resolved origin per path — on Enterprise. Free, Pro and Business get
only the destination-port override, so "send `/api/*` to another host" is not
available as a rule. Snippets start at Pro and cap at 5 ms of execution, which is
not a WebSocket proxy. The Worker is the mechanism, not a preference.

## The route list is the security boundary

`run_worker_first` in `wrangler.toml` decides what reaches Worker code at all.
Anything it does not name is served straight from the asset layer and never
touches an origin — so the list is not a performance tuning knob, it is what is
published.

`/internal/*` is absent from it. Those eight routes are the worker callbacks —
`/internal/jobs/{id}/{progress,complete,fail}`,
`/internal/uploads/{id}/{validated,rejected}`,
`/internal/media-tasks/{id}/{complete,fail}`, `/internal/workers/{id}/models` —
and the completion and validation ones are what move job state. A request for one
through this hostname gets the 404 page. The workers reach them at the Fly
hostname instead: `engine/beam_app.py` documents `HIDEVIDEO_API_BASE_URL` as the
Fly hostname for exactly this reason.

`/health/live` and `/health/ready` are absent too, for a smaller reason: Fly's
checks reach the machine directly, so nothing needs them public.

`worker.js` repeats the list as `GO_PATHS` and `PYTHON_PATHS` and refuses
anything else with a 404. That is deliberate duplication — the two have to agree,
and a mistake in one of them should not be enough to publish a state-changing
route. The test compares them.

## What is still reachable, and is not solved here

**`https://hidevideo-api.fly.dev` answers from the internet.** Everything
configured at Cloudflare — the rate limiting rule on the login POST, the Free
Managed Ruleset, the custom rules — lives at the edge, and the Fly hostname
bypasses all of it. So `/internal/*` is off the *public* hostname and off the
WAF's path, but it is not unreachable: the shared secret in
`HIDEVIDEO_INTERNAL_API_TOKEN` is what protects those eight routes, and it is the
only thing protecting them.

Closing that needs one of two things, and both are decisions rather than
configuration:

1. Bind the Go listener to a Fly private address and reach it over a Tunnel or
   Fly's private network, so the app has no public hostname at all. The Beam
   workers then need a path in — which is the part that makes this a design
   change and not a setting.
2. Have the Worker inject a long secret header on every request and have the Go
   app refuse requests without it. Cheap to add, and it makes the Worker a hard
   dependency of the API: a Worker deploy that drops the header takes the site
   down.

Neither is done. It is the next thing to decide about the edge.

## The two paths that are still Python

`/api/desktop/` and `/api/billing/hubla/webhook` go to `PYTHON_ORIGIN`, which is
**empty**, because this repository does not record where the Python monolith is
deployed in production. Requests to them answer 503 until it is set.

That is deliberately not a fall-through to Go. `fly.toml` sets
`HIDEVIDEO_DESKTOP_PAIRING=0`, so the Go build does not register the desktop
routes at all, and `HIDEVIDEO_BILLING_SHADOW=1`, so the Go webhook handler
records what it would have done and changes nothing — a real Hubla webhook
arriving there would be acknowledged and dropped, which is worse than a 503.

## Timeouts and streaming, which this proxy depends on

- **Cloudflare's proxy read timeout is 125 s**, with a 30 s write timeout; past
  it, error 524. `progress_stream.go` beats every 15 seconds, comfortably inside
  both.
- **A Worker holds a response open as long as the client is connected.** There is
  no wall-clock cap on the SSE stream or the socket; the CPU limit applies to
  time spent executing, and a pass-through `fetch` spends almost none.
- **Response body buffering** defaults to `standard`, which lets Cloudflare
  inspect a prefix of the body. If the first SSE event arrives late, a
  Configuration Rule setting `response_body_buffering: none` on `/api/progress/*`
  is the lever — at the cost of the inspection that WAF and Bot Management do.
- **Cloudflare closes idle WebSockets** on a timeout it does not publish below
  Enterprise, and a Cloudflare release can drop open connections. The client has
  to reconnect either way, which `webapp` already does.

## `_headers` applies to the assets and not to the proxy

`webapp/out/_headers` is generated by `webapp/scripts/emit-headers.mjs` and is
applied by the asset layer — including the CSP with its script hashes. It is
**not** applied to anything this Worker returns, which Cloudflare states
explicitly and which includes the `run_worker_first` case. Headers on `/api/*`
and `/ws/*` responses are whatever the Go app sets, and that is the right place
for them.

## WAF, on the Free plan

One rate limiting rule and five custom rules, so spend them deliberately. The
login POST is the one worth the rate limiting rule:

```
(http.request.uri.path eq "/api/auth/login" and http.request.method eq "POST")
```

characteristic IP, period 60 s, 10 requests, action Block. Free counts by IP only
and caps the period at one minute, so this stops naive credential stuffing and not
a distributed attempt — `HIDEVIDEO_TRUSTED_PROXIES` and the Go login limiter are
the other half. The Free Managed Ruleset is available on every plan and should be
on; the Cloudflare Managed Ruleset and the OWASP set need Pro.
