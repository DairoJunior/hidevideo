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
# hostname instead. `/health/*` is not published because Fly's own checks reach
# the machine directly.
UNPUBLISHED_PREFIXES = ("/internal/", "/health/")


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
        for prefix in UNPUBLISHED_PREFIXES:
            for pattern in self.first:
                self.assertFalse(
                    pattern.startswith(prefix),
                    f"run_worker_first admits {pattern}; {prefix} is deliberately "
                    f"not reachable through the public hostname",
                )
            for path in self.forwarded:
                self.assertFalse(
                    path.startswith(prefix),
                    f"worker.js forwards {path}; {prefix} is deliberately not "
                    f"reachable through the public hostname",
                )

    def test_every_published_go_route_is_reachable(self):
        unreachable = []
        for route in sorted(_go_routes()):
            if route.startswith(UNPUBLISHED_PREFIXES):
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
        # A Worker attached to the zone as a Custom Domain that fetched its own
        # public hostname would loop.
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


if __name__ == "__main__":
    unittest.main()
