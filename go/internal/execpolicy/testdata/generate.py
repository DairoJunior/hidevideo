#!/usr/bin/env python3
"""Emit the execution-routing decisions the web tier produces.

backend/core/execution_policy.py::recommend_route weighs a capability report
against a per-module profile. The Go control plane is always the *web* tier, so
it always feeds the same report — `routes_runtime.py::_web_report()`, which
declares nothing — and the decision collapses to a function of the module and
the requested route.

Rather than re-derive that collapse (and the user-facing Portuguese strings
that come with it) by reading the policy, this records what Python actually
returns for every combination. Regenerate with:

    docker run --rm -v "$PWD:/src" -w /src hidevideo-local-local-web \
        python go/internal/execpolicy/testdata/generate.py \
        > go/internal/execpolicy/testdata/vectors.json
"""

from __future__ import annotations

import json
import sys

from backend.api.routes_runtime import _web_report
from backend.core.execution_policy import POLICY_VERSION, recommend_route

MODULES = [
    "hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4",
    "hide_image_1", "hide_image_2",
]
ROUTES = ["auto", "local", "cloud"]


def main() -> int:
    report = _web_report()
    cases = []
    for module in MODULES:
        for requested in ROUTES:
            cases.append({
                "module_id": module,
                "requested_route": requested,
                "decision": recommend_route(module, report, requested=requested),
            })

    json.dump(
        {
            "_comment": (
                "Execution-routing decisions emitted by "
                "go/internal/execpolicy/testdata/generate.py from "
                "backend/core/execution_policy.py, against the web capability "
                "report. Test data only."
            ),
            "policy_version": POLICY_VERSION,
            "web_report": report,
            "cases": cases,
        },
        sys.stdout,
        indent=2,
        ensure_ascii=False,
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
