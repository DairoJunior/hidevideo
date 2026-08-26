"""Pins in `fly.toml` that cannot be allowed to drift away from the Go build.

Every assertion here exists because the corresponding mistake is silent. A port
that no longer matches means Fly's proxy connects to nothing and the app looks
down; a health-check path the router does not register means the check fails
forever and the machine never joins the rotation; a `min_machines_running` that
drifted to zero means the reconciler stops sweeping and jobs are lost with no
error anywhere. None of those produce a failing build on their own, so they
produce a failing test instead.

The values are read out of the Go source rather than restated, so this file
cannot agree with a stale copy of them.
"""

import ipaddress
import re
import unittest
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - 3.9/3.10 development machines
    import tomli as tomllib  # type: ignore[no-redef]

REPO = Path(__file__).resolve().parents[1]
FLY_TOML = REPO / "fly.toml"
GO_CONFIG = REPO / "go" / "internal" / "config" / "config.go"
GO_SERVER = REPO / "go" / "internal" / "httpapi" / "server.go"
GO_MAIN = REPO / "go" / "cmd" / "hidevideo-api" / "main.go"


def _read(path):
    return path.read_text(encoding="utf-8")


def _default_listen_port():
    """The port the control plane listens on when HIDEVIDEO_API_ADDR is unset.

    Parsed out of the `firstNonEmpty(get("HIDEVIDEO_API_ADDR"), ":8080")` line
    so that changing the Go default without changing `fly.toml` fails here
    rather than in production.
    """
    source = _read(GO_CONFIG)
    match = re.search(
        r'firstNonEmpty\(get\("HIDEVIDEO_API_ADDR"\),\s*"([^"]+)"\)', source
    )
    assert match, "could not find the HIDEVIDEO_API_ADDR default in config.go"
    addr = match.group(1)
    host, _, port = addr.rpartition(":")
    assert port.isdigit(), f"unexpected default listen address {addr!r}"
    # A default bound to a specific host would mean Fly's proxy, which reaches
    # the machine over its private address, could not connect at all.
    assert host in ("", "0.0.0.0", "[::]"), (
        f"default listen address {addr!r} is not bound on all interfaces; "
        "Fly's proxy connects over the machine's private address"
    )
    return int(port)


def _registered_health_paths():
    """The /health paths `httpapi.Server.Handler` actually registers."""
    source = _read(GO_SERVER)
    paths = set(re.findall(r'mux\.HandleFunc\("GET (/health/[a-z]+)"', source))
    assert paths, "found no /health routes registered in server.go"
    return paths


def _shutdown_grace_seconds():
    """The graceful-shutdown budget in main.go, in seconds."""
    source = _read(GO_MAIN)
    match = re.search(
        r"context\.WithTimeout\(context\.Background\(\),\s*(\d+)\*time\.Second\)",
        source,
    )
    assert match, "could not find the shutdown timeout in main.go"
    return int(match.group(1))


def _duration_seconds(value):
    """Parse the Go-style durations Fly accepts (`30s`, `2m`, `1m30s`)."""
    parts = re.findall(r"(\d+)(h|m|s|ms)", value)
    assert parts, f"could not parse duration {value!r}"
    scale = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    return sum(int(amount) * scale[unit] for amount, unit in parts)


class FlyConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with FLY_TOML.open("rb") as handle:
            cls.fly = tomllib.load(handle)
        cls.env = cls.fly.get("env", {})
        cls.service = cls.fly["http_service"]

    def test_internal_port_matches_the_go_default(self):
        self.assertEqual(self.service["internal_port"], _default_listen_port())

    def test_the_port_has_only_one_home(self):
        # The assertion above compares fly.toml against the *default* in
        # config.go. Setting HIDEVIDEO_API_ADDR here would override that
        # default and make the comparison meaningless while still passing.
        self.assertNotIn("HIDEVIDEO_API_ADDR", self.env)

    def test_every_configured_check_path_is_a_route_the_app_serves(self):
        registered = _registered_health_paths()

        service_checks = self.service.get("checks", [])
        self.assertTrue(service_checks, "the proxy has no routing check")
        for check in service_checks:
            self.assertIn(check["path"], registered)

        for name, check in self.fly.get("checks", {}).items():
            with self.subTest(check=name):
                self.assertEqual(check["type"], "http")
                self.assertIn(check["path"], registered)
                # A top-level check names its own port; the proxy's does not.
                self.assertEqual(check["port"], self.service["internal_port"])

    def test_the_proxy_routes_on_liveness_not_readiness(self):
        # /health/ready answers 503 on a schema mismatch or an unreachable
        # database. In that state the process is still the best thing to route
        # to: it serves its own maintenance 503 with Retry-After, and it keeps
        # /health/ready readable from outside. Routing on readiness would
        # replace both with Fly's edge error page.
        paths = [check["path"] for check in self.service["checks"]]
        self.assertIn("/health/live", paths)
        self.assertNotIn("/health/ready", paths)

    def test_readiness_gates_the_rollout_without_gating_traffic(self):
        # Top-level checks do not affect proxy routing, but flyctl waits on
        # them before calling a machine healthy — so this is what makes a
        # deploy onto the wrong schema revision fail instead of go green.
        ready = [
            check
            for check in self.fly.get("checks", {}).values()
            if check.get("path") == "/health/ready"
        ]
        self.assertEqual(len(ready), 1)

    def test_the_reconciler_keeps_an_always_on_machine(self):
        # internal/reconciler is a 60-second ticker and the only thing that
        # notices a lost worker callback. Fly's autostop judges idleness from
        # inbound traffic and cannot see it, so scale-to-zero would leave the
        # net in place only while a request happened to be open.
        self.assertEqual(self.service["auto_stop_machines"], "off")
        self.assertFalse(self.service["auto_start_machines"])
        self.assertNotEqual(self.service.get("min_machines_running"), 0)
        self.assertGreaterEqual(self.service["min_machines_running"], 1)

    def test_no_release_command(self):
        # The deployed image is distroless with a single static Go binary and
        # no shell, no Python and no Alembic. Fly runs a release command from
        # that image, so `alembic upgrade head` would become
        # `/hidevideo-api alembic upgrade head` — the server would start, the
        # release machine would never exit, and the deploy would die on a
        # timeout that says nothing about migrations. Migrations run in CI
        # before the rollout instead.
        self.assertNotIn("release_command", self.fly.get("deploy", {}))

    def test_shutdown_has_room_to_finish(self):
        # Fly's default kill_timeout is 5 seconds; main.go gives in-flight
        # requests 20. The default would SIGKILL the process mid-drain and
        # sever every open progress stream on every deploy.
        self.assertGreaterEqual(
            _duration_seconds(self.fly["kill_timeout"]),
            _shutdown_grace_seconds(),
        )

    def test_the_mounted_ca_is_the_one_the_app_is_told_to_read(self):
        # config.go refuses a remote DATABASE_URL unless sslmode is
        # verify-full and PGSSLROOTCERT is set, and pgx reads that same
        # variable as sslrootcert. A guest_path that drifted from the variable
        # would fail at the first connection, not at deploy time.
        self.assertEqual(self.env["PGSSLMODE"], "verify-full")
        guest_paths = {entry["guest_path"] for entry in self.fly.get("files", [])}
        self.assertIn(self.env["PGSSLROOTCERT"], guest_paths)

        for entry in self.fly.get("files", []):
            if "local_path" in entry:
                with self.subTest(path=entry["local_path"]):
                    # local_path is resolved from flyctl's working directory,
                    # which `fly deploy ./go` has set to go/ — hence the `../`.
                    self.assertTrue(
                        (REPO / "go" / entry["local_path"]).resolve().is_file(),
                        f"{entry['local_path']} does not resolve to a file "
                        "from the go/ build context",
                    )

    def test_the_trusted_proxies_are_parseable_and_include_a_peer(self):
        """The setting is inert unless it names the *direct peer*.

        `httpapi.clientIP` reads no forwarded header at all unless the address
        the connection came from is in this list, and behind Fly the connection
        comes from Fly's own private network — so a list of nothing but public
        edge ranges parses, loads, looks configured, and changes nothing. The
        two halves are checked separately for that reason.

        A malformed entry is fatal at startup in Go, which is the right
        behaviour and also a deploy that fails after the image is built; parsing
        it here is cheaper.
        """
        raw = self.env.get("HIDEVIDEO_TRUSTED_PROXIES")
        self.assertTrue(raw, "HIDEVIDEO_TRUSTED_PROXIES is not set, so clientIP keys on the proxy")

        entries = [item.strip() for item in raw.split(",") if item.strip()]
        networks = []
        for entry in entries:
            try:
                # strict=True matches Go's netip.ParsePrefix, which is the
                # parser that decides whether this deploy boots.
                networks.append(ipaddress.ip_network(entry, strict=True))
            except ValueError as error:
                self.fail(f"{entry!r} is not a CIDR or address Go will accept: {error}")

        self.assertTrue(
            any(network.is_private for network in networks),
            "no private range is trusted, so the peer never is either and the "
            "whole setting has no effect",
        )
        self.assertTrue(
            any(not network.is_private for network in networks),
            "no public range is trusted, so the X-Forwarded-For walk cannot "
            "step over the edge's own entry to reach the caller",
        )

    def test_the_concurrency_limit_clears_the_burst_target(self):
        # Fly's default soft_limit is 20, and every user in the 30-user burst
        # holds an SSE progress stream open for the life of their job.
        concurrency = self.service["concurrency"]
        self.assertEqual(concurrency["type"], "requests")
        self.assertGreaterEqual(concurrency["soft_limit"], 30)
        self.assertGreater(concurrency["hard_limit"], concurrency["soft_limit"])


if __name__ == "__main__":
    unittest.main()
