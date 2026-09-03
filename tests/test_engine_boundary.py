"""The line between the worker half and the web half, enforced rather than described.

`engine/` is what runs on a Runpod container: no database credential, no HTTP
server, no `backend`. That is not a style preference — it is the reason a
scale-to-zero pool cannot exhaust Supabase's connection budget and a
compromised worker cannot write job state. The plan calls it the engine
extraction; this file is what keeps it extracted.

Three things are checked, and the second is the interesting one. A module-level
`import backend` would break every worker container, so it fails loudly and
needs no test. A *lazy* one — inside a function, on a branch a worker does not
take — works everywhere and rots quietly: it is invisible in CI, invisible in
review, and it means the behaviour behind that branch was never ported to the
new stack. Both known ones are listed here by name, so the third arrives as a
failing test rather than as a job that fails in production for a reason nobody
can read.
"""

import ast
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ENGINE = REPO_ROOT / "engine"

# Packages a worker cannot have and must not want.
#
# The database drivers are the point of the whole separation. The web stack is
# here too because an engine module that imports FastAPI is an engine module
# that has grown a route, and the tier that serves routes is the one with the
# credentials.
FORBIDDEN = (
    "sqlalchemy",
    "psycopg",
    "psycopg2",
    "alembic",
    "fastapi",
    "starlette",
    "uvicorn",
)

# The two places that still reach into `backend`, each lazily and each with the
# reason written at the site. Listed by path so a third one fails this test.
#
#   face_reference.py — the desktop build has a local file store and no control
#     plane, so resolving a reference by id is the only thing that works there.
#     The web/worker path resolves object keys in the job config instead.
#   hv5_pipeline.py  — HV5 arrived on `main` calling the web half's job_manager
#     singleton to record a content-policy block. The worker never takes that
#     branch (the orchestrator passes `manages_job_lifecycle` off for a DB-less
#     sink), which is exactly why the blocked state is not reported at all on
#     the new stack. Tracked in the plan.
KNOWN_LAZY_BACKEND_IMPORTERS = {
    "engine/attacks/face_reference.py",
    "engine/pipeline/hv5_pipeline.py",
}


def _modules():
    for path in sorted(ENGINE.rglob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"))


def _imports(tree, *, top_level_only: bool):
    """Every imported module name, optionally only those that run on import.

    Import-time means the module body plus the constructs that execute with it:
    class bodies, and module-level if/try/with. A name imported inside a
    function body does not run until something calls it.
    """
    found = []

    def visit(body, depth):
        for node in body:
            if isinstance(node, ast.Import):
                found.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    found.append(node.module)
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.ClassDef)):
                for attribute in ("body", "orelse", "finalbody"):
                    visit(getattr(node, attribute, []) or [], depth)
                for handler in getattr(node, "handlers", []) or []:
                    visit(handler.body, depth)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not top_level_only:
                visit(node.body, depth + 1)
            elif isinstance(node, (ast.For, ast.While)) and not top_level_only:
                visit(node.body, depth)

    visit(tree.body, 0)
    return found


class EngineImportsNothingItCannotHaveTests(unittest.TestCase):
    def test_no_engine_module_imports_the_web_half_at_import_time(self):
        for path, tree in _modules():
            for name in _imports(tree, top_level_only=True):
                self.assertNotEqual(
                    name.split(".")[0], "backend",
                    f"{path.relative_to(REPO_ROOT)} imports {name} at import time; "
                    "no worker container has that package",
                )

    def test_the_lazy_reaches_into_the_web_half_are_the_two_that_are_tracked(self):
        found = set()
        for path, tree in _modules():
            if any(name.split(".")[0] == "backend" for name in _imports(tree, top_level_only=False)):
                found.add(str(path.relative_to(REPO_ROOT)))
        self.assertEqual(
            found, KNOWN_LAZY_BACKEND_IMPORTERS,
            "the set of engine modules reaching into backend/ changed. A new one "
            "is a behaviour that works on the old stack and silently does "
            "nothing on the new one; a removed one should be deleted from "
            "KNOWN_LAZY_BACKEND_IMPORTERS with the fix that closed it",
        )

    def test_no_engine_module_imports_a_database_driver_or_a_web_framework(self):
        for path, tree in _modules():
            for name in _imports(tree, top_level_only=False):
                top = name.split(".")[0]
                self.assertNotIn(
                    top, FORBIDDEN,
                    f"{path.relative_to(REPO_ROOT)} imports {name}. A worker holds "
                    "no database credential and serves no HTTP; whichever of "
                    "those this is, it belongs on the other side of the line",
                )


class EngineIsSelfContainedTests(unittest.TestCase):
    def test_the_beam_module_reaches_no_further_than_engine_and_the_standard_library(self):
        """What `runpod deploy` imports is what every container has to satisfy.

        `engine/runpod_handler.py` is the entry point Runpod loads, so its import-time
        closure is the real dependency list for all six images —
        tests/test_beam_deployment.py already checks the images install it. What
        this adds is the direction: that closure must not wander out of
        `engine/` into another tree in this repository.
        """
        seen, pending = set(), ["engine/runpod_handler.py"]
        while pending:
            relative = pending.pop()
            if relative in seen:
                continue
            seen.add(relative)
            path = REPO_ROOT / relative
            if not path.is_file():
                continue
            for name in _imports(ast.parse(path.read_text(encoding="utf-8")), top_level_only=True):
                top = name.split(".")[0]
                self.assertNotIn(
                    top, ("backend", "desktop", "scripts", "tests"),
                    f"{relative} reaches {name} at import time; a Runpod container "
                    "has engine/ and its wheels, and nothing else from this repository",
                )
                if top == "engine":
                    module = name.replace(".", "/")
                    for candidate in (f"{module}.py", f"{module}/__init__.py"):
                        if (REPO_ROOT / candidate).is_file():
                            pending.append(candidate)
                            break


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
