"""Fail-closed preparation gate for model-backed web workers."""

from __future__ import annotations

import os
import gc
import json
import hashlib
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from backend.models.artifact_manifest import ModelManifest
from backend.models.artifact_sync import ArtifactSynchronizer, _valid
from backend.models.capability_catalog import CAPABILITIES, required_processor_capabilities
from backend.models.capability_runtime import ensure_capabilities_available, inspect_local_capabilities
from backend.models.errors import ModelCapabilityUnavailable


def preflight_process_capabilities(
    config, *, distributed, repository, model_root, device_class="cpu",
) -> None:
    if config.get("hide_mode") not in {
        "hide_video_2", "hide_video_7", "hide_image_1", "hide_image_2",
    }:
        return
    required = tuple(dict.fromkeys((
        *required_processor_capabilities(config),
        *config.get("_required_model_capabilities", ()),
    )))
    if not required:
        return
    if distributed:
        worker_classes = (
            ("model-lab",)
            if config.get("hide_mode") in {"hide_image_1", "hide_image_2"}
            else ("cpu-video", "gpu-video")
        )
        if repository is None or not repository.ready_worker_for_capabilities(
            required, worker_classes=worker_classes,
        ):
            raise ModelCapabilityUnavailable(required)
    else:
        from backend.config import MODELS_DIR
        root = model_root or os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR") or MODELS_DIR
        ensure_capabilities_available(required, inspect_local_capabilities(root, device_class))


def record_worker_capabilities(
    *, worker_id, model_repository, active_release, root, device_class, worker_class,
    manifest_path=None, cache_identity=None, required=(), invalidate_caches=True,
):
    """Publish readiness only for artifacts verified against the active manifest.

    Return the verified identity so a worker can invalidate release-bound caches
    without discarding them on every heartbeat. No network or model loading occurs.
    """
    manifest_file = Path(manifest_path or os.environ.get(
        "MODEL_MANIFEST_PATH", Path(__file__).resolve().parents[2] / "packaging/model_manifest.json",
    ))
    identity = None
    artifacts = {}
    try:
        digest = hashlib.sha256(manifest_file.read_bytes()).hexdigest()
        manifest = ModelManifest.load(manifest_file)
        if (manifest.release == active_release["release"]
                and digest == active_release.get("manifest_sha256")):
            identity = (str(active_release["id"]), digest, str(Path(root).resolve()))
            artifacts = {item.destination: item for item in manifest.artifacts}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if invalidate_caches and identity != cache_identity:
        invalidate_model_caches()
    verified_statuses = {}
    for capability_id, status in inspect_local_capabilities(root, device_class).items():
        state, reason = status.state, status.reason
        if state == "ready":
            reason = "release_unverified" if identity is None else "artifact_unverified"
            try:
                cache_root = Path(root).resolve()
                verified = identity is not None and all(
                    destination in artifacts
                    and cache_root in (cache_root / destination).resolve().parents
                    and _valid(cache_root / destination, artifacts[destination])
                    for destination in CAPABILITIES[capability_id].artifacts
                )
                if verified:
                    reason = ""
                else:
                    state = "missing"
            except OSError:
                state, reason = "missing", "artifact_unreadable"
        verified_statuses[capability_id] = replace(status, state=state, reason=reason)
        model_repository.record_worker_state(
            worker_id=worker_id, release_id=active_release["id"],
            model_key=capability_id, version=active_release["release"],
            state=state, message=reason,
            worker_class=worker_class,
            verified_at=datetime.now(timezone.utc) if state == "ready" else None,
        )
    ensure_capabilities_available(required, verified_statuses)
    return identity


def invalidate_model_caches():
    """Discard loaded weights when their verified release identity changes."""
    from backend.models.model_cache import unload_models
    from backend.models.face_wrapper import unload_face_models
    from backend.models.ocr_wrapper import unload_ocr_model
    from backend.models.nsfw_wrapper import unload_nsfw_model
    from backend.models.ensemble_registry import unload_all_ensemble_models
    from backend.models.face_validator import unload_face_validator
    for unload in (unload_models, unload_face_models, unload_ocr_model,
                   unload_nsfw_model, unload_all_ensemble_models,
                   unload_face_validator):
        unload()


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
    if path.suffix.lower() == ".onnx":
        import onnxruntime

        session = onnxruntime.InferenceSession(
            str(path), providers=["CPUExecutionProvider"],
        )
        del session
        gc.collect()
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
            worker_class=worker_class, manifest_path=manifest_file,
        )
        return WorkerReadiness("ready", manifest.release, report.verified)
    except Exception as error:
        return WorkerReadiness("blocked", errors=(str(error)[:200],))
