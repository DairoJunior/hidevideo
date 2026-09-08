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
- **The Worker's route**, which `wrangler deploy` attaches to the existing
  proxied `hidevideo.pro` DNS record. Keep that record orange-clouded: a Route
  only runs on a hostname proxied by Cloudflare.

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
hostname instead: `engine/runpod_handler.py` documents `HIDEVIDEO_API_BASE_URL` as the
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

**Decided on 29 August: the Worker injects a secret header.** The second of the
two options below, and it is now implemented rather than proposed.

`worker.js` sets `X-HideVideo-Edge-Auth` on every request it forwards to the Go
origin, from the `EDGE_AUTH_TOKEN` secret, and
`go/internal/httpapi/edge_auth.go` refuses anything on `/api/` or `/ws/` that
arrives without it. It deliberately does not send that control-plane credential
to `PYTHON_ORIGIN`, which neither validates nor needs it. Addressing
`hidevideo-api.fly.dev` directly now costs the secret.

    wrangler secret put EDGE_AUTH_TOKEN
    fly secrets set HIDEVIDEO_EDGE_AUTH_TOKEN=<the same value>

**Set the Worker's first.** With the Fly secret set and the Worker's missing,
every request 403s — the Worker becomes a hard dependency of the API, which is
the cost of this option and is the reason both halves fail open when unset. A
local stack has no Worker in front of it and sets neither, so the check is off
and behaves exactly as it did before.

**Be precise about what this does not close.** It does not protect `/internal/*`,
and `edge_auth.go` exempts those eight routes explicitly. The Runpod workers reach
them at the Fly hostname without traversing Cloudflare at all — that is what
`HIDEVIDEO_API_BASE_URL` is — so requiring an edge header there would break every
callback, and giving the workers the header would put it inside a Runpod container
and destroy the only thing it asserts. **`HIDEVIDEO_INTERNAL_API_TOKEN` remains
the sole control on the eight callbacks.** `/health/*` is exempt for a different
reason: a probe that failed on a missing header would pull the app out of Fly's
load balancer at the moment the Worker was misconfigured, turning a header typo
into an outage.

What it does close is the rest — the login rate limit, the Managed Ruleset and
the custom rules can no longer be skipped by asking the origin by name.

Closing `/internal/*` too still needs the other option, and it is still a design
change rather than a setting:

1. Bind the Go listener to a Fly private address and reach it over a Tunnel or
   Fly's private network, so the app has no public hostname at all. The Runpod
   workers then need a path in — which is the part that makes this a design
   change. **Still open**, and now the only remaining exposure at this boundary.
2. ~~Have the Worker inject a long secret header~~ — done, above.

`tests/test_cloudflare_edge.py::EdgeHeaderTests` holds the two halves together:
the header name in `worker.js` against the one in `edge_auth.go`, the delete of
any client-supplied header before the set, and the Go exemptions against the
prefixes this file withholds. A drift in the name alone would 403 every request
the Worker forwards.

## The two paths that are still Python

`/api/desktop/` and `/api/billing/hubla/webhook` go to `PYTHON_ORIGIN`, which is
**empty**, because this repository does not record where the Python monolith is
deployed in production. Requests to them answer 503 until it is set.

**Decided on 29 August: both are out of scope for the first release.** The empty
value is the intended configuration and not an unfinished one. Desktop pairing
and Hubla billing do not ship in the first launch — `fly.toml` already has
`HIDEVIDEO_DESKTOP_PAIRING=0` and `HIDEVIDEO_BILLING_SHADOW=1`, the SPA links to
neither surface, and the 503 is the correct answer for a path that is published
but deliberately unserved.

What this means for the launch checklist: neither route needs an origin, neither
needs testing against one, and the billing shadow comparison is not a launch
gate. What it costs: customers cannot pair the desktop app, and Hubla
entitlement changes are not applied by this stack during the first release —
whatever handles them today keeps handling them, unchanged, because nothing here
takes that traffic. Setting `PYTHON_ORIGIN` and flipping the two flags is the
work that ends this exclusion, and it is a later slice.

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
