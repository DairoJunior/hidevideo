#!/usr/bin/env python3
"""Emit the ProcessRequest field contract from the pydantic model.

`POST /api/process` accepts about sixty tuned parameters, and their bounds are
not cosmetic: `uap_epochs`, `hv4_steps` and `batch_size` decide how long a job
occupies a GPU that is billed by the second, and `eps` decides whether the
output is usable at all. The Go control plane has to enforce the same limits,
and a table that size is not something to keep in step by eye.

So the model is dumped here and a Go test compares it field by field against
the table in jobconfig.go — name, type, default and every bound. Regenerate:

    docker run --rm -v "$PWD:/src" -w /src -e PYTHONPATH=/src -e AUTH_SECRET_KEY=x \
        hidevideo-local-local-web \
        python go/internal/jobconfig/testdata/generate.py \
        > go/internal/jobconfig/testdata/fields.json
"""

from __future__ import annotations

import json
import sys
import typing

from backend.api.routes_process import ProcessRequest

_TYPE_NAMES = {str: "string", int: "int", float: "float", bool: "bool"}


def _type_name(annotation) -> str:
    """Reduce an annotation to the shape the Go table describes."""
    if annotation in _TYPE_NAMES:
        return _TYPE_NAMES[annotation]
    origin = typing.get_origin(annotation)
    if origin is list:
        return "list[string]"
    # Optional[X] is a Union with NoneType.
    args = [a for a in typing.get_args(annotation) if a is not type(None)]
    if len(args) == 1:
        return "optional[" + _type_name(args[0]) + "]"
    raise AssertionError(f"unhandled annotation {annotation!r}")


def main() -> int:
    fields = []
    for name, field in ProcessRequest.model_fields.items():
        spec = {
            "name": name,
            "type": _type_name(field.annotation),
            "required": field.is_required(),
        }
        if not field.is_required():
            spec["default"] = field.get_default(call_default_factory=True)
        for constraint in field.metadata:
            for attribute in ("pattern", "ge", "le", "gt", "lt", "min_length", "max_length"):
                if hasattr(constraint, attribute):
                    spec[attribute] = getattr(constraint, attribute)
        fields.append(spec)

    json.dump(
        {
            "_comment": (
                "ProcessRequest's field contract, emitted by "
                "go/internal/jobconfig/testdata/generate.py from "
                "backend/api/routes_process.py. Test data only."
            ),
            "fields": fields,
        },
        sys.stdout,
        indent=2,
        ensure_ascii=False,
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
