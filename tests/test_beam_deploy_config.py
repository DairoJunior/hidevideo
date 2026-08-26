"""What has to be true of `deploy/beam/` for a deploy to reach the control plane.

`tests/test_beam_deployment.py` checks that the six queues in
`engine/beam_app.py` can start. This file checks the step after that: that what
is deployed can be *found*. The join between a deployment's name and the
environment variable the Go dispatcher reads its URL from lives in
`deploy/beam/deployments.py` and nowhere else, and a mistake in it does not fail
loudly — the dispatcher simply has no URL for that target, jobs of one module
stay `pending`, and every other module works.

So: every queue in the worker has exactly one entry here, every
`HIDEVIDEO_BEAM_URL_*` the Go config reads has exactly one entry here, and the
secrets and volumes the manifest tells an operator to create are the ones the
worker actually declares. Read out of the three sources rather than restated,
because a restatement is the thing that drifts.
"""

import ast
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BEAM_DIR = REPO_ROOT / "deploy" / "beam"
MANIFEST = BEAM_DIR / "deployments.py"
DEPLOY_SH = BEAM_DIR / "deploy.sh"
README = BEAM_DIR / "README.md"
DEPLOY_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "deploy.yml"
WORKER = REPO_ROOT / "engine" / "beam_app.py"
GO_CONFIG = REPO_ROOT / "go" / "internal" / "config" / "config.go"


def _manifest() -> dict:
    """The manifest's module-level values, without importing it.

    `ast.literal_eval` rather than `import`, for the same reason
    test_beam_deployment.py reads the worker with `ast`: a test that imports
    its subject can only run where its subject's dependencies are installed.
    This one has none, but the manifest is read by `deploy.sh` through a plain
    `import` and by this file through a parse, and the parse is what proves the
    file stays a set of literals rather than growing logic.
    """
    tree = ast.parse(MANIFEST.read_text(encoding="utf-8"))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                values[target.id] = ast.literal_eval(node.value)
    return values


def _queues() -> dict:
    """Every `@beam.task_queue`-decorated function in the worker: name and app."""
    tree = ast.parse(WORKER.read_text(encoding="utf-8"))
    queues = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue
            attribute = decorator.func
            if not (isinstance(attribute, ast.Attribute) and attribute.attr == "task_queue"):
                continue
            keywords = {
                keyword.arg: keyword.value.value
                for keyword in decorator.keywords
                if isinstance(keyword.value, ast.Constant)
            }
            queues[node.name] = keywords
    return queues


