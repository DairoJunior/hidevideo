"""What has to be true of the edge for the control plane to be reachable and for
`/internal/*` to stay unreachable.

The route list exists twice on purpose — `run_worker_first` in
`deploy/cloudflare/wrangler.toml` decides what reaches Worker code at all, and
the allowlist in `deploy/cloudflare/worker.js` decides where it goes — so the
first thing here is that the two agree. A state-changing route should not become
public because one list grew an entry the other did not.

The rest is the comparison nobody makes by hand: every route the Go server
actually registers, read out of its source, against what the edge does with it.
That is how a route added under a new prefix gets noticed before it 404s at the
edge, and how an `/internal/` route added later gets noticed if the edge starts
carrying it.
"""

import ast
import re
import unittest
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None

REPO_ROOT = Path(__file__).resolve().parents[1]
EDGE = REPO_ROOT / "deploy" / "cloudflare"
WRANGLER = EDGE / "wrangler.toml"
WORKER = EDGE / "worker.js"
HTTPAPI = REPO_ROOT / "go" / "internal" / "httpapi"

# Routes the Go server registers but the edge deliberately does not publish.
# `/internal/*` is the decision this file exists to hold: the worker callbacks
# are the ones that move job state, and the workers reach them at the Fly
# hostname instead. `/health/*` is here because Fly's own checks reach the
# machine directly, so nothing in it needs to be public by default.
UNPUBLISHED_PREFIXES = ("/internal/", "/health/")

# The exceptions carved out of the line above: paths under an unpublished prefix
# that the edge publishes anyway, one at a time and never as a wildcard.
#
# `/health/ready` is the SPA's capability document, not a probe. It reports
# `direct_r2_upload`, which webapp/src/lib/upload.ts reads to choose an upload
# transport; a client that cannot reach it assumes the bucket is unavailable and
# falls back to the legacy chunked routes, which Go never implemented. Withheld,
# it turns every upload into a 404 on `/api/uploads/start`.
PUBLISHED_EXCEPTIONS = ("/health/ready",)

# What the Go middleware must exempt from the edge header, which is a different
# question from what the edge publishes: `/health/ready` is published *and*
# exempt. Requiring the header on `/health/` would take the app out of Fly's load
# balancer the moment the Worker was misconfigured, and the probes that keep it
# there never traverse Cloudflare.
EDGE_AUTH_EXEMPT_PREFIXES = ("/internal/", "/health/")


def _is_withheld(path: str) -> bool:
    """Whether the edge is meant to refuse `path` on the public hostname."""
    if path in PUBLISHED_EXCEPTIONS:
        return False
    return path.startswith(UNPUBLISHED_PREFIXES)


def _js_string_list(source: str, name: str) -> list[str]:
    """The strings in a `const NAME = [...]` array in the Worker.

    Read rather than executed, which is the same reason
    tests/test_beam_deployment.py reads Python source: there is no JavaScript
    runtime in this suite, and the values are literals either way.
    """
    match = re.search(rf"const\s+{re.escape(name)}\s*=\s*\[(.*?)\]\s*;", source, re.DOTALL)
    if match is None:
        raise AssertionError(f"{WORKER.name} no longer defines {name} as an array literal")
    return re.findall(r"""["']([^"']+)["']""", match.group(1))


def _go_routes() -> set[str]:
    """Every `"<METHOD> /path"` pattern registered in go/internal/httpapi."""
    routes = set()
    pattern = re.compile(r'"(?:GET|POST|PUT|PATCH|DELETE) (/[^"]*)"')
    for path in sorted(HTTPAPI.glob("*.go")):
        if path.name.endswith("_test.go"):
            continue
        routes.update(pattern.findall(path.read_text(encoding="utf-8")))
    if not routes:
        raise AssertionError("no routes found in go/internal/httpapi; the registration style changed")
    return routes


