"""What `compose.dev.yml` must keep true for `make dev` to mean anything.

Two properties are worth a test rather than a comment, because both fail
silently and neither fails where it was caused.

The **published ports** are the stack's addresses. `deploy/local-edge/nginx.conf`
resolves `hv-go-api:8080` in an `upstream` block and exits if it cannot;
`scripts/dev.py` waits on five loopback URLs and prints them; the SPA's
Content-Security-Policy is generated at build time against the bucket's public
origin. A port changed in one of those places and not the others produces a
stack that starts and then does not work — an nginx that will not boot, a wait
that never ends, or previews blocked by the app's own policy with nothing but a
console message to say so.

The **migration ordering** is the difference between a broken stack and one that
has not started yet. Both tiers refuse to serve traffic on an Alembic revision
they disagree with and neither ever applies one, so a stack that starts them
before `alembic upgrade head` answers 503 to everything, which reads as the app
being broken rather than as a missing step.

The isolation assertions come free: the policy in `engine/environment_policy.py`
is importable, so instead of restating its rules this file runs the real one
over each service's interpolated environment. A local stack that would be
refused at boot then fails here, in a second, rather than after a five-minute
image build.
"""

import json
import re
import unittest
from pathlib import Path

import yaml

from engine.environment_policy import validate_environment

COMPOSE_PATH = Path("compose.dev.yml")

# Stand-ins for what `.env.local` supplies. Values only have to be non-empty and
# local-looking; the shape of the file is what is under test.
FAKE_ENVIRONMENT = {
    "POSTGRES_PASSWORD": "postgres-password",
    "AUTH_SECRET_KEY": "auth-secret",
    "ADMIN_USERNAME": "admin-local@hidevideo.pro",
    "ADMIN_PASSWORD": "admin-password",
    "LOCAL_S3_ACCESS_KEY": "access-key",
    "LOCAL_S3_SECRET_KEY": "secret-key",
    "HIDEVIDEO_INTERNAL_API_TOKEN": "internal-token",
    "TOTP_ENCRYPTION_KEY": "",
}

# `${NAME}`, `${NAME:-default}` and `${NAME:?message}` — the three forms this
# compose file uses. Reimplemented rather than shelled out to `docker compose
# config`, which needs Docker installed to answer a question about a text file.
_REFERENCE = re.compile(r"\$\{([A-Z0-9_]+)(?::([-?])([^}]*))?\}")


def interpolate(value: str) -> str:
    def replace(match: re.Match) -> str:
        name, operator, argument = match.group(1), match.group(2), match.group(3)
        supplied = FAKE_ENVIRONMENT.get(name)
        if supplied:
            return supplied
        if operator == "-":
            return argument
        if operator == "?" and supplied is None:
            raise AssertionError(
                f"compose.dev.yml requires {name}, which .env.local does not carry"
            )
        return supplied or ""

    return _REFERENCE.sub(replace, value)


def environment_of(service: dict) -> dict:
    return {name: interpolate(str(value)) for name, value in service["environment"].items()}


def published(service: dict) -> list:
    return list(service.get("ports", []))


class DevComposeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # `yaml.safe_load` and not `json.loads`, which the other compose files
        # are read with: this one is YAML so that its ordering can carry the
        # reasoning for it, and YAML is a superset of JSON, so the tests for the
        # others keep working unchanged.
        cls.compose = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
        cls.services = cls.compose["services"]

    # -- addresses ---------------------------------------------------------

    def test_every_published_port_is_on_loopback_and_where_the_tools_expect_it(self):
        expected = {
            # The edge, in the two shapes production is served in: the SPA at
            # the root of 8081, the legacy UI on 8080.
            "hv-edge": ["127.0.0.1:8080:8080", "127.0.0.1:8081:8081"],
            # The FastAPI monolith, so the two tiers can be compared request
            # for request.
            "local-web": ["127.0.0.1:8000:8000"],
            # The control plane's own port. /internal/* is deliberately not
            # routed through the edge, so posting a worker verdict by hand
            # needs an address that is not the SPA's.
            "hv-go-api": ["127.0.0.1:8090:8080"],
            # The bucket, for the browser: every download and preview ends at a
            # presigned URL the browser has to be able to resolve.
            "hv-bucket": ["127.0.0.1:9000:9000"],
        }
        for name, ports in expected.items():
            self.assertEqual(published(self.services[name]), ports, name)

        for name in ("local-db", "local-object-store", "local-object-init",
                     "hv-migrate", "local-worker"):
            # Nothing on the host talks to any of these. Postgres and MinIO in
            # particular are reached through a container or not at all.
            self.assertEqual(published(self.services[name]), [], name)

        for service in self.services.values():
            for port in published(service):
                self.assertTrue(str(port).startswith("127.0.0.1:"), port)

    def test_the_entry_point_waits_on_the_ports_the_stack_actually_publishes(self):
        from scripts import dev

        self.assertEqual(dev.SPA_URL, "http://127.0.0.1:8081")
        self.assertEqual(dev.LEGACY_URL, "http://127.0.0.1:8080")
        self.assertEqual(dev.PYTHON_URL, "http://127.0.0.1:8000")
        self.assertEqual(dev.GO_URL, "http://127.0.0.1:8090")
        self.assertEqual(dev.BUCKET_URL, "http://127.0.0.1:9000")

    def test_a_step_that_runs_somewhere_else_can_say_so(self):
        from unittest import mock

        from scripts import dev

        # `run` used to pass `cwd=PROJECT_ROOT` positionally in the keyword
        # list, so the two steps that legitimately run elsewhere — `npm ci` and
        # `npm run build`, both in `webapp/` — raised TypeError for a duplicate
        # keyword before npm was ever reached. Nothing static catches it: it is
        # a valid call to a function whose signature accepts **kwargs, and it
        # only fires on the first run of `make dev` on a machine, which is
        # exactly the run that must not fail.
        with mock.patch("subprocess.run") as child:
            dev.run(["npm", "ci"], cwd=dev.WEBAPP)
        self.assertEqual(child.call_args.kwargs["cwd"], dev.WEBAPP)

        with mock.patch("subprocess.run") as child:
            dev.run(["docker", "compose", "ps"])
        self.assertEqual(child.call_args.kwargs["cwd"], dev.PROJECT_ROOT)

    def test_the_spa_is_built_against_the_origin_the_control_plane_signs_for(self):
        from scripts import dev

        # The SPA's CSP is generated at build time from HIDEVIDEO_BUCKET_ORIGIN
        # and the control plane signs bucket URLs against
        # R2_PUBLIC_ENDPOINT_URL. Two different values means every preview is
        # blocked by the policy, in the browser, with the network request never
        # made — which looks like a broken result rather than a broken address.
        go_environment = environment_of(self.services["hv-go-api"])
        self.assertEqual(dev.BUCKET_ORIGIN, go_environment["R2_PUBLIC_ENDPOINT_URL"])

    def test_the_control_plane_is_named_what_the_edge_resolves(self):
        # An `upstream` name is resolved once, at nginx startup, and nginx exits
        # when it cannot be resolved — so renaming this service does not degrade
        # the edge, it stops it from booting.
        self.assertIn("hv-go-api", self.services)
        nginx = Path("deploy/local-edge/nginx.conf").read_text(encoding="utf-8")
        self.assertIn("server hv-go-api:8080;", nginx)

    def test_the_edge_mounts_the_webapp_directory_and_not_its_output(self):
        volumes = self.services["hv-edge"]["volumes"]
        # `next build` deletes and recreates `out`, and a bind mount of it keeps
        # pointing at the directory that was deleted — the SPA then 404s after
        # every rebuild, for no visible reason.
        self.assertIn("./webapp:/srv/webapp:ro", volumes)
        self.assertNotIn("./webapp/out:/srv/webapp/out:ro", volumes)

    # -- ordering ----------------------------------------------------------

    def test_alembic_runs_to_head_as_a_job_before_anything_serves(self):
        migrate = self.services["hv-migrate"]
        self.assertEqual(migrate["command"], ["alembic", "upgrade", "head"])
        # A job, not a service: `service_completed_successfully` is only
        # available to depend on because this exits.
        self.assertEqual(migrate["restart"], "no")
        self.assertEqual(migrate["depends_on"]["local-db"]["condition"], "service_healthy")

    def test_everything_that_gates_on_the_revision_waits_for_the_migration(self):
        for name in ("local-web", "hv-go-api", "local-worker"):
            dependency = self.services[name]["depends_on"]["hv-migrate"]
            self.assertEqual(dependency["condition"], "service_completed_successfully", name)

    def test_everything_that_stores_an_object_waits_for_the_bucket_to_exist(self):
        for name in ("local-web", "hv-go-api", "local-worker"):
            dependency = self.services[name]["depends_on"]["local-object-init"]
            self.assertEqual(dependency["condition"], "service_completed_successfully", name)

    def test_the_edge_starts_after_both_upstreams_it_names(self):
        dependencies = self.services["hv-edge"]["depends_on"]
        # Python has a healthcheck and is waited on for it; the Go image is
        # distroless and has nothing inside it that can run a probe, so
        # `service_started` is the strongest condition available. `scripts/dev.py`
        # is what actually waits for Go to answer.
        self.assertEqual(dependencies["local-web"]["condition"], "service_healthy")
        self.assertEqual(dependencies["hv-go-api"]["condition"], "service_started")

    # -- isolation ---------------------------------------------------------

    def test_every_python_service_satisfies_the_real_isolation_policy(self):
        for name in ("local-web", "hv-migrate", "local-worker"):
            with self.subTest(service=name):
                # Raises EnvironmentIsolationError on anything the local guard
                # would refuse at boot, which is the whole assertion.
                validate_environment(environment_of(self.services[name]))

    def test_the_control_plane_environment_satisfies_the_narrower_go_guard(self):
        environment = environment_of(self.services["hv-go-api"])
        # Python's guard accepts the proxy aliases `local-web` and
        # `hidevideo-hv5-local` as allowed hosts; Go's port of it does not, so
        # copying Python's list into this service is a refusal at boot rather
        # than a warning. Read from the Go source so the two cannot drift.
        source = Path("go/internal/config/config.go").read_text(encoding="utf-8")
        match = re.search(r"localHosts\s*=\s*set\(([^)]*)\)", source)
        self.assertIsNotNone(
            match, "go/internal/config/config.go no longer declares localHosts as set(...)"
        )
        accepted = set(re.findall(r'"([^"]+)"', match.group(1)))
        hosts = {item.strip() for item in environment["ADVERSARIAL_VIDEO_ALLOWED_HOSTS"].split(",")}
        self.assertTrue(hosts, "ADVERSARIAL_VIDEO_ALLOWED_HOSTS must not be empty")
        self.assertTrue(hosts <= accepted, f"{hosts - accepted} are rejected by the Go guard")
        # Python's guard covers the rest of the variables identically.
        validate_environment(environment)

    def test_both_tiers_sign_sessions_with_the_same_key(self):
        # Behind one edge a cookie minted by Go is presented to Python on the
        # next request. Two keys log the user out every other click.
        web = environment_of(self.services["local-web"])
        control_plane = environment_of(self.services["hv-go-api"])
        self.assertEqual(web["AUTH_SECRET_KEY"], control_plane["AUTH_SECRET_KEY"])

    def test_the_worker_and_the_control_plane_share_one_internal_token(self):
        worker = environment_of(self.services["local-worker"])
        control_plane = environment_of(self.services["hv-go-api"])
        self.assertEqual(
            worker["HIDEVIDEO_INTERNAL_API_TOKEN"],
            control_plane["HIDEVIDEO_INTERNAL_API_TOKEN"],
        )
        # And the worker must report to Go, not to Python: /internal/* exists
        # only on that tier, so :8000 would 404 every verdict and leave the work
        # silently unfinished.
        self.assertEqual(worker["HIDEVIDEO_API_BASE_URL"], "http://hv-go-api:8080")

    # -- teardown safety ---------------------------------------------------

    def test_the_volumes_cannot_be_confused_with_the_isolated_stack(self):
        volumes = set(self.compose["volumes"])
        self.assertTrue(volumes)
        self.assertTrue(all(name.startswith("hidevideo_dev_") for name in volumes))
        # `make reset` destroys these. Sharing a volume with `compose.local.yml`
        # would mean one stack's teardown silently deleted the other's database.
        isolated = json.loads(Path("compose.local.yml").read_text(encoding="utf-8"))
        self.assertFalse(volumes & set(isolated["volumes"]))
        self.assertNotEqual(self.compose["name"], isolated["name"])


if __name__ == "__main__":
    unittest.main()
