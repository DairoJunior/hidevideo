#!/usr/bin/env python3
"""One command for the whole local stack, because four commands was three too many.

Bringing this product up locally used to be a sequence: build the SPA with one
environment variable set, build the Go image, `docker run` it with fifteen `-e`
flags copied out of `.env.local`, bring up a second compose file for the nginx
edge, and export a token that lives in no file at all. Every step of it fails
*quietly* when it is got wrong, which is the real cost. A forgotten
`HIDEVIDEO_BUCKET_ORIGIN` produces a working SPA whose result previews are
blocked by its own Content-Security-Policy — a console error and nothing else. A
mistyped `HIDEVIDEO_INTERNAL_API_TOKEN` produces a control plane that boots
happily and 401s every worker callback, so jobs simply never finish. A stack
started before Alembic has run produces two tiers that 503 with a reason nobody
reads, which looks exactly like the app being broken. None of those look like
what they are.

So this file does the sequence, in the order that works, and then waits until
the stack is *genuinely* ready rather than merely started — because "compose
returned" and "you can sign in" are minutes apart on a first run, and the gap is
where people conclude it is broken and go and read the logs.

Everything it prints while working goes to stderr. Only the last block — the URLs
and the administrator credentials — goes to stdout, so `make dev | tail` or a
copy-paste of the output carries what a person needs and none of the narration.

WHAT IT DOES NOT DO

It does not generate secrets. `scripts/bootstrap_local.py` owns that, including
the file mode and the atomic replace, and a second generator would be a second
thing to get wrong. It calls it for a file that does not exist and refuses,
loudly, for one that exists and is incomplete — because that script deliberately
drops keys it does not own (`tests/test_local_bootstrap.py` pins that: a
production DSN pasted into `.env.local` must not survive a re-run), and running
it over a file someone had added `TOTP_ENCRYPTION_KEY` to would silently take
2FA away. That refusal is the one place this file asks for a second command.

It does not weaken the isolation policy. `HIDEVIDEO_DIRECT_R2_UPLOAD`,
`HIDEVIDEO_DESKTOP_PAIRING` and `HIDEVIDEO_DISTRIBUTED_WORKERS` are `0` in
`compose.dev.yml` because `engine/environment_policy.py` and its Go port refuse
to start otherwise, and the features they gate genuinely cannot work here.
`docs/local-development.md` says which those are and why, which is the honest
alternative to a stack that lies about what it can do.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.bootstrap_local import (  # noqa: E402
    build_local_environment,
    write_local_environment,
)

# Imported rather than copied. The underscore says it is internal to that
# module, and it is; but its message names the exact package to install on a
# host whose Docker has no Compose plugin, and a second copy of that message
# would drift from the first the day one of them is corrected.
from scripts.hidevideo_local import _require_docker, compose_base  # noqa: E402

ENV_FILE = PROJECT_ROOT / ".env.local"
COMPOSE_FILE = PROJECT_ROOT / "compose.dev.yml"
WEBAPP = PROJECT_ROOT / "webapp"
MODEL_DIRECTORY = PROJECT_ROOT / ".local-data" / "model_weights"

# The addresses the stack is served on. These are duplicated from
# `compose.dev.yml`'s published ports on purpose — a script cannot read a
# compose file's port map without reimplementing interpolation — and
# `tests/test_dev_compose_contract.py` asserts the two agree, so a port changed
# in one place fails a test rather than producing a wait that never ends.
SPA_URL = "http://127.0.0.1:8081"
LEGACY_URL = "http://127.0.0.1:8080"
PYTHON_URL = "http://127.0.0.1:8000"
GO_URL = "http://127.0.0.1:8090"
BUCKET_URL = "http://127.0.0.1:9000"

# The bucket origin the browser will use, which the SPA's Content-Security-Policy
# has to name. `webapp/scripts/emit-headers.mjs` bakes this into the policy at
# *build* time, so it is not something a running container can be told: a build
# without it is a build whose previews and direct-upload PUTs are blocked by the
# app's own policy, with nothing but a console message to say so. Must equal the
# control plane's `R2_PUBLIC_ENDPOINT_URL`, or Go signs URLs for an origin the
# policy forbids; the contract test pins that too.
BUCKET_ORIGIN = BUCKET_URL

# Keys `.env.local` must carry before compose can interpolate the file. All of
# them are `scripts/bootstrap_local.py`'s to generate.
REQUIRED_KEYS = (
    "POSTGRES_PASSWORD",
    "AUTH_SECRET_KEY",
    "ADMIN_USERNAME",
    "ADMIN_PASSWORD",
    "LOCAL_S3_ACCESS_KEY",
    "LOCAL_S3_SECRET_KEY",
)

# The variable the manual sequence told the reader to export by hand, which is
# why it was the easiest one to get wrong: the Go control plane and the worker
# must hold the same string or every verdict is a 401 and no job ever finishes.
# It is appended to `.env.local` rather than added to `bootstrap_local.py`
# because that script refuses to carry keys it does not own, deliberately — see
# this module's docstring — and appending is the same thing a person already did
# by hand for `TOTP_ENCRYPTION_KEY`. A `bootstrap_local.py` re-run strips it;
# the next `make dev` puts it back.
APPENDED_KEYS = ("HIDEVIDEO_INTERNAL_API_TOKEN",)


def log(message: str) -> None:
    """Narration, on stderr, so stdout carries only the final summary."""
    print(message, file=sys.stderr, flush=True)


def compose(*arguments: str) -> list[str]:
    return [
        *compose_base(),
        "--env-file",
        str(ENV_FILE),
        "-f",
        str(COMPOSE_FILE),
        *arguments,
    ]


def run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    # `setdefault` rather than a positional `cwd=PROJECT_ROOT`: the SPA steps
    # run in `webapp/` and pass their own, which a hard-coded keyword turns
    # into a TypeError before npm is ever reached.
    kwargs.setdefault("cwd", PROJECT_ROOT)
    return subprocess.run(command, check=True, **kwargs)


# ---------------------------------------------------------------------------
# The environment file
# ---------------------------------------------------------------------------


def read_env_file(path: Path) -> dict[str, str]:
    """Every assignment in the file, unfiltered.

    Not `bootstrap_local.read_local_environment`: that one keeps only the keys
    it serialises, which is right for deciding what to regenerate and wrong for
    deciding what is already there — it would report `TOTP_ENCRYPTION_KEY` and
    the internal token as absent every single time.
    """
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        values[name.strip()] = value.strip()
    return values


def ensure_environment_file() -> dict[str, str]:
    """Generate `.env.local` when it is missing; complete it when it is short."""
    if not ENV_FILE.is_file():
        log(f"generating {ENV_FILE.name} with fresh local secrets")
        write_local_environment(ENV_FILE, build_local_environment(None))

    values = read_env_file(ENV_FILE)
    missing = [name for name in REQUIRED_KEYS if not values.get(name)]
    if missing:
        # Refusing rather than repairing. `bootstrap_local.py` would fill these
        # in, and would also drop every key it does not own on the way past —
        # which is a security property of that script, not a bug. Doing it
        # silently here would take someone's 2FA key away to save them a
        # command.
        raise SystemExit(
            f"{ENV_FILE.name} is missing {', '.join(missing)}.\n"
            "Run `python3 scripts/bootstrap_local.py` to regenerate what is missing.\n"
            "It deliberately keeps only the keys it owns, so copy back anything else "
            "the file carried (TOTP_ENCRYPTION_KEY, for one) and run `make dev` again."
        )

    appended = [name for name in APPENDED_KEYS if not values.get(name)]
    if appended:
        with ENV_FILE.open("a", encoding="utf-8") as stream:
            stream.write(
                "\n# Appended by scripts/dev.py. The Go control plane and the local\n"
                "# worker authenticate every /internal/* callback with this shared\n"
                "# secret; they must hold the same string or the work is lost to 401s.\n"
                "# bootstrap_local.py does not carry it and will strip it — a later\n"
                "# `make dev` writes a new one, which is harmless: nothing outside this\n"
                "# stack has ever seen it.\n"
            )
            for name in appended:
                # Same strength as the secrets bootstrap_local.py generates.
                stream.write(f"{name}={secrets.token_urlsafe(48)}\n")
        # Appending preserves the mode, but a file assembled by hand may never
        # have had one. It holds the administrator password.
        os.chmod(ENV_FILE, 0o600)
        log(f"appended {', '.join(appended)} to {ENV_FILE.name}")

    if stat.S_IMODE(ENV_FILE.stat().st_mode) & 0o077:
        log(f"warning: {ENV_FILE.name} is readable by other users; run chmod 600 on it")

    return read_env_file(ENV_FILE)


# ---------------------------------------------------------------------------
# The SPA
# ---------------------------------------------------------------------------


def build_spa() -> None:
    """Export the SPA with the bucket origin the CSP has to name.

    Built here rather than in a compose service because the edge serves the
    export from a bind mount, and because the build's other output —
    `deploy/local-edge/spa-headers.inc`, the nginx half of the same policy — is
    read by nginx from the repository, not from an image.
    """
    if shutil.which("npm") is None:
        raise SystemExit(
            "npm is required to build the SPA, which is the product's own UI. "
            "Install Node 22 or newer, or run `python3 scripts/dev.py up --skip-spa` "
            "to bring the stack up against whatever webapp/out already holds."
        )
    if not (WEBAPP / "node_modules").is_dir():
        log("installing SPA dependencies (npm ci)")
        run(["npm", "ci"], cwd=WEBAPP)

    log(f"building the SPA with HIDEVIDEO_BUCKET_ORIGIN={BUCKET_ORIGIN}")
    environment = dict(os.environ, HIDEVIDEO_BUCKET_ORIGIN=BUCKET_ORIGIN)
    run(["npm", "run", "build"], cwd=WEBAPP, env=environment)


def reload_edge() -> None:
    """Make nginx re-read the policy the build just regenerated.

    `spa-headers.inc` is rewritten by every build and nginx reads it once, at
    startup. On a first run the container starts afterwards and reads the fresh
    file; on every later run it is already running and holding the previous
    build's script hashes, which blocks the new bundle. Best-effort on purpose:
    if the container is not running yet there is nothing stale to reload.
    """
    subprocess.run(
        compose("exec", "-T", "hv-edge", "nginx", "-s", "reload"),
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
    )


# ---------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------


def _http_ok(url: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status == 200, f"HTTP {response.status}"
    except urllib.error.HTTPError as error:
        return False, f"HTTP {error.code}"
    except OSError as error:
        return False, str(error)


def _ready_endpoint(url: str) -> tuple[bool, str]:
    """A `/health/ready` that says `ready: true`.

    Both tiers answer 503 here while the schema is on a revision they disagree
    with, so this one check covers "is the process up" and "did the migration
    actually run" together — which are the two failures that look identical
    from the outside.
    """
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        try:
            payload = json.load(error)
        except Exception:
            return False, f"HTTP {error.code}"
        return False, payload.get("reason") or f"HTTP {error.code}"
    except OSError as error:
        return False, str(error)
    if payload.get("ready") is True:
        return True, f"revision {payload.get('revision')}"
    return False, payload.get("reason") or "not ready"


def _worker_running() -> tuple[bool, str]:
    """The worker has no port to probe, so ask compose what state it is in.

    A crash-looping worker is the failure that matters here — a stack that looks
    complete and finishes nothing — and `restart: unless-stopped` hides it from
    anyone who only reads `docker ps` casually.
    """
    # `--all`, so a worker that exited reports "exited" rather than reading as
    # no container at all — which is the difference between a crash and a
    # container that has not been created yet.
    result = subprocess.run(
        compose("ps", "--all", "--format", "json", "local-worker"),
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return False, (result.stderr or "compose ps failed").strip().splitlines()[-1]
    # One JSON object per line, and older Compose builds emit a single array.
    states: list[str] = []
    for line in result.stdout.strip().splitlines():
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        for entry in parsed if isinstance(parsed, list) else [parsed]:
            states.append(str(entry.get("State", "")))
    if not states:
        return False, "no container"
    return all(state == "running" for state in states), ", ".join(states)


READINESS_CHECKS = (
    ("FastAPI monolith", lambda: _ready_endpoint(f"{PYTHON_URL}/health/ready")),
    ("Go control plane", lambda: _ready_endpoint(f"{GO_URL}/health/ready")),
    ("edge, SPA origin", lambda: _http_ok(f"{SPA_URL}/")),
    ("edge, legacy origin", lambda: _http_ok(f"{LEGACY_URL}/health/live")),
    ("object store", lambda: _http_ok(f"{BUCKET_URL}/minio/health/live")),
    ("local worker", _worker_running),
)


def wait_until_ready(timeout: float) -> None:
    """Block until every tier answers, or say which one did not.

    Waiting on the whole set rather than on compose's own `up` return: compose
    reports the containers it started, and a container that has started is not a
    stack that can sign a user in. The failure message names the check that
    never passed and its last reason, because "it did not come up" sends people
    to the logs of the wrong container.
    """
    deadline = time.monotonic() + timeout
    pending = {name: check for name, check in READINESS_CHECKS}
    reasons: dict[str, str] = {name: "not checked yet" for name in pending}

    while pending:
        for name in list(pending):
            ok, detail = pending[name]()
            reasons[name] = detail
            if ok:
                log(f"  ready: {name} ({detail})")
                del pending[name]
        if not pending:
            break
        if time.monotonic() >= deadline:
            unmet = "\n".join(f"  - {name}: {reasons[name]}" for name in pending)
            raise SystemExit(
                f"the stack did not become ready within {int(timeout)}s:\n{unmet}\n"
                "`make logs` follows every container; the first one listed above is "
                "the one to read."
            )
        time.sleep(2)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def summary(values: dict[str, str]) -> str:
    """The only thing that goes to stdout: where it is, and how to sign in."""
    return "\n".join(
        (
            "",
            f"  SPA, the product      {SPA_URL}",
            f"  legacy UI             {LEGACY_URL}",
            f"  FastAPI, direct       {PYTHON_URL}",
            f"  control plane, direct {GO_URL}",
            f"  object store          {BUCKET_URL}",
            "",
            f"  admin user            {values.get('ADMIN_USERNAME', 'admin-local@hidevideo.pro')}",
            f"  admin password        {values.get('ADMIN_PASSWORD', '(see .env.local)')}",
            "",
        )
    )


def command_up(arguments) -> int:
    _require_docker()
    values = ensure_environment_file()
    # The pipeline reads weights from here through a bind mount, and Docker
    # would otherwise create it root-owned.
    MODEL_DIRECTORY.mkdir(parents=True, exist_ok=True)

    if arguments.skip_spa:
        log("skipping the SPA build; the edge serves whatever webapp/out holds")
    else:
        build_spa()

    log("building images and starting the stack")
    run(compose("up", "-d", "--build", "--remove-orphans"))
    reload_edge()

    log("waiting for every tier to answer")
    wait_until_ready(arguments.timeout)
    print(summary(values))
    return 0


def command_down(_arguments) -> int:
    _require_docker()
    # Even `down` needs a complete `.env.local`: compose interpolates every
    # variable in the file before it decides what the subcommand means, so a
    # missing internal token makes stopping the stack fail as loudly as
    # starting it.
    ensure_environment_file()
    run(compose("down", "--remove-orphans"))
    return 0


def command_logs(arguments) -> int:
    _require_docker()
    ensure_environment_file()
    follow = ["logs", "--tail", "100"]
    if arguments.follow:
        follow.append("--follow")
    subprocess.run(compose(*follow, *arguments.services), cwd=PROJECT_ROOT, check=False)
    return 0


def command_status(_arguments) -> int:
    _require_docker()
    ensure_environment_file()
    run(compose("ps"))
    for name, check in READINESS_CHECKS:
        ok, detail = check()
        log(f"  {'ready ' if ok else 'not   '} {name} ({detail})")
    return 0


def command_reset(arguments) -> int:
    """Destroy the volumes. Asks first, because it deletes the database."""
    _require_docker()
    ensure_environment_file()
    if not arguments.yes:
        # A typed word rather than y/n: this removes the Postgres volume, the
        # object store and every uploaded video, and a reflexive Enter on a
        # yes/no prompt is how that happens to someone who meant `down`.
        log(
            "This deletes the dev stack's database, object store and uploaded media.\n"
            "The isolated stack (compose.local.yml) keeps its own volumes and is untouched."
        )
        try:
            answer = input("Type 'destroy' to continue: ").strip()
        except EOFError:
            answer = ""
        if answer != "destroy":
            log("nothing was deleted")
            return 1
    run(compose("down", "--remove-orphans", "--volumes"))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the whole HideVideo stack locally.")
    subparsers = parser.add_subparsers(dest="command")

    up = subparsers.add_parser("up", help="Generate secrets, build, start, wait, print URLs.")
    up.add_argument(
        "--skip-spa",
        action="store_true",
        help="Do not rebuild the SPA. Faster, and correct only when nothing in "
        "webapp/ changed since the last build.",
    )
    up.add_argument("--timeout", type=float, default=300.0)
    up.set_defaults(handler=command_up)

    subparsers.add_parser("down", help="Stop the stack, keep the data.").set_defaults(
        handler=command_down
    )

    logs = subparsers.add_parser("logs", help="Tail the logs of one service or of all of them.")
    logs.add_argument("services", nargs="*")
    logs.add_argument("--no-follow", dest="follow", action="store_false", default=True)
    logs.set_defaults(handler=command_logs)

    subparsers.add_parser("status", help="Compose state, plus what answers.").set_defaults(
        handler=command_status
    )

    reset = subparsers.add_parser("reset", help="Stop the stack and destroy its volumes.")
    reset.add_argument("--yes", action="store_true", help="Skip the confirmation prompt.")
    reset.set_defaults(handler=command_reset)

    supplied = sys.argv[1:] if argv is None else list(argv)
    arguments = parser.parse_args(supplied)
    if getattr(arguments, "handler", None) is None:
        # Bare `dev.py` is the command people mean, and refusing it with a usage
        # message would be pedantry dressed as safety.
        arguments = parser.parse_args(["up", *supplied])
    try:
        return arguments.handler(arguments)
    except subprocess.CalledProcessError as error:
        # The child already printed why. A traceback here would bury it.
        log(f"command failed ({error.returncode}): {' '.join(error.cmd)}")
        return error.returncode or 1
    except RuntimeError as error:
        # `_require_docker` raises this: a missing Docker or an unusable Compose
        # plugin, with the message that says which package to install.
        log(str(error))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
