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

const GO_PATHS = ["/api/", "/ws/"];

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
    // and Upgrade headers through as sent. Nothing is added — in particular no
    // X-Forwarded-Host, which would be a header the origin has to decide
    // whether to trust, and the configured-origin comparison means it does not
    // need one.
    return fetch(new Request(target, request));
  },
};