class EdgeConfigTests(unittest.TestCase):
    def setUp(self):
        if tomllib is None:  # pragma: no cover - depends on the interpreter
            self.skipTest("needs tomllib (Python 3.11+)")
        self.config = tomllib.loads(WRANGLER.read_text(encoding="utf-8"))
        self.worker = WORKER.read_text(encoding="utf-8")
        self.first = self.config["assets"]["run_worker_first"]
        self.forwarded = _js_string_list(self.worker, "GO_PATHS") + _js_string_list(
            self.worker, "PYTHON_PATHS"
        )

    def test_the_two_route_lists_agree(self):
        # run_worker_first uses glob patterns, the Worker uses prefixes, so they
        # are compared as the set of prefixes each one admits.
        admitted = {pattern.rstrip("*") for pattern in self.first}
        for path in self.forwarded:
            self.assertTrue(
                any(path.startswith(prefix) for prefix in admitted),
                f"worker.js forwards {path}, which run_worker_first does not admit — "
                f"the request would be served from the asset layer instead",
            )
        for prefix in admitted:
            self.assertTrue(
                any(path.startswith(prefix) or prefix.startswith(path) for path in self.forwarded),
                f"run_worker_first admits {prefix}* but worker.js forwards nothing "
                f"under it, so those requests reach Worker code and 404",
            )

    def test_neither_list_publishes_an_unpublished_prefix(self):
        for pattern in self.first:
            self.assertFalse(
                _is_withheld(pattern),
                f"run_worker_first admits {pattern}, which is deliberately not "
                f"reachable through the public hostname",
            )
        for path in self.forwarded:
            self.assertFalse(
                _is_withheld(path),
                f"worker.js forwards {path}, which is deliberately not reachable "
                f"through the public hostname",
            )

    def test_an_exception_is_an_exact_path_and_never_a_wildcard(self):
        # The carve-outs are the dangerous part of this file: `/health/*` in
        # either list would publish `/health/live` too, and a glob under
        # `/internal/` would publish the callbacks that move job state. An
        # exception has to name one path exactly.
        for pattern in self.first:
            if pattern in PUBLISHED_EXCEPTIONS:
                continue
            self.assertFalse(
                pattern.rstrip("*").startswith(UNPUBLISHED_PREFIXES),
                f"run_worker_first admits {pattern}; a withheld prefix may only be "
                f"opened one exact path at a time, and {pattern} is not one of "
                f"{PUBLISHED_EXCEPTIONS}",
            )

    def test_every_published_go_route_is_reachable(self):
        unreachable = []
        for route in sorted(_go_routes()):
            if _is_withheld(route):
                continue
            if not any(route.startswith(prefix.rstrip("*")) for prefix in self.first):
                unreachable.append(route)
        self.assertEqual(
            [], unreachable,
            "these routes are registered but the edge does not admit them, so they "
            "would be answered by the static asset layer",
        )

    def test_the_internal_routes_are_the_ones_being_withheld(self):
        # A guard on the guard: if the callbacks stop living under /internal/,
        # UNPUBLISHED_PREFIXES stops protecting anything and this file's premise
        # is gone. Better to fail here than to keep passing for no reason.
        internal = {r for r in _go_routes() if r.startswith("/internal/")}
        self.assertGreaterEqual(
            len(internal), 8,
            "the /internal/* callbacks moved; the edge's route list needs re-reading",
        )

    def test_the_go_origin_is_the_fly_hostname(self):
        # A Worker attached to the zone that fetched its own public hostname
        # would loop.
        go_origin = self.config["vars"]["GO_ORIGIN"]
        self.assertTrue(go_origin.startswith("https://"), go_origin)
        for route in self.config.get("routes", []):
            self.assertNotIn(
                route["pattern"], go_origin,
                "the Worker's origin is the hostname it serves; this loops",
            )

    def test_a_missing_python_origin_fails_loudly(self):
        # The two surfaces the cutover has not moved must not fall through to Go:
        # HIDEVIDEO_DESKTOP_PAIRING=0 means those routes are not registered, and
        # HIDEVIDEO_BILLING_SHADOW=1 means a real webhook would be recorded and
        # not applied.
        self.assertIn("PYTHON_ORIGIN", self.config["vars"])
        match = re.search(r"const\s+NO_ORIGIN_STATUS\s*=\s*(\d{3})\s*;", self.worker)
        self.assertIsNotNone(
            match, "worker.js no longer names the status an unconfigured origin answers with")
        self.assertTrue(
            500 <= int(match.group(1)) < 600,
            f"an unconfigured origin answers {match.group(1)}; it has to refuse, "
            f"because falling through to the other origin would hand a real "
            f"billing webhook to a handler running in shadow mode",
        )

    def test_the_export_directory_is_the_one_the_build_writes(self):
        directory = (WRANGLER.parent / self.config["assets"]["directory"]).resolve()
        self.assertEqual(REPO_ROOT / "webapp" / "out", directory)

    def test_the_static_export_is_not_served_as_a_single_page_app(self):
        # webapp is a multi-route static export. Rewriting every unknown path to
        # one HTML file would turn a wrong URL into a page that looks right.
        self.assertEqual("404-page", self.config["assets"]["not_found_handling"])



