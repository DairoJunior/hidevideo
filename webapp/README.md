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

## Running it locally

`deploy/local-edge` serves the whole thing in the shape it deploys in:

- **:8081** — this app at the root, with `/api` and `/ws` proxied to Go. One
  origin, exactly as Cloudflare will arrange it.
- **:8080** — the old `frontend/`, against the same API, so the two can be used
  side by side while the rewrite proceeds.

Rebuild with `npm run build` and the proxy picks up both the files and the
regenerated policy.
