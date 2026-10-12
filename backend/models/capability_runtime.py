"""Inexpensive local capability inspection without model loading or downloads."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import importlib.util
from pathlib import Path

from backend.models.capability_catalog import CAPABILITIES, CapabilityStatus
from backend.models.errors import ModelCapabilityUnavailable


def inspect_local_capabilities(
    root: str | Path, device_class: str,
) -> dict[str, CapabilityStatus]:
    """Inspect only catalog-declared files under an explicit model root.

    Ready denotes artifact presence and device compatibility. Artifact integrity
    and actual model loading remain the release verifier and loader's duties.
    """
    model_root = Path(root)
    statuses = {}
    for capability_id, capability in CAPABILITIES.items():
        if not capability.enabled:
            state, reason = "disabled", capability.disabled_reason
        elif device_class not in capability.device_classes:
            state, reason = "incompatible", "device_unsupported"
        else:
            try:
                present = all((model_root / artifact).is_file() for artifact in capability.artifacts)
                if not present:
                    state, reason = "missing", "artifact_missing"
                elif any(
                    importlib.util.find_spec(module_name) is None
                    for module_name in capability.runtime_dependencies
                ):
                    state, reason = "missing", "runtime_dependency_missing"
                else:
                    state, reason = "ready", ""
            except OSError:
                state, reason = "missing", "artifact_unreadable"
        statuses[capability_id] = CapabilityStatus(
            capability_id=capability_id,
            role=capability.role,
            provider=capability.provider,
            model_id=capability.model_id,
            state=state,
            reason=reason,
        )
    return statuses


def ensure_capabilities_available(
    required: Iterable[str],
    statuses: Mapping[str, CapabilityStatus | Mapping[str, object]],
) -> None:
    """Reject every required capability without a catalog-known ready status."""
    unavailable = []
    for capability_id in required:
        status = statuses.get(capability_id)
        if isinstance(status, CapabilityStatus):
            state = status.state
        elif isinstance(status, Mapping):
            state = status.get("state")
        else:
            state = None
        if capability_id not in CAPABILITIES or state != "ready":
            unavailable.append(capability_id)
    if unavailable:
        raise ModelCapabilityUnavailable(tuple(unavailable))