class EdgeHeaderTests(unittest.TestCase):
    """The header that makes the Fly hostname's public reachability cost a secret.

    Split from the class above because none of this needs `tomllib`: it compares
    `worker.js` against `edge_auth.go`, and both are read as text. On an
    interpreter without tomllib the configuration tests skip and these still run,
    which is the point — the failure they catch is a total outage of the API.
    """

    def setUp(self):
        self.worker = WORKER.read_text(encoding="utf-8")
        self.go_source = (HTTPAPI / "edge_auth.go").read_text(encoding="utf-8")

    def test_the_worker_injects_the_edge_header_the_go_side_reads(self):
        # The header name lives in two files that never import each other. If
        # they drift, the Fly app refuses every request the Worker forwards —
        # a total outage of the API behind a one-word typo.
        go_name = re.search(r'EdgeAuthHeader\s*=\s*"([^"]+)"', self.go_source)
        self.assertIsNotNone(go_name, "edge_auth.go no longer names the header")
        js_name = re.search(r'EDGE_AUTH_HEADER\s*=\s*"([^"]+)"', self.worker)
        self.assertIsNotNone(js_name, "worker.js no longer names the header")
        self.assertEqual(
            go_name.group(1), js_name.group(1),
            "the Worker and the Go middleware disagree about the edge header name",
        )
        self.assertIn(
            "outbound.headers.set(EDGE_AUTH_HEADER, env.EDGE_AUTH_TOKEN)", self.worker,
            "worker.js no longer sets the edge header on the request it forwards",
        )

    def test_the_worker_only_injects_the_edge_header_for_the_go_origin(self):
        # PYTHON_ORIGIN is intentionally empty for the first launch, but may be
        # set later for desktop pairing or billing. The Fly control-plane secret
        # must not then be forwarded to a host that neither checks nor needs it.
        guard = re.search(
            r'if\s*\(\s*origin\.name\s*===\s*["\']go["\']\s*&&\s*env\.EDGE_AUTH_TOKEN\s*\)\s*\{'
            r'\s*outbound\.headers\.set\(EDGE_AUTH_HEADER,\s*env\.EDGE_AUTH_TOKEN\)',
            self.worker,
        )
        self.assertIsNotNone(
            guard,
            "worker.js does not scope edge-header injection to the Go origin",
        )

    def test_the_worker_strips_a_client_supplied_edge_header(self):
        # A caller may send any header it likes. Forwarding their own
        # X-HideVideo-Edge-Auth would let a guess at the secret be tested through
        # the edge, and would let a client assert the one thing the header means
        # whenever this Worker has no token of its own configured. The delete has
        # to be unconditional and has to come before the set.
        deleted = self.worker.find("outbound.headers.delete(EDGE_AUTH_HEADER)")
        was_set = self.worker.find("outbound.headers.set(EDGE_AUTH_HEADER")
        self.assertNotEqual(-1, deleted, "worker.js does not delete an inbound edge header")
        self.assertNotEqual(-1, was_set, "worker.js does not set the edge header")
        self.assertLess(deleted, was_set, "worker.js deletes the edge header after setting it")
        # Unconditional: a delete nested under `if (env.EDGE_AUTH_TOKEN)` would
        # leave the client's header in place on an edge with no token.
        guard = self.worker.find('if (origin.name === "go" && env.EDGE_AUTH_TOKEN)')
        self.assertTrue(
            guard == -1 or deleted < guard,
            "the edge header is only deleted when a token is configured",
        )

    def test_the_edge_header_is_not_a_control_on_the_withheld_routes(self):
        # Requiring the header on /internal/* would break every Runpod callback,
        # since the workers reach the Fly hostname directly; requiring it on
        # /health/* would take the app out of Fly's load balancer the moment the
        # Worker was misconfigured. Note this is the exemption list, not the
        # withheld list: `/health/ready` is published through the edge and still
        # exempt here, because Fly's probes for the same prefix never traverse
        # Cloudflare and the Worker forwards the header regardless.
        match = re.search(
            r"edgeAuthExemptPrefixes\s*=\s*\[\]string\{(.*?)\}", self.go_source, re.DOTALL)
        self.assertIsNotNone(match, "edge_auth.go no longer lists its exempt prefixes")
        exempt = set(re.findall(r'"([^"]+)"', match.group(1)))
        self.assertEqual(
            set(EDGE_AUTH_EXEMPT_PREFIXES), exempt,
            "the edge check's exemptions and the prefixes this file expects it to "
            "exempt have drifted",
        )

if __name__ == "__main__":
    unittest.main()
