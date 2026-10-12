"""Fail-closed preparation gate for model-backed web workers."""

from __future__ import annotations

import os
import gc
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from backend.models.artifact_manifest import ModelManifest
from backend.models.artifact_sync import ArtifactSynchronizer
from backend.models.capability_catalog import required_processor_capabilities
from backend.models.capability_runtime import ensure_capabilities_available, inspect_local_capabilities
from backend.models.errors import ModelCapabilityUnavailable


def preflight_process_capabilities(
    config, *, distributed, repository, model_root, device_class="cpu",
) -> None:
    if config.get("hide_mode") not in {"hide_video_2", "hide_video_7"}:
        return
    required = tuple(dict.fromkeys((
        *required_processor_capabilities(config),
        *config.get("_required_model_capabilities", ()),
    )))
    if not required:
        return
    if distributed:
        if repository is None or not repository.ready_worker_for_capabilities(required):
            raise ModelCapabilityUnavailable(required)
    else:
        from backend.config import MODELS_DIR
        root = model_root or os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR") or MODELS_DIR
        ensure_capabilities_available(required, inspect_local_capabilities(root, device_class))


def record_worker_capabilities(
    *, worker_id, model_repository, active_release, root, device_class, worker_class,
):
    """Publish stable catalog IDs with the inspector's exact states and reasons."""
    for capability_id, status in inspect_local_capabilities(root, device_class).items():
        model_repository.record_worker_state(
            worker_id=worker_id, release_id=active_release["id"],
            model_key=capability_id, version=active_release["release"],
            state=status.state, message=status.reason,
            worker_class=worker_class,
            verified_at=datetime.now(timezone.utc) if status.state == "ready" else None,
        )


@dataclass(frozen=True)
class WorkerReadiness:
    state: str
    release: str = ""
    verified: int = 0
    errors: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return self.state == "ready" and not self.errors


def _torch_deserialize(path: Path, _model_key: str) -> None:
    import torch
    try:
        value = torch.jit.load(str(path), map_location="cpu")
    except (RuntimeError, ValueError):
        value = torch.load(str(path), map_location="cpu", weights_only=False)
    del value
    gc.collect()


def _warm_artifact(path: Path, model_key: str, root: Path) -> None:
    if model_key == "open-nsfw-definition":
        if path.stat().st_size <= 0:
            raise ValueError("open_nsfw_definition_empty")
        return
    if model_key == "open-nsfw-weights":
        definition = root / "open_nsfw/deploy.prototxt"
        net = cv2.dnn.readNet(str(path), str(definition))
        sample = np.zeros((224, 224, 3), dtype=np.uint8)
        net.setInput(cv2.dnn.blobFromImage(
            sample, 1.0, (224, 224), (104.0, 117.0, 123.0),
            swapRB=False, crop=False,
        ))
        probabilities = np.asarray(net.forward()).reshape(-1)
        if probabilities.size < 2 or not np.isfinite(probabilities[:2]).all():
            raise ValueError("open_nsfw_warmup_failed")
        return
    _torch_deserialize(path, model_key)


def warm_verified_artifacts(manifest, root: str | Path, *, loader=None) -> None:
    cache_root = Path(root)
    marker = cache_root / f".warm-{manifest.release}.json"
    if marker.is_file():
        try:
            value = json.loads(marker.read_text(encoding="utf-8"))
            if value == {"release": manifest.release, "artifacts": len(manifest.artifacts)}:
                return
        except (OSError, ValueError):
            pass
    for artifact in manifest.artifacts:
        path = cache_root / artifact.destination
        if loader is not None:
            loader(path, artifact.id)
        else:
            _warm_artifact(path, artifact.id, cache_root)
    temporary = marker.with_suffix(".partial")
    temporary.write_text(
        json.dumps({"release": manifest.release, "artifacts": len(manifest.artifacts)}, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(temporary, marker)


def prepare_worker_models(
    *, worker_id, object_store, model_repository, manifest_path=None, cache_root=None,
    warm=None, device_class="gpu", worker_class="model-lab",
):
    manifest_file = Path(manifest_path or os.environ.get(
        "MODEL_MANIFEST_PATH",
        Path(__file__).resolve().parents[2] / "packaging" / "model_manifest.json",
    ))
    root = Path(cache_root or os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR", "/var/lib/hidevideo/models"))
    try:
        manifest = ModelManifest.load(manifest_file)
        active = model_repository.active_release()
        if not active or active["release"] != manifest.release:
            return WorkerReadiness("blocked", manifest.release, errors=("active_release_mismatch",))
        report = ArtifactSynchronizer(object_store).sync(manifest, root)
        for artifact in manifest.artifacts:
            model_repository.record_worker_state(
                worker_id=worker_id,
                release_id=active["id"],
                model_key=artifact.id,
                version=artifact.version,
                observed_sha256=artifact.sha256,
                state="warming",
                worker_class=worker_class,
            )
        (warm or warm_verified_artifacts)(manifest, root)
        for artifact in manifest.artifacts:
            model_repository.record_worker_state(
                worker_id=worker_id,
                release_id=active["id"],
                model_key=artifact.id,
                version=artifact.version,
                observed_sha256=artifact.sha256,
                state="ready",
                worker_class=worker_class,
                verified_at=datetime.now(timezone.utc),
            )
        record_worker_capabilities(
            worker_id=worker_id, model_repository=model_repository,
            active_release=active, root=root, device_class=device_class,
            worker_class=worker_class,
        )
        return WorkerReadiness("ready", manifest.release, report.verified)
    except Exception as error:
        return WorkerReadiness("blocked", errors=(str(error)[:200],))
