#!/usr/bin/env python3
"""Safe lifecycle commands for the isolated HideVideo local stack."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.bootstrap_local import (
    build_local_environment,
    read_local_environment,
    write_local_environment,
)


DEFAULT_ENV_FILE = Path(".env.local")
DEFAULT_COMPOSE_FILE = Path("compose.local.yml")
DEFAULT_HEALTH_URL = "http://127.0.0.1:8000/health/ready"


def compose_base() -> list[str]:
    """Return the Docker Compose invocation available on this machine.

    Modern Docker ships Compose as a `docker compose` subcommand and has no
    standalone `docker-compose` binary at all; Compose v1 (that binary) is
    end-of-life. Prefer the plugin, and only fall back to the legacy binary on
    a host that has it without `docker` itself.
    """
    if shutil.which("docker"):
        return ["docker", "compose"]
    if shutil.which("docker-compose"):
        return ["docker-compose"]
    return ["docker", "compose"]


def compose_command(
    *arguments: str,
    env_file: Path = DEFAULT_ENV_FILE,
    compose_file: Path = DEFAULT_COMPOSE_FILE,
) -> list[str]:
    return [
        *compose_base(),
        "--env-file",
        str(env_file),
        "-f",
        str(compose_file),
        *arguments,
    ]


def init_local(env_file: Path = DEFAULT_ENV_FILE) -> None:
    current = read_local_environment(env_file)
    write_local_environment(env_file, build_local_environment(current))
    Path(".local-data/model_weights").mkdir(parents=True, exist_ok=True)
    print(f"Configuração local protegida em {env_file}")


def _require_local_files(env_file: Path, compose_file: Path) -> None:
    if not env_file.is_file():
        raise FileNotFoundError(f"Missing local environment file: {env_file}")
    if not compose_file.is_file():
        raise FileNotFoundError(f"Missing local compose file: {compose_file}")


def start_local(
    *,
    runner=subprocess.run,
    env_file: Path = DEFAULT_ENV_FILE,
    compose_file: Path = DEFAULT_COMPOSE_FILE,
) -> None:
    _require_local_files(env_file, compose_file)
    common = {"env_file": env_file, "compose_file": compose_file}
    runner(compose_command("up", "-d", "local-db", "local-object-store", **common), check=True)
    runner(compose_command("run", "--rm", "local-object-init", **common), check=True)
    runner(compose_command("build", "local-web", **common), check=True)
    runner(
        compose_command(
            "run", "--rm", "--no-deps", "local-web", "alembic", "upgrade", "head", **common
        ),
        check=True,
    )
    runner(compose_command("up", "-d", "local-web", **common), check=True)


def stop_local(
    *,
    runner=subprocess.run,
    env_file: Path = DEFAULT_ENV_FILE,
    compose_file: Path = DEFAULT_COMPOSE_FILE,
) -> None:
    runner(
        compose_command(
            "down", "--remove-orphans", env_file=env_file, compose_file=compose_file
        ),
        check=True,
    )


def status_local(
    *,
    runner=subprocess.run,
    env_file: Path = DEFAULT_ENV_FILE,
    compose_file: Path = DEFAULT_COMPOSE_FILE,
) -> None:
    _require_local_files(env_file, compose_file)
    runner(compose_command("ps", env_file=env_file, compose_file=compose_file), check=True)


def validate_local_health_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Local health URL must use HTTP loopback")
    if parsed.port != 8000 or parsed.path != "/health/ready":
        raise ValueError("Local health URL must target port 8000 and /health/ready")
    return url


def verify_local(url: str = DEFAULT_HEALTH_URL) -> dict:
    safe_url = validate_local_health_url(url)
    with urllib.request.urlopen(safe_url, timeout=10) as response:
        payload = json.load(response)
    if payload.get("ready") is not True:
        raise RuntimeError("Local HideVideo is not ready")
    return payload


def _require_docker(runner=subprocess.run) -> None:
    if shutil.which("docker") is None and shutil.which("docker-compose") is None:
        raise RuntimeError("Docker and Docker Compose are required for the isolated local stack")
    # Confirm the resolved Compose front-end actually works, so an old Docker
    # Engine without the compose plugin fails here with a clear message rather
    # than deep inside a `docker compose up`.
    probe = runner([*compose_base(), "version"], capture_output=True, check=False)
    if probe.returncode != 0:
        raise RuntimeError(
            "Docker Compose is not usable: "
            f"`{' '.join([*compose_base(), 'version'])}` exited {probe.returncode}. "
            "Install the Compose plugin (docker-compose-plugin) or Docker Desktop."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("init", "start", "stop", "status", "verify"))
    args = parser.parse_args()
    if args.command == "init":
        init_local()
        return 0
    _require_docker()
    if args.command == "start":
        start_local()
    elif args.command == "stop":
        stop_local()
    elif args.command == "status":
        status_local()
    else:
        verify_local()
        print("Ambiente local pronto e isolado")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
