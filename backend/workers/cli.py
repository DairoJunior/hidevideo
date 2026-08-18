"""Command-line entry point for a private GPU worker service."""

import argparse
import signal
import threading

from backend.environment_policy import validate_environment
from backend.workers.runner import run_worker


def main():
    validate_environment()
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker-id", required=True)
    parser.add_argument("--device-index", type=int, default=0)
    args = parser.parse_args()
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    run_worker(args.worker_id, args.device_index, stopped)


if __name__ == "__main__":
    main()
