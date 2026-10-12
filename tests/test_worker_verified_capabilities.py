import hashlib
import json
from types import SimpleNamespace

from backend.models.worker_readiness import record_worker_capabilities


def release_manifest(tmp_path, release, content):
    artifact = "ocr/dbnet_resnet18.pt"
    raw = json.dumps({"schema_version": 2, "release": release, "models": [{
        "id": "ocr", "version": release, "source": "operator",
        "destination": artifact, "r2_key": f"models/releases/{release}/{artifact}",
        "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content),
        "required": True,
    }]}).encode()
    path = tmp_path / "manifest.json"
    path.write_bytes(raw)
    return path, {"id": release, "release": release,
                  "manifest_sha256": hashlib.sha256(raw).hexdigest()}


def test_promoted_release_requires_matching_manifest_and_artifact(monkeypatch, tmp_path):
    path, release_a = release_manifest(tmp_path, "a", b"model-a")
    monkeypatch.setenv("MODEL_MANIFEST_PATH", str(path))
    artifact = tmp_path / "ocr/dbnet_resnet18.pt"
    artifact.parent.mkdir()
    artifact.write_bytes(b"model-a")
    rows = []
    repository = SimpleNamespace(record_worker_state=lambda **row: rows.append(row))
    def refresh(active):
        rows.clear()
        record_worker_capabilities(worker_id="cpu", model_repository=repository,
            active_release=active, root=tmp_path, device_class="cpu", worker_class="cpu-video")
        return next(row for row in rows if row["model_key"] == "ocr_processor")
    assert refresh(release_a)["state"] == "ready"
    _, release_b = release_manifest(tmp_path, "b", b"model-b")
    # Even after the new manifest is installed, A's unchanged bytes cannot qualify for B.
    assert refresh(release_b)["state"] == "missing"
    artifact.write_bytes(b"model-b")
    assert refresh(release_a)["state"] == "missing"
    assert refresh(release_b)["state"] == "ready"


def test_presence_without_verified_manifest_never_publishes_ready(tmp_path, monkeypatch):
    path, release = release_manifest(tmp_path, "a", b"model-a")
    monkeypatch.setenv("MODEL_MANIFEST_PATH", str(path))
    artifact = tmp_path / "ocr/dbnet_resnet18.pt"
    artifact.parent.mkdir()
    artifact.write_bytes(b"model-a")
    release["manifest_sha256"] = "0" * 64
    rows = []
    record_worker_capabilities(worker_id="cpu", model_repository=SimpleNamespace(
        record_worker_state=lambda **row: rows.append(row)), active_release=release,
        root=tmp_path, device_class="cpu", worker_class="cpu-video")
    ocr = next(row for row in rows if row["model_key"] == "ocr_processor")
    assert ocr["state"] == "missing"
    assert ocr["verified_at"] is None


def test_release_change_invalidates_caches_and_race_preflight_rejects_old_bytes(tmp_path, monkeypatch):
    import pytest
    from backend.models import worker_readiness
    from backend.models.errors import ModelCapabilityUnavailable
    path, release_a = release_manifest(tmp_path, "a", b"model-a")
    monkeypatch.setenv("MODEL_MANIFEST_PATH", str(path))
    artifact = tmp_path / "ocr/dbnet_resnet18.pt"
    artifact.parent.mkdir()
    artifact.write_bytes(b"model-a")
    invalidations = []
    monkeypatch.setattr(worker_readiness, "invalidate_model_caches", lambda: invalidations.append(True))
    kwargs = dict(worker_id="cpu", model_repository=SimpleNamespace(record_worker_state=lambda **_: None),
                  root=tmp_path, device_class="cpu", worker_class="cpu-video")
    identity = record_worker_capabilities(active_release=release_a, **kwargs)
    record_worker_capabilities(active_release=release_a, cache_identity=identity, **kwargs)
    assert len(invalidations) == 1
    _, release_b = release_manifest(tmp_path, "b", b"model-b")
    with pytest.raises(ModelCapabilityUnavailable):
        record_worker_capabilities(active_release=release_b, cache_identity=identity,
                                   required=("ocr_processor",), **kwargs)
    assert len(invalidations) == 2


def test_cpu_worker_releases_cached_a_at_next_job_not_during_busy_refresh(monkeypatch, tmp_path):
    from contextlib import contextmanager
    import threading
    from backend.workers import runner
    from backend.models import artifact_repository, model_cache
    from backend.persistence import database
    from backend.storage.object_store import ObjectStore

    path, release_a = release_manifest(tmp_path, "a", b"model-a")
    monkeypatch.setenv("MODEL_MANIFEST_PATH", str(path))
    monkeypatch.setenv("ADVERSARIAL_VIDEO_MODEL_DIR", str(tmp_path))
    artifact = tmp_path / "ocr/dbnet_resnet18.pt"
    artifact.parent.mkdir()
    artifact.write_bytes(b"model-a")
    active = [release_a]
    monkeypatch.setattr(database, "get_database", lambda: object())
    monkeypatch.setattr(artifact_repository, "PostgresModelRepository", lambda _: SimpleNamespace(
        active_release=lambda: active[0], record_worker_state=lambda **_: None))
    monkeypatch.setattr(ObjectStore, "from_environment", lambda: object())
    monkeypatch.setattr(model_cache, "_clip_model", object())
    refresh = []
    @contextmanager
    def heartbeat(callback):
        refresh.append(callback)
        yield
    monkeypatch.setattr(runner, "_capability_inventory_heartbeat", heartbeat)
    stop = threading.Event()
    calls = []
    old_cache = object()
    def process(*_):
        assert model_cache._clip_model is None, "old-release cache entered next job"
        calls.append(True)
        if len(calls) == 1:
            model_cache._clip_model = old_cache
            _, active[0] = release_manifest(tmp_path, "b", b"model-b")
            artifact.write_bytes(b"model-b")
            refresh[0]()
            assert model_cache._clip_model is old_cache, "busy refresh disrupted in-flight job"
        return {}
    monkeypatch.setattr(runner, "_run_job_pipeline", process)
    class RunTwoJobs:
        def __init__(self, **kwargs): self.pipeline = kwargs["pipeline"]
        def run_once(self):
            self.pipeline(SimpleNamespace(config={"hide_mode": "hide_video_7",
                "_required_model_capabilities": ["ocr_processor"]}), None, tmp_path)
            if len(calls) == 2: stop.set()
            return True
    monkeypatch.setattr(runner, "WorkerRunner", RunTwoJobs)
    runner.run_worker("cpu", None, stop, worker_class="cpu-video")
    assert len(calls) == 2
