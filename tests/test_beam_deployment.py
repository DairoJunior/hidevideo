"""What has to be true of `engine/beam_app.py` for the worker fleet to start.

Every check here reads the source with `ast` instead of importing the module,
and that is the whole point of the file. `tests/test_beam_app.py` imports
`engine.beam_app`, which needs beam-client — a deploy-only dependency
(engine/requirements-beam.txt) that is deliberately absent from the runtime
image and from CI — so it skips in exactly the place these invariants most need
checking. Four showstoppers shipped behind that skip: an `on_start` closure that
no container could resolve by name, a required environment variable that was set
nowhere, three deployments with no name to tell them apart, and images missing
packages that the module reaches while it is being imported.

The decorators only run at import, so nothing that imports them can be the test
either. Reading the source is what is left, and it is enough: every one of those
four is a property of the text.
"""

import ast
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BEAM_APP = REPO_ROOT / "engine" / "beam_app.py"

# Beam's Developer plan allows 5 concurrent GPU containers; over it, tasks fail
# with `concurrency_limit_reached` and nothing in the payload says why. Raise
# this only together with the plan.
PLAN_GPU_CONCURRENCY = 5

# Import name per distribution name, for the ones where they differ. Only the
# packages these images actually declare need an entry.
IMPORT_NAMES = {
    "opencv-python-headless": "cv2",
    "pillow": "PIL",
    "imageio-ffmpeg": "imageio_ffmpeg",
    "openai-whisper": "whisper",
}

# `import beam` is satisfied by the Beam runtime itself, not by an image: the
# platform installs its own SDK into every container, which is why beam-client
# appears in no `python_packages` list and must not be required to.
PROVIDED_BY_RUNTIME = {"beam"}


def _parse(path):
    return ast.parse(path.read_text(encoding="utf-8"))


