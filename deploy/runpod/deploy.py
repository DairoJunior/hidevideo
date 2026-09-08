#!/usr/bin/env python3
"""Validate or roll six existing Runpod endpoints to immutable GHCR images.

First-time volumes, registry credentials, templates, endpoint IDs, and runtime
environment values are created in the Runpod console. This script deliberately
updates only image references and endpoint settings, so secrets never enter CI
logs or repository files.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

from deployments import DEPLOYMENTS, GPU_TYPES, REGISTRY


def _ids() -> dict:
    raw = os.environ.get("RUNPOD_DEPLOYMENT_IDS", "")
    if not raw:
        raise SystemExit("RUNPOD_DEPLOYMENT_IDS is required (JSON keyed by target)")
    value = json.loads(raw)
    missing = sorted({d["target"] for d in DEPLOYMENTS} - set(value))
    if missing:
        raise SystemExit("RUNPOD_DEPLOYMENT_IDS misses: " + ", ".join(missing))
    return value


def _request(method: str, path: str, payload: dict, token: str) -> dict:
    request = urllib.request.Request(
        "https://rest.runpod.io/v1/" + path,
        data=json.dumps(payload).encode(), method=method,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sha", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    ids = _ids()
    token = os.environ.get("RUNPOD_DEPLOY_API_KEY", "")
    if args.apply and not token:
        raise SystemExit("RUNPOD_DEPLOY_API_KEY is required with --apply")

    for item in DEPLOYMENTS:
        target = item["target"]
        image = f"{REGISTRY}/hidevideo-worker-{item['profile']}:{args.sha}"
        template_id = ids[target]["template_id"]
        endpoint_id = ids[target]["endpoint_id"]
        template = {"imageName": image, "name": item["name"], "isPublic": False,
                    "containerDiskInGb": 50, "dockerEntrypoint": [], "dockerStartCmd": [],
                    "volumeInGb": 0, "volumeMountPath": "/runpod-volume"}
        endpoint = {"templateId": template_id, "name": item["name"], "workersMin": 0,
                    "workersMax": item["max_workers"], "idleTimeout": item["idle_seconds"],
                    "executionTimeoutMs": item["timeout_ms"], "flashboot": True,
                    "scalerType": "REQUEST_COUNT", "scalerValue": 1}
        if item["profile"] == "cpu":
            endpoint.update({"cpuFlavorIds": ["cpu3c"], "vcpuCount": 2})
        else:
            endpoint.update({"gpuTypeIds": GPU_TYPES, "gpuCount": 1, "minCudaVersion": "12.4"})
        print(json.dumps({"target": target, "image": image, "endpoint": endpoint}, sort_keys=True))
        if args.apply:
            _request("POST", f"templates/{template_id}/update", template, token)
            _request("PATCH", f"endpoints/{endpoint_id}", endpoint, token)


if __name__ == "__main__":
    main()
