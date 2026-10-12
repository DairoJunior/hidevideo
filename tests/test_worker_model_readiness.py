from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from backend.models.worker_readiness import WorkerReadiness, warm_verified_artifacts
from backend.workers.runner import WorkerRunner
import threading


class Jobs:
    def __init__(self):
        self.claim_calls = 0
    def claim_next(self, *_):
        self.claim_calls += 1


def test_worker_never_claims_before_models_are_ready(tmp_path):
    jobs = Jobs()
    runner = WorkerRunner(
        worker_id="worker", job_repository=jobs, upload_repository=object(),
        object_store=object(), pipeline=lambda *_: None, workspace_root=tmp_path,
        readiness=WorkerReadiness("blocked", errors=("missing",)),
    )
    assert runner.run_once() is False
    assert jobs.claim_calls == 0


def test_ready_worker_may_claim(tmp_path):
    jobs = Jobs()
    runner = WorkerRunner(
        worker_id="worker", job_repository=jobs, upload_repository=object(),
        object_store=object(), pipeline=lambda *_: None, workspace_root=tmp_path,
        readiness=WorkerReadiness("ready"),
    )
    assert runner.run_once() is False
    assert jobs.claim_calls == 1


def test_cpu_startup_records_local_catalog_without_sync_or_warmup(monkeypatch, tmp_path):
    from backend.workers.runner import run_worker
    from backend.models import artifact_repository, worker_readiness
    from backend.models.capability_catalog import CAPABILITIES
    from backend.persistence import database
    from backend.storage.object_store import ObjectStore
    from types import SimpleNamespace

    rows = []
    repository = SimpleNamespace(
        active_release=lambda: {"id": "active-id", "release": "active-release"},
        record_worker_state=lambda **values: rows.append(values),
    )
    monkeypatch.setattr(database, "get_database", lambda: object())
    monkeypatch.setattr(artifact_repository, "PostgresModelRepository", lambda _: repository)
    monkeypatch.setattr(ObjectStore, "from_environment", lambda: object())
    monkeypatch.setenv("ADVERSARIAL_VIDEO_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(worker_readiness.ArtifactSynchronizer, "sync",
                        lambda *_: (_ for _ in ()).throw(AssertionError("CPU startup must not download")))
    monkeypatch.setattr(worker_readiness, "warm_verified_artifacts",
                        lambda *_: (_ for _ in ()).throw(AssertionError("CPU startup must not warm")))
    stop = threading.Event()
    stop.set()

    run_worker("cpu-video-1", None, stop, worker_class="cpu-video")

    assert {row["model_key"] for row in rows} == set(CAPABILITIES)
    assert all(row["release_id"] == "active-id" for row in rows)
    assert all(row["worker_class"] == "cpu-video" for row in rows)
    ocr = next(row for row in rows if row["model_key"] == "ocr_processor")
    assert ocr["state"] == "missing"
    assert ocr["message"] == "artifact_missing"
    auditor = next(row for row in rows if row["model_key"] == "multimodal_auditor")
    assert auditor["state"] == "disabled"
    assert auditor["message"] == "runtime_not_integrated"


def test_inventory_heartbeat_refreshes_catalog_when_worker_is_busy(monkeypatch, tmp_path):
    import hashlib
    import json
    from backend.workers import runner
    from backend.models.worker_readiness import record_worker_capabilities
    from types import SimpleNamespace

    assert hasattr(runner, "_capability_inventory_heartbeat"), "inventory heartbeat is missing"
    updated = threading.Event()
    states = []
    def record(**values):
        if values["model_key"] == "ocr_processor":
            states.append(values["state"])
            if values["state"] == "missing":
                updated.set()
    repository = SimpleNamespace(record_worker_state=record)
    artifact = tmp_path / "ocr/dbnet_resnet18.pt"
    artifact.parent.mkdir()
    artifact.write_bytes(b"installed")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"schema_version": 2, "release": "active-release", "models": [{
        "id": "ocr", "version": "active-release", "source": "operator", "required": True,
        "destination": "ocr/dbnet_resnet18.pt", "r2_key": "models/releases/active-release/ocr.pt",
        "sha256": hashlib.sha256(b"installed").hexdigest(), "size_bytes": 9,
    }]}))
    monkeypatch.setenv("MODEL_MANIFEST_PATH", str(manifest))
    def refresh():
        record_worker_capabilities(
            worker_id="cpu-video-1", model_repository=repository,
            active_release={"id": "active-id", "release": "active-release",
                            "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()},
            root=tmp_path, device_class="cpu", worker_class="cpu-video",
        )
    refresh()
    artifact.unlink()
    with runner._capability_inventory_heartbeat(refresh, interval=0.01):
        assert updated.wait(1), "busy worker failed to refresh its capabilities"
    assert states[0] == "ready"
    assert states[-1] == "missing"


def test_warmup_loads_every_artifact_once_and_reuses_release_marker(tmp_path):
    class Artifact:
        def __init__(self, name):
            self.id = name
            self.destination = f"models/{name}.pt"
    class Manifest:
        release = "v1"
        artifacts = (Artifact("one"), Artifact("two"))
    for artifact in Manifest.artifacts:
        path = tmp_path / artifact.destination
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"model")
    loaded = []
    warm_verified_artifacts(Manifest, tmp_path, loader=lambda path, key: loaded.append((path, key)))
    warm_verified_artifacts(Manifest, tmp_path, loader=lambda *_: (_ for _ in ()).throw(AssertionError("marker must skip")))
    assert [key for _, key in loaded] == ["one", "two"]


@patch("backend.models.worker_readiness.cv2.dnn.readNet")
def test_warmup_validates_open_nsfw_as_caffe_not_torch(read_net, tmp_path):
    class Artifact:
        def __init__(self, model_id, destination):
            self.id = model_id
            self.destination = destination
    class Manifest:
        release = "v2"
        artifacts = (
            Artifact("open-nsfw-definition", "open_nsfw/deploy.prototxt"),
            Artifact(
                "open-nsfw-weights",
                "open_nsfw/resnet_50_1by2_nsfw.caffemodel",
            ),
        )
    for artifact in Manifest.artifacts:
        path = tmp_path / artifact.destination
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"model")
    net = Mock()
    net.forward.return_value = np.array([[0.8, 0.2]], dtype=np.float32)
    read_net.return_value = net

    warm_verified_artifacts(Manifest, tmp_path)

    read_net.assert_called_once_with(
        str(tmp_path / "open_nsfw/resnet_50_1by2_nsfw.caffemodel"),
        str(tmp_path / "open_nsfw/deploy.prototxt"),
    )
    net.setInput.assert_called_once()


def test_warmup_loads_onnx_artifact_with_onnxruntime(monkeypatch, tmp_path):
    from backend.models import worker_readiness

    path = tmp_path / "insightface/antelopev2/glintr100.onnx"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"onnx")
    calls = []

    class Runtime:
        @staticmethod
        def InferenceSession(filename, *, providers):
            calls.append((filename, providers))
            return object()

    monkeypatch.setitem(__import__("sys").modules, "onnxruntime", Runtime)
    monkeypatch.setattr(
        worker_readiness,
        "_torch_deserialize",
        lambda *_: (_ for _ in ()).throw(AssertionError("ONNX must not use torch.load")),
    )

    worker_readiness._warm_artifact(path, "insightface-antelope-recognition", tmp_path)

    assert calls == [(str(path), ["CPUExecutionProvider"])]
