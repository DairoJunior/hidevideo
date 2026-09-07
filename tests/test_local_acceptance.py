"""What `scripts/local_acceptance.py` must keep true to be worth running.

An acceptance script has one failure mode that matters and it is not a bug in
the code: it goes stale. A module gets added and nothing runs it; a bound moves
and the parameters it sends stop being accepted; the pool map it claims to
verify drifts from the one the route uses. All three produce a run that looks
like an answer and is not one — the first as a green result covering six of
seven modules, the second as a 422 twenty minutes in, the third as a "routing
verified" line that verified a copy of itself.

So the script's tables are held here against the sources they stand in for,
which are Go and Python files this test reads as text. That is the same
technique `tests/test_deployment_docs.py` and `tests/test_cloudflare_edge.py`
use, and for the same reason: the alternative is running the thing to find out.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

from scripts.local_acceptance import DEFAULT_ORDER, EXPECTED_POOL, MODULE_CONFIGS

PROCESS_GO = Path("go/internal/httpapi/process.go")
JOBCONFIG_GO = Path("go/internal/jobconfig/table.go")
WORKER_TASKS = Path("engine/worker_tasks.py")


def go_pool_map() -> dict:
    """`poolByModule` out of process.go, which is what actually routes a job."""
    source = PROCESS_GO.read_text(encoding="utf-8")
    body = source[source.index("var poolByModule = map[string]string{"):]
    body = body[: body.index("}")]
    return dict(re.findall(r'"(\w+)":\s*"(\w+)"', body))


def worker_pool_map() -> dict:
    """`POOL_MODULES` out of engine/worker_tasks.py, inverted to module -> pool.

    Read with `ast` rather than imported: importing that module needs the runpod
    SDK, which is installed on no machine this test runs on — the same reason
    `tests/test_beam_deployment.py` reads it this way.
    """
    tree = ast.parse(WORKER_TASKS.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "POOL_MODULES":
            mapping = ast.literal_eval(node.value)
            return {
                module: pool
                for pool, modules in mapping.items()
                for module in modules
                # `compress` is a media task, not a module a job can name.
                if module.startswith("hide_")
            }
    raise AssertionError("POOL_MODULES is no longer a literal in engine/worker_tasks.py")


def jobconfig_fields() -> dict:
    """Every parameter `POST /api/process` accepts, with its bounds.

    `go/internal/jobconfig/table.go` is the validator, so a value this test
    approves is a value the route will admit. One entry per line, which is what
    makes reading it as text honest rather than clever.
    """
    fields = {}
    for line in JOBCONFIG_GO.read_text(encoding="utf-8").splitlines():
        match = re.search(r'\{name:\s*"(\w+)",\s*kind:\s*(\w+)', line)
        if not match:
            continue
        name, kind = match.groups()
        entry = {"kind": kind}
        for bound in ("min", "max"):
            found = re.search(rf"\b{bound}:\s*ptr\(([-\d.]+)\)", line)
            if found:
                entry[bound] = float(found.group(1))
        pattern = re.search(r'pattern:\s*"([^"]+)"', line)
        if pattern:
            entry["pattern"] = pattern.group(1)
        fields[name] = entry
    return fields


class AcceptanceTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pools = go_pool_map()
        cls.fields = jobconfig_fields()

    def test_every_module_the_route_can_dispatch_is_in_the_run(self):
        # A module missing here is a module nothing exercises, and the run still
        # prints a table of passes — which is the most expensive kind of green.
        self.assertEqual(set(self.pools), set(MODULE_CONFIGS))
        self.assertEqual(set(self.pools), set(EXPECTED_POOL))
        self.assertEqual(set(self.pools), set(DEFAULT_ORDER))

    def test_the_pools_it_claims_to_verify_are_the_ones_that_route(self):
        # Written out in the script rather than read from here at runtime, so
        # this is the check that the copy is still a copy.
        self.assertEqual(EXPECTED_POOL, self.pools)

    def test_the_two_pool_maps_still_agree_with_each_other(self):
        # go/internal/httpapi/process.go records the pool on the job; the Runpod
        # queues in engine/runpod_handler.py are what a pool name resolves to. A
        # disagreement sends a job to a queue no container serves, and the only
        # symptom is a job that stays pending.
        self.assertEqual(self.pools, worker_pool_map())

    def test_every_parameter_it_sends_is_one_the_route_accepts(self):
        for module, entry in MODULE_CONFIGS.items():
            for name in entry["config"]:
                with self.subTest(module=module, field=name):
                    # An unknown key is not ignored: jobconfig rejects the
                    # request, so the run would 422 before doing any work.
                    self.assertIn(name, self.fields)

    def test_every_value_it_sends_is_inside_the_bound_that_admits_it(self):
        # This is the check that exists because of a real one: `hv4_steps: 10`
        # against a floor of 20 answered 422 after six modules had already run.
        for module, entry in MODULE_CONFIGS.items():
            for name, value in entry["config"].items():
                field = self.fields.get(name, {})
                with self.subTest(module=module, field=name):
                    if isinstance(value, bool):
                        continue
                    if isinstance(value, (int, float)):
                        if "min" in field:
                            self.assertGreaterEqual(value, field["min"])
                        if "max" in field:
                            self.assertLessEqual(value, field["max"])
                    elif isinstance(value, str) and "pattern" in field:
                        self.assertRegex(value, field["pattern"])

    def test_the_media_kind_matches_what_the_module_is_for(self):
        # An image module handed a video is a job that fails on its first read,
        # which reads as the module being broken.
        for module, entry in MODULE_CONFIGS.items():
            with self.subTest(module=module):
                wanted = "image" if module.startswith("hide_image") else "video"
                self.assertEqual(entry["kind"], wanted)

    def test_the_cheap_modules_are_attempted_first(self):
        # The order is not cosmetic: on a CPU-only machine the cuda and whisper
        # modules are minutes each, and a stack that is broken should say so in
        # seconds rather than after the first slow one.
        order = list(DEFAULT_ORDER)
        cpu = [name for name in order if EXPECTED_POOL[name] == "cpu"]
        self.assertEqual(order[: len(cpu)], cpu)


if __name__ == "__main__":
    unittest.main()