def _literal(node, constants):
    """Best-effort string value of an AST node: a literal, a module constant, or
    an f-string whose interpolations are module constants."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id, "")
    if isinstance(node, ast.JoinedStr):
        out = []
        for part in node.values:
            if isinstance(part, ast.Constant):
                out.append(str(part.value))
            elif isinstance(part, ast.FormattedValue):
                out.append(_literal(part.value, constants))
        return "".join(out)
    return ""


def _module_constants(tree):
    """Module-level `NAME = <string>` assignments, so a package list written as a
    shared constant resolves the same as one written inline. Built in source
    order and fed back into itself, because a constant here may be an f-string
    over an earlier one — a pinned version reused by two images, for instance."""
    constants = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Name):
                continue
            text = _literal(node.value, constants)
            if text:
                constants[target.id] = text
    return constants


class _BeamSource:
    """The parts of `engine/beam_app.py` these tests ask questions about."""

    def __init__(self):
        self.tree = _parse(BEAM_APP)
        self.constants = _module_constants(self.tree)
        self.module_functions = {
            node.name for node in self.tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.queues = self._queues()
        self.images = self._images()
        self.image_commands = self._image_commands()

    def _queues(self):
        """Every `@beam.task_queue(...)`-decorated function, as
        (function name, {keyword: node})."""
        found = []
        for node in self.tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call):
                    continue
                target = decorator.func
                is_task_queue = (
                    isinstance(target, ast.Attribute) and target.attr == "task_queue"
                ) or (isinstance(target, ast.Name) and target.id == "task_queue")
                if is_task_queue:
                    found.append((node.name, {kw.arg: kw.value for kw in decorator.keywords}))
        return found

    def _images(self):
        """Module-level `NAME = Image(...)` assignments, as
        {name: set of import names the image provides}."""
        images = {}
        for node in self.tree.body:
            if not isinstance(node, ast.Assign):
                continue
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            provided = self._provided(node.value)
            if names and provided is not None:
                for name in names:
                    images[name] = provided
        return images

    def _image_commands(self):
        """Module-level `NAME = Image(...)` assignments, as {name: [shell
        command]} — separately from `_images`, which reduces everything to the
        set of import names and so cannot tell two builds of one package apart."""
        commands = {}
        for node in self.tree.body:
            if not isinstance(node, ast.Assign):
                continue
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if not names or self._provided(node.value) is None:
                continue
            found = []
            expression = node.value
            while isinstance(expression, ast.Call):
                arguments = list(expression.args)
                arguments += [
                    kw.value for kw in expression.keywords if kw.arg == "commands"
                ]
                if isinstance(expression.func, ast.Attribute) and expression.func.attr != "add_commands":
                    arguments = []
                for argument in arguments:
                    if isinstance(argument, (ast.List, ast.Tuple)):
                        found += [_literal(e, self.constants) for e in argument.elts]
                expression = expression.func.value if isinstance(expression.func, ast.Attribute) else None
            for name in names:
                commands[name] = found
        return commands

    def _provided(self, node):
        """Import names an `Image(...)` expression installs, following any
        chained `.add_commands([...])`. None if this is not an Image at all."""
        if not isinstance(node, ast.Call):
            return None
        target = node.func
        if isinstance(target, ast.Attribute):
            # A chained call: .add_commands([...]) / .add_python_packages([...])
            inner = self._provided(target.value)
            if inner is None:
                return None
            for argument in node.args:
                if isinstance(argument, (ast.List, ast.Tuple)):
                    for element in argument.elts:
                        inner |= self._from_spec(_literal(element, self.constants))
            return inner
        if isinstance(target, ast.Name) and target.id == "Image":
            provided = set()
            for keyword in node.keywords:
                if keyword.arg in ("python_packages", "commands") and isinstance(
                    keyword.value, (ast.List, ast.Tuple)
                ):
                    for element in keyword.value.elts:
                        provided |= self._from_spec(_literal(element, self.constants))
            return provided
        return None

    @staticmethod
    def _from_spec(text):
        """Import names implied by one `python_packages` entry or one shell
        command. A command counts only what it pip-installs, so an `apt-get` or
        a `mkdir` contributes nothing and is not mistaken for a package."""
        if not text:
            return set()
        if " " in text.strip() and not re.fullmatch(r"[\w.\-\[\]]+(==[\w.]+)?", text.strip()):
            words = text.split()
            if "pip" not in words[0] and not (len(words) > 1 and words[1] == "pip"):
                return set()
            names = set()
            for word in words:
                if word.startswith("-") or word in ("pip", "install"):
                    continue
                if "/" in word or word in ("python", "python3", "-m"):
                    continue
                distribution = re.split(r"[=<>!\[]", word)[0].strip().lower()
                if distribution:
                    names.add(IMPORT_NAMES.get(distribution, distribution.replace("-", "_")))
            return names
        distribution = re.split(r"[=<>!\[]", text)[0].strip().lower()
        return {IMPORT_NAMES.get(distribution, distribution.replace("-", "_"))}

    def string_list(self, name):
        """A module-level list-of-strings constant, e.g. `_WORKER_SECRETS`."""
        for node in self.tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets
            ):
                if isinstance(node.value, (ast.List, ast.Tuple)):
                    return [
                        e.value for e in node.value.elts
                        if isinstance(e, ast.Constant) and isinstance(e.value, str)
                    ]
        raise AssertionError(f"{name} is no longer a list of strings in {BEAM_APP.name}")

    def string_dict(self, name):
        """A module-level dict-of-strings constant, e.g. `_MODEL_ENV`."""
        for node in self.tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets
            ):
                if isinstance(node.value, ast.Dict):
                    return {
                        _literal(k, self.constants): _literal(v, self.constants)
                        for k, v in zip(node.value.keys, node.value.values)
                    }
        raise AssertionError(f"{name} is no longer a dict of strings in {BEAM_APP.name}")


SOURCE = _BeamSource()


class OnStartResolutionTests(unittest.TestCase):
    """Beam serialises `on_start=` as `<module>:<function.__name__>` and the
    container resolves it by importing the module and looking that name up
    (`_map_callable_to_attr`, beta9/abstractions/base/runner.py). Anything that
    is not a module-level function is a name the container cannot find, and a
    gated pool that cannot run its gate never claims a task."""

    def test_every_on_start_names_a_module_level_function(self):
        hooks = [(queue, kwargs["on_start"]) for queue, kwargs in SOURCE.queues if "on_start" in kwargs]
        self.assertTrue(hooks, "no queue declares on_start — the readiness gate is gone")
        for queue, node in hooks:
            self.assertIsInstance(
                node, ast.Name,
                f"{queue}: on_start must be a bare function name, not "
                f"{type(node).__name__} — a call returns a closure whose "
                f"__name__ is not an attribute of this module",
            )
            self.assertIn(
                node.id, SOURCE.module_functions,
                f"{queue}: on_start={node.id} is not defined at module level",
            )

    def test_the_gated_pools_are_the_ones_that_mount_weights(self):
        # The gate's job is to prove a container's weights before it claims
        # work, so mounting a model volume without one, or gating a pool that
        # has nothing to verify, are both wrong.
        for queue, kwargs in SOURCE.queues:
            self.assertEqual(
                "volumes" in kwargs, "on_start" in kwargs,
                f"{queue}: a model volume and a readiness gate go together",
            )


class DeploymentNameTests(unittest.TestCase):
    """`app=` groups queues; `name=` is the deployment. The name comes from this
    argument or from `--name` and from nothing else (`deploy()` in
    beta9/abstractions/mixins.py), so queues sharing an app and no name collide
    onto one deployment or stop the deploy outright."""

    def test_every_queue_declares_a_name(self):
        for queue, kwargs in SOURCE.queues:
            self.assertIn("name", kwargs, f"{queue}: no name=, so it has no deployment of its own")

    def test_the_names_are_distinct(self):
        names = [_literal(kwargs["name"], SOURCE.constants) for _q, kwargs in SOURCE.queues if "name" in kwargs]
        duplicates = {n for n in names if names.count(n) > 1}
        self.assertEqual(set(), duplicates, f"queues sharing a deployment name: {sorted(duplicates)}")


class RetryPolicyTests(unittest.TestCase):
    """`retries=3` alone means "three attempts at a container that died", not
    "three attempts at anything that went wrong".

    Beam's runner asks for a retry only when the raised exception's type is in
    `retry_for`, matched with `type(error) is listed` rather than `isinstance`.
    Three docstrings in this repository once claimed a failed callback would be
    retried and none of it was true, which is the failure this class exists to
    stop coming back."""

    def test_every_queue_declares_what_it_retries_for(self):
        for queue, kwargs in SOURCE.queues:
            self.assertIn(
                "retry_for", kwargs,
                f"{queue}: retries= without retry_for retries only container death",
            )

    def test_the_list_is_exactly_the_undeliverable_callback(self):
        # One type, and a specific one. Widening this to a base class would be
        # worse than leaving it out: `Exception` here matches nothing at all,
        # because no exception's type *is* Exception, while reading like a
        # catch-all.
        names = []
        for node in ast.walk(SOURCE.tree):
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name) and target.id == "_RETRY_FOR":
                    self.assertIsInstance(
                        node.value, ast.List, "_RETRY_FOR is no longer a list literal"
                    )
                    names = [
                        element.id for element in node.value.elts if isinstance(element, ast.Name)
                    ]
        self.assertEqual(
            names, ["CallbackDeliveryError"],
            "the only failure worth re-running a whole task for is a verdict "
            "that could not be delivered",
        )

    def test_every_queue_uses_that_list(self):
        for queue, kwargs in SOURCE.queues:
            value = kwargs.get("retry_for")
            self.assertIsInstance(
                value, ast.Name,
                f"{queue}: retry_for should name _RETRY_FOR, not restate a list",
            )
            self.assertEqual(value.id, "_RETRY_FOR", f"{queue}: retry_for names {value.id}")


class WorkerEnvironmentTests(unittest.TestCase):
    """`secrets=` is the only thing that puts an environment variable in a Beam
    container. A variable the handlers read and no decorator declares is a
    handler that raises on its first line."""

    def test_every_queue_declares_the_worker_secrets(self):
        for queue, kwargs in SOURCE.queues:
            self.assertIn("secrets", kwargs, f"{queue}: no secrets=, so it gets no credentials at all")

    def test_every_indexed_environment_read_is_declared(self):
        # An indexed read is a deliberate "this must be set" — a KeyError at
        # start rather than a default that fails somewhere less legible. Every
        # one of them therefore has to be a secret the deploy actually creates.
        declared = set(SOURCE.string_list("_WORKER_SECRETS"))
        for node in ast.walk(SOURCE.tree):
            if not isinstance(node, ast.Subscript):
                continue
            value = node.value
            is_environ = (
                isinstance(value, ast.Attribute) and value.attr == "environ"
            ) or (isinstance(value, ast.Name) and value.id == "environ")
            if not is_environ:
                continue
            key = _literal(node.slice, SOURCE.constants)
            if key:
                self.assertIn(key, declared, f"os.environ[{key!r}] is read but not in _WORKER_SECRETS")

    def test_the_r2_credentials_the_object_store_requires_are_declared(self):
        # engine/config.py's get_r2_settings() is the one that raises, and it
        # names the four itself; read them from there rather than restating them.
        config = _parse(REPO_ROOT / "engine" / "config.py")
        required = set()
        for node in ast.walk(config):
            if isinstance(node, ast.FunctionDef) and node.name == "get_r2_settings":
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                        if inner.value.startswith("R2_"):
                            required.add(inner.value)
        self.assertTrue(required, "get_r2_settings no longer names its variables as literals")
        declared = set(SOURCE.string_list("_WORKER_SECRETS"))
        self.assertLessEqual(required - {"R2_REGION"}, declared)

    def test_every_worker_secret_is_documented(self):
        # A secret nobody knows to create is the same outage as one no decorator
        # declares, and arrives later.
        documented = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        for name in SOURCE.string_list("_WORKER_SECRETS"):
            self.assertIn(name, documented, f"{name} is required but absent from .env.example")

    def test_the_model_cache_points_at_the_mounted_volume(self):
        # The sync writes under ADVERSARIAL_VIDEO_MODEL_DIR and every loader in
        # engine/core/model_paths.py reads from it. Unset, they default to two
        # different container-local directories, neither of them the volume, so
        # the weights are downloaded on every cold start into a directory the
        # pipeline does not read.
        model_env = SOURCE.string_dict("_MODEL_ENV")
        mount_paths = set()
        for node in ast.walk(SOURCE.tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Volume":
                for keyword in node.keywords:
                    if keyword.arg == "mount_path":
                        mount_paths.add(_literal(keyword.value, SOURCE.constants))
        self.assertTrue(mount_paths, "no Volume declares a mount_path")
        self.assertEqual(
            mount_paths, {model_env.get("ADVERSARIAL_VIDEO_MODEL_DIR")},
            "the model cache variable and the volume mount path have drifted apart",
        )
        # Unset, assert_offline_artifact returns a missing path instead of
        # raising, and the loaders fetch weights from a public provider at run
        # time — what the manifest exists to prevent.
        self.assertEqual("1", model_env.get("MODEL_OFFLINE_REQUIRED"))

    def test_the_gated_queues_carry_the_model_environment(self):
        for queue, kwargs in SOURCE.queues:
            if "on_start" in kwargs:
                self.assertIn("env", kwargs, f"{queue}: gated but given no model environment")


class ImageContentTests(unittest.TestCase):
    """Every container imports `engine.beam_app` to find its handler, so every
    image has to satisfy that import — including the parts of it that are not
    obvious from this file, like the `torch` that arrives through the pipeline's
    classifier."""

    @staticmethod
    def _module_path(module):
        candidate = REPO_ROOT / (module.replace(".", "/") + ".py")
        if candidate.is_file():
            return candidate
        package = REPO_ROOT / module.replace(".", "/") / "__init__.py"
        return package if package.is_file() else None

    @classmethod
    def _import_time_imports(cls, tree):
        """Imports that run when a module is imported: module body, plus class
        bodies and module-level if/try/with. Function bodies are excluded — a
        deferred import cannot stop a container from starting."""
        found = []

        def visit(body):
            for node in body:
                if isinstance(node, ast.Import):
                    found.extend(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    if node.level == 0 and node.module:
                        found.append(node.module)
                elif isinstance(node, (ast.If, ast.Try, ast.ClassDef, ast.With)):
                    for attribute in ("body", "orelse", "finalbody"):
                        visit(getattr(node, attribute, []) or [])
                    for handler in getattr(node, "handlers", []) or []:
                        visit(handler.body)

        visit(tree.body)
        return found

    @classmethod
    def _third_party_closure(cls):
        """Third-party top-level packages reached at import time from
        `engine.beam_app`, following this repository's own modules."""
        stdlib = getattr(sys, "stdlib_module_names", None)
        if stdlib is None:  # pragma: no cover - Python < 3.10
            raise unittest.SkipTest("needs sys.stdlib_module_names (Python 3.10+)")
        local = ("engine", "backend", "desktop", "scripts")
        seen, third_party, pending = set(), {}, ["engine.beam_app"]
        while pending:
            module = pending.pop()
            if module in seen:
                continue
            seen.add(module)
            path = cls._module_path(module)
            if path is None:
                continue
            for name in cls._import_time_imports(_parse(path)):
                top = name.split(".")[0]
                if top in local:
                    pending.append(name)
                    parent = name.rsplit(".", 1)[0]
                    if cls._module_path(name) is None and parent != name:
                        pending.append(parent)
                elif top not in stdlib and top != "__future__":
                    third_party.setdefault(top, module)
        return third_party

    def test_every_image_satisfies_the_modules_import(self):
        needed = self._third_party_closure()
        self.assertIn("torch", needed, "the chain this test exists for is gone — re-read it before deleting")
        self.assertTrue(SOURCE.images, "no Image is defined at module level")
        for image, provided in SOURCE.images.items():
            for package, reached_from in sorted(needed.items()):
                if package in PROVIDED_BY_RUNTIME:
                    continue
                self.assertIn(
                    package, provided,
                    f"{image} does not install {package}, which importing "
                    f"engine.beam_app reaches through {reached_from} — every "
                    f"container of this image fails before it claims a task",
                )

    def test_no_gpu_pool_installs_a_cpu_only_torch(self):
        # The package lists cannot tell the two builds apart — both are "torch"
        # — so this reads the build commands instead. A cpu-only wheel on a pool
        # that asks for an RTX 4090 does not fail: it runs on the CPU of a
        # container being billed for a GPU, which is the kind of mistake that
        # shows up on an invoice rather than in a log.
        gpu_images = {
            kwargs["image"].id
            for _queue, kwargs in SOURCE.queues
            if "gpu" in kwargs and isinstance(kwargs.get("image"), ast.Name)
        }
        self.assertTrue(gpu_images, "no GPU queue names an image")
        for image in gpu_images:
            for command in SOURCE.image_commands.get(image, []):
                self.assertNotIn(
                    "download.pytorch.org/whl/cpu", command,
                    f"{image} is used by a GPU pool and installs a cpu-only torch",
                )

    def test_every_image_can_reach_r2_and_ffmpeg(self):
        # Both are imported inside a function, so their absence surfaces as
        # every task failing rather than as a container that will not start.
        # boto3 backs ObjectStore.from_environment(), which every handler calls;
        # imageio_ffmpeg is engine/core/ffmpeg_path.py's fallback when the image
        # has no system ffmpeg, and none of these do.
        for image, provided in SOURCE.images.items():
            self.assertIn("boto3", provided, f"{image}: no boto3, so no handler can reach R2")
            self.assertIn("imageio_ffmpeg", provided, f"{image}: no ffmpeg to re-encode with")


class GpuConcurrencyTests(unittest.TestCase):
    def test_the_gpu_queues_fit_the_plans_concurrency_cap(self):
        total = 0
        for queue, kwargs in SOURCE.queues:
            if "gpu" not in kwargs:
                continue
            autoscaler = kwargs.get("autoscaler")
            self.assertIsInstance(autoscaler, ast.Call, f"{queue}: no autoscaler to read a bound from")
            bound = None
            for keyword in autoscaler.keywords:
                if keyword.arg == "max_containers" and isinstance(keyword.value, ast.Constant):
                    bound = keyword.value.value
            self.assertIsNotNone(bound, f"{queue}: autoscaler declares no max_containers")
            total += bound
        self.assertGreater(total, 0, "no GPU queue found")
        self.assertLessEqual(
            total, PLAN_GPU_CONCURRENCY,
            f"the GPU queues can ask for {total} containers against a "
            f"{PLAN_GPU_CONCURRENCY}-container plan; the excess fails as "
            f"concurrency_limit_reached with nothing in the payload to say so",
        )


if __name__ == "__main__":
    unittest.main()