def _worker_assignment(name: str) -> list:
    """A module-level list literal in the worker, by name."""
    tree = ast.parse(WORKER.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id == name:
                return ast.literal_eval(node.value)
    raise AssertionError(f"engine/beam_app.py no longer defines {name}")


def _volume_names() -> set:
    """Every `Volume(name=...)` the worker declares."""
    tree = ast.parse(WORKER.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Volume":
            for keyword in node.keywords:
                if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
                    names.add(keyword.value.value)
    return names


def _go_url_variables() -> dict:
    """The Go dispatcher's target -> environment variable map, read from source.

    A regex over the map literal rather than a Go parser: the entries are
    `"target": "HIDEVIDEO_BEAM_URL_X",` string pairs, and the alternative is a
    second toolchain in this suite to read six lines.
    """
    source = GO_CONFIG.read_text(encoding="utf-8")
    pairs = dict(re.findall(r'"([a-z-]+)":\s*"(HIDEVIDEO_BEAM_URL_[A-Z_]+)"', source))
    if not pairs:
        raise AssertionError("go/internal/config/config.go no longer maps targets to URL variables")
    return pairs


MANIFEST_VALUES = _manifest()
DEPLOYMENTS = MANIFEST_VALUES.get("DEPLOYMENTS", [])


class ManifestShapeTests(unittest.TestCase):
    def test_every_entry_carries_every_field(self):
        required = {"handler", "name", "app", "target", "url_env", "does"}
        for entry in DEPLOYMENTS:
            self.assertEqual(
                required, set(entry),
                f"{entry.get('name', entry)}: a field is missing or unexpected; deploy.sh reads all six",
            )

    def test_names_and_targets_are_distinct(self):
        for field in ("name", "target", "handler", "url_env"):
            values = [entry[field] for entry in DEPLOYMENTS]
            self.assertEqual(
                len(values), len(set(values)),
                f"two deployments share a {field}; the second would overwrite the first",
            )

    def test_the_module_is_the_one_the_queues_live_in(self):
        module = MANIFEST_VALUES["MODULE"]
        self.assertEqual(module, str(WORKER.relative_to(REPO_ROOT)))
        self.assertTrue((REPO_ROOT / module).is_file())


class WorkerAgreementTests(unittest.TestCase):
    """The manifest against `engine/beam_app.py`."""

    def test_every_queue_has_exactly_one_entry(self):
        queues = _queues()
        self.assertEqual(
            sorted(queues), sorted(entry["handler"] for entry in DEPLOYMENTS),
            "a queue exists that deploy.sh would never deploy, or the manifest "
            "names a handler that is not a queue",
        )

    def test_the_names_and_apps_match_the_decorators(self):
        queues = _queues()
        for entry in DEPLOYMENTS:
            declared = queues[entry["handler"]]
            # The name is baked into the invoke URL, so a manifest that
            # disagreed with the decorator would deploy under one name and tell
            # the operator to wire another.
            self.assertEqual(declared.get("name"), entry["name"], f"{entry['handler']}: name")
            self.assertEqual(declared.get("app"), entry["app"], f"{entry['handler']}: app")

    def test_the_secrets_are_the_ones_the_worker_declares(self):
        self.assertEqual(
            sorted(_worker_assignment("_WORKER_SECRETS")),
            sorted(MANIFEST_VALUES["WORKSPACE_SECRETS"]),
            "deploy.sh checks a different set of secrets than the queues declare, "
            "so it would either block a good deploy or wave through a broken one",
        )

    def test_the_volumes_are_the_ones_the_worker_mounts(self):
        self.assertEqual(
            _volume_names(), set(MANIFEST_VALUES["VOLUMES"]),
            "the manifest lists a volume the worker does not mount, or misses one it does",
        )


class ControlPlaneAgreementTests(unittest.TestCase):
    """The manifest against the Go dispatcher."""

    def test_every_url_variable_has_exactly_one_deployment(self):
        self.assertEqual(
            sorted(_go_url_variables().values()),
            sorted(entry["url_env"] for entry in DEPLOYMENTS),
            "the control plane reads a URL nothing deploys, or a deployment's "
            "URL has nowhere to go",
        )

    def test_each_target_is_read_from_the_variable_the_manifest_names(self):
        go = _go_url_variables()
        for entry in DEPLOYMENTS:
            self.assertIn(
                entry["target"], go,
                f"{entry['name']}: the Go dispatcher has no target {entry['target']!r}",
            )
            self.assertEqual(
                go[entry["target"]], entry["url_env"],
                f"{entry['name']}: target {entry['target']!r} is read from "
                f"{go[entry['target']]}, not {entry['url_env']}",
            )


class DeployScriptTests(unittest.TestCase):
    def test_the_script_reads_the_manifest_rather_than_repeating_it(self):
        script = DEPLOY_SH.read_text(encoding="utf-8")
        for entry in DEPLOYMENTS:
            self.assertNotIn(
                entry["name"], script,
                f"deploy.sh names {entry['name']} itself; it should come from the "
                "manifest, or the two lists become two lists",
            )
            self.assertNotIn(entry["url_env"], script, f"deploy.sh names {entry['url_env']} itself")

    def test_the_script_deploys_from_the_repository_root(self):
        script = DEPLOY_SH.read_text(encoding="utf-8")
        # The one thing in this file that is a correctness check rather than a
        # consistency check. Beam serialises an on_start hook as a module path
        # relative to the deploy-time working directory, so a deploy from
        # anywhere else produces containers that cannot resolve their own
        # readiness gate — and it fails at the first cold start, not here.
        self.assertIn('cd "$ROOT"', script, "deploy.sh no longer pins the working directory")

    def test_the_script_is_executable(self):
        self.assertTrue(DEPLOY_SH.stat().st_mode & 0o111, "deploy/beam/deploy.sh is not executable")

    def test_the_deploy_workflow_calls_it(self):
        # A renamed or moved script would otherwise take the CI job with it and
        # say nothing until someone dispatched a worker rollout.
        workflow = DEPLOY_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn(
            str(DEPLOY_SH.relative_to(REPO_ROOT)), workflow,
            "the deploy workflow no longer runs deploy/beam/deploy.sh",
        )


class DocumentationTests(unittest.TestCase):
    def test_every_secret_is_documented(self):
        text = README.read_text(encoding="utf-8")
        for secret in MANIFEST_VALUES["WORKSPACE_SECRETS"]:
            self.assertIn(
                secret, text,
                f"{secret} has to be created by hand and the runbook does not say what it is",
            )

    def test_every_deployment_is_documented(self):
        text = README.read_text(encoding="utf-8")
        for entry in DEPLOYMENTS:
            self.assertIn(entry["name"], text, f"{entry['name']} is not mentioned in the runbook")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
