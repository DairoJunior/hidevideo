"""Fail-closed preparation gate for model-backed web workers."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from backend.models.artifact_manifest import ModelManifest
from backend.models.artifact_sync import ArtifactSynchronizer


@dataclass(frozen=True)
class WorkerReadiness:
    state: str
    release: str = ""
    verified: int = 0
    errors: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return self.state == "ready" and not self.errors


def prepare_worker_models(*, worker_id, object_store, model_repository, manifest_path=None, cache_root=None, warm=None):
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
        if warm:
            warm(manifest, root)
        for artifact in manifest.artifacts:
            model_repository.record_worker_state(
                worker_id=worker_id,
                release_id=active["id"],
                model_key=artifact.id,
                version=artifact.version,
                observed_sha256=artifact.sha256,
                state="ready",
                verified_at=datetime.now(timezone.utc),
            )
        return WorkerReadiness("ready", manifest.release, report.verified)
    except Exception as error:
        return WorkerReadiness("blocked", errors=(str(error)[:200],))
