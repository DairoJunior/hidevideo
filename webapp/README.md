# webapp

The HideVideo single-page app: a Next.js static export served by Cloudflare
Pages, talking to the Go control plane on Fly.

## Why a static export

There is no server here. Cloudflare serves these files at the root of the site
and routes `/api` and `/ws` to the Fly app, so the two halves share an origin —
which is what lets the API's `SameSite=Strict` session cookie work at all, and
means this code never holds a token. Everything is fetched from the browser at
runtime; there are no server components and no route handlers.

## Commands

    npm run dev        # local development server
    npm run typecheck  # tsc --noEmit, strict
    npm run build      # export to out/, then emit the CSP headers
    npm run verify     # typecheck + build + bundle scan; what CI runs

## The two build gates

`npm run build` finishes by running `scripts/emit-headers.mjs`, which writes
`out/_headers` for Cloudflare Pages and `deploy/local-edge/spa-headers.inc` for
the development proxy. Both carry the same Content-Security-Policy, and that
policy has **no `unsafe-inline`**: the script hashes the inline bootstrap Next
emitted for that exact build and names those hashes in `script-src`. A script
that was not in the build cannot run. Generating both files from one place is
deliberate — a CSP that is strict in production and lax in development is one
that gets discovered in production.

The policy also has to name the bucket. The direct upload PUTs each part to a
presigned URL on the bucket's own origin, which is a `fetch` and so falls under
`connect-src` — `'self'` alone blocks it. That origin is not knowable from the
code (an R2 account endpoint in production, a MinIO address locally), so it
comes from `HIDEVIDEO_BUCKET_ORIGIN` at build time. Unset means same-origin
only, which is correct for a build whose uploads go through the API and which
shows no result media.

It also covers `img-src` and `media-src`, because the comparison on the job
screen loads the original and the result straight from the bucket after a
redirect. A local build therefore wants
`HIDEVIDEO_BUCKET_ORIGIN=http://127.0.0.1:9000` — see `deploy/local-edge`.

`scripts/check-bundle.mjs` refuses to ship a bundle containing a real model or
technique name. The product's confidentiality rests on the API masking those
before serialisation (`backend/auth/labels.py` and its Go port); that control
is worth nothing if the same names are sitting in the JavaScript. The list is
read from `labels.py` itself rather than copied, because a name added there and
not here would be exactly the leak this exists to stop.

Some entries in that list are ordinary words — `clip` is a CSS property and
React ships `clipPath` and `clipboardData` — so all-lowercase and all-uppercase
names are matched only as whole quoted strings, on the reasoning that a leak
arrives as a *value*. Everything with a digit, a separator or mixed case is
matched anywhere, which covers the names that actually identify a model.

## Uploads

`src/lib/upload.ts` is the only place a file leaves the browser. It asks
`/health/ready` which transport is available rather than guessing:

- **direct** — presigned parts PUT straight to the bucket, so the bytes never
  pass through the API. Production.
- **chunked** — appended to the API in order. This is what a local stack has:
  `engine/environment_policy.py` refuses to start a local process with direct
  upload enabled, so the flag is off there by policy. It is also the fallback
  when the direct path answers 503, which is what the API returns when the
  bucket is unreachable.

The direct path has one behaviour worth knowing about. Completing an upload
only assembles the object — a worker opens it afterwards — so the upload sits
`uploaded_unverified` and `POST /api/process` refuses it. The client waits for
that verdict, and the screen says so: the wait is its own phase with an
indeterminate bar, because a full bar that is not finished reads as broken.

## Watching a job

`src/lib/progress.ts` tries three transports in order — server-sent events, a
WebSocket, then polling `/api/status` — because which one works depends on what
sits between the browser and the API. SSE is first for being plain HTTP: it
survives a proxy that will not carry an Upgrade, and `EventSource` reconnects on
its own using the `retry:` the server sends.

The demotion rule is the part worth knowing. A transport is abandoned only if it
*never delivered a frame*. Once one has worked, a later drop is a network event
rather than evidence the transport is unavailable — and `EventSource` reports
the server closing a finished stream as an error, so demoting on any error would
move every completed job down the ladder for no reason.

## Running it locally

`deploy/local-edge` serves the whole thing in the shape it deploys in:

- **:8081** — this app at the root, with `/api` and `/ws` proxied to Go. One
  origin, exactly as Cloudflare will arrange it.
- **:8080** — the old `frontend/`, against the same API, so the two can be used
  side by side while the rewrite proceeds.

Rebuild with `npm run build` and the proxy picks up both the files and the
regenerated policy.
