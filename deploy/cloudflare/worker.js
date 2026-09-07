// The public edge in front of the Go control plane.
//
// Cloudflare's asset layer serves the Next export at `/` on its own; this code
// only runs for the prefixes `run_worker_first` in wrangler.toml names, and its
// whole job is to forward those to an origin and hand the response back
// untouched.
//
// Two things it deliberately does not do:
//
// It does not route `/internal/*`. The eight worker callbacks are absent from
// `run_worker_first` and absent from PREFIXES below — twice, because these two
// lists have to agree and a mistake in one of them should not be enough to
// publish a state-changing route. `tests/test_cloudflare_edge.py` checks that
// they agree and that neither one grew an `/internal` entry.
//
// It does not try to make `Host` match `Origin`. `fetch()` derives the outbound
// Host from the URL it is given and a Worker cannot override it — Origin Rules
// can, but the DNS-record override is Enterprise-only. So the origin server
// sees `Host: hidevideo-api.fly.dev` while the browser's `Origin` is still
// `https://hidevideo.pro`, and the Go side compares Origin against
// ADVERSARIAL_VIDEO_ALLOWED_ORIGINS rather than against Host for that reason.
// Before that variable was read, this shape refused every admin mutation and
// every WebSocket upgrade.

// Path prefixes this Worker will forward, and where each one goes. Longest
// match wins, so the Python entries take precedence over the `/api/` catch-all.
const PYTHON_PATHS = [
  // Still Python because the cutover has not moved them, not because they
  // belong there:
  //
  // `/api/desktop/` — fly.toml sets HIDEVIDEO_DESKTOP_PAIRING=0, so the Go
  // build does not register these routes at all.
  //
  // The Hubla webhook — fly.toml sets HIDEVIDEO_BILLING_SHADOW=1, so the Go
  // handler records what it would have done and changes nothing. Sending a
  // real webhook there would drop an entitlement change on the floor.
  "/api/desktop/",
  "/api/billing/hubla/webhook",
];

// `/health/ready` sits in this list and nowhere else in `/health/`. The SPA
// reads it as the capability document — `direct_r2_upload` decides which upload
// transport webapp/src/lib/upload.ts uses — and reading it through the edge is
// the only way a browser on the public hostname can. `/health/live` stays out:
// it is Fly's probe against the machine and no client has a use for it.
//
// It is forwarded with the edge header like anything else going to Go, and the
// Go side ignores it: edgeAuthExemptPrefixes exempts all of `/health/`, so a
// misconfigured Worker cannot take the app out of Fly's load balancer.
const GO_PATHS = ["/api/", "/ws/", "/health/ready"];

// Proof to the origin that a request came through this Worker. The Go side
// reads the same name from go/internal/httpapi/edge_auth.go and
// `tests/test_cloudflare_edge.py` holds the two together.
//
// It is not a control on `/internal/*`: those never reach this Worker at all —
// Runpod calls them at the Fly hostname — and they keep
// HIDEVIDEO_INTERNAL_API_TOKEN as their only control. See the README.
const EDGE_AUTH_HEADER = "X-HideVideo-Edge-Auth";

// What a path the edge is meant to serve answers when its origin is not
// configured. A 5xx and not a 404, because the path exists and the deployment is
// the thing that is incomplete — and emphatically not a fall-through to the
// other origin, which for the two paths above would mean handing a real billing
// webhook to a handler running in shadow mode.
const NO_ORIGIN_STATUS = 503;

/** Which origin a path belongs to, or null if the edge does not serve it. */
function originFor(pathname, env) {
  for (const prefix of PYTHON_PATHS) {
    if (pathname === prefix || pathname.startsWith(prefix)) {
      return { name: "python", base: env.PYTHON_ORIGIN };
    }
  }
  for (const prefix of GO_PATHS) {
    if (pathname.startsWith(prefix)) {
      return { name: "go", base: env.GO_ORIGIN };
    }
  }
  return null;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const origin = originFor(url.pathname, env);

    if (origin === null) {
      // Only reachable if run_worker_first and this file have drifted apart.
      // Refusing here rather than forwarding is the point: the paths that are
      // not in either list are the ones that must not be published.
      return new Response("Not found\n", {
        status: 404,
        headers: { "content-type": "text/plain; charset=utf-8" },
      });
    }

    if (!origin.base) {
      return new Response(`No ${origin.name} origin is configured for this path\n`, {
        status: NO_ORIGIN_STATUS,
        headers: {
          "content-type": "text/plain; charset=utf-8",
          "cache-control": "no-store",
        },
      });
    }

    const target = new URL(url.pathname + url.search, origin.base);

    // One fetch for every kind of request this proxies, including the WebSocket
    // handshake and the SSE stream.
    //
    // The handshake works because the Response Cloudflare returns for a 101
    // carries a `webSocket`, and returning that Response hands the socket to
    // the client. Terminating it here instead would mean pumping every frame
    // through Worker code — CPU billed per message, a 32 MiB frame cap to
    // enforce, and the `allowHalfOpen` caveat in the runtime docs.
    //
    // The stream works because the body is a ReadableStream and a Worker holds
    // it open as long as the client is connected. What it needs from the origin
    // is a heartbeat inside Cloudflare's 125-second proxy read timeout, and
    // go/internal/httpapi/progress_stream.go beats every 15 seconds.
    //
    // `new Request(target, request)` carries the method, body, cookie, Origin
    // and Upgrade headers through as sent. No X-Forwarded-Host is added, which
    // would be a header the origin has to decide whether to trust, and the
    // configured-origin comparison means it does not need one.
    const outbound = new Request(target, request);

    // The one header this Worker adds for the Go origin, and the reason it is
    // deleted first.
    //
    // `hidevideo-api.fly.dev` answers the internet, so everything configured
    // here — the rate limit on the login POST, the Managed Ruleset, the custom
    // rules — is bypassed by addressing the origin by name. With
    // HIDEVIDEO_EDGE_AUTH_TOKEN set on the Fly app and EDGE_AUTH_TOKEN set here,
    // the Go side refuses anything on `/api/` or `/ws/` that arrives without
    // this header, so that bypass costs a secret.
    //
    // Deleted unconditionally before it is set, because a client may send
    // whatever headers it likes: forwarding a caller's own
    // X-HideVideo-Edge-Auth would let a guess at the secret be tested through
    // the edge, and leaving it in place when this Worker has no token
    // configured would let a client assert the one thing the header means.
    // Deleting it for every origin also keeps a caller from sending the Go
    // control-plane credential to Python through this proxy. The replacement
    // is scoped to Go: the Python origin neither validates nor needs it.
    outbound.headers.delete(EDGE_AUTH_HEADER);
    if (origin.name === "go" && env.EDGE_AUTH_TOKEN) {
      outbound.headers.set(EDGE_AUTH_HEADER, env.EDGE_AUTH_TOKEN);
    }

    return fetch(outbound);
  },
};
