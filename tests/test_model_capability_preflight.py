from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event

from backend.models import worker_readiness
from backend.models.artifact_repository import PostgresModelRepository, validate_worker_state
from backend.models.errors import ModelCapabilityUnavailable


class InventoryDatabase:
    """Execute the repository's real SELECT against a small inventory fixture."""

    def __init__(self, rows=(), *, active=True):
        self.engine = create_engine("sqlite://")
        self.statements = []
        with self.engine.begin() as connection:
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS hidevideo")
            connection.exec_driver_sql("CREATE TABLE hidevideo.model_releases (id TEXT, active BOOLEAN)")
            connection.exec_driver_sql(
                "CREATE TABLE hidevideo.worker_model_inventory "
                "(worker_id TEXT, model_key TEXT, release_id TEXT, state TEXT, "
                "worker_class TEXT, last_heartbeat DATETIME)"
            )
            connection.exec_driver_sql(
                "INSERT INTO hidevideo.model_releases VALUES ('current', ?), ('retired', 0)",
                (active,),
            )
            for row in rows:
                worker, capability, release, state = row[:4]
                worker_class, heartbeat = row[4:] or ("cpu-video", datetime.now(timezone.utc))
                connection.exec_driver_sql(
                    "INSERT INTO hidevideo.worker_model_inventory VALUES (?, ?, ?, ?, ?, ?)",
                    (worker, capability, release, state, worker_class,
                     heartbeat.replace(tzinfo=None).isoformat(sep=" ")),
                )
        event.listen(self.engine, "before_cursor_execute", self._record)

    def _record(self, _connection, _cursor, statement, parameters, _context, _many):
        self.statements.append((statement, parameters))

    @contextmanager
    def get_session(self):
        with self.engine.begin() as connection:
            yield connection


def preflight(*args, **kwargs):
    assert hasattr(worker_readiness, "preflight_process_capabilities"), "capability preflight is missing"
    return worker_readiness.preflight_process_capabilities(*args, **kwargs)


@pytest.mark.parametrize("module", ["hide_video_2", "hide_video_7"])
def test_plain_jobs_do_not_require_optional_validators(tmp_path, module):
    preflight({"hide_mode": module}, distributed=False, repository=None, model_root=tmp_path)
    preflight({"hide_mode": module}, distributed=True, repository=None, model_root=None)


def test_local_hv7_rejects_requested_ocr(tmp_path):
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        preflight({"hide_mode": "hide_video_7", "ocr_attack": True},
                  distributed=False, repository=None, model_root=tmp_path)
    assert raised.value.capabilities == ("ocr_processor",)


def test_local_hv2_accepts_installed_processor_without_validators(tmp_path):
    (tmp_path / "ocr").mkdir()
    (tmp_path / "ocr/dbnet_resnet18.pt").write_bytes(b"installed")
    preflight({"hide_mode": "hide_video_2", "ocr_attack": True},
              distributed=False, repository=None, model_root=tmp_path)


@pytest.mark.parametrize(("mode", "required"), [
    ("hide_image_1", ("yolo_classifier", "clip_classifier")),
    (
        "hide_image_2",
        ("face_processor", "ocr_processor", "content_classifier_processor"),
    ),
])
def test_local_image_modes_fail_before_processing_when_processors_are_missing(
    tmp_path, mode, required,
):
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        preflight(
            {"hide_mode": mode}, distributed=False,
            repository=None, model_root=tmp_path,
        )

    assert raised.value.capabilities == required


@pytest.mark.parametrize("complete", [False, True])
def test_distributed_preflight_requires_one_worker_with_complete_set(complete):
    rows = [("worker-a", "ocr_processor", "current", "ready"),
            ("worker-b", "face_processor", "current", "ready")]
    if complete:
        rows.append(("worker-a", "face_processor", "current", "ready"))
    repository = PostgresModelRepository(InventoryDatabase(rows))
    config = {"hide_mode": "hide_video_2", "ocr_attack": True, "face_attack": True}
    if complete:
        preflight(config, distributed=True, repository=repository, model_root=None)
    else:
        with pytest.raises(ModelCapabilityUnavailable) as raised:
            preflight(config, distributed=True, repository=repository, model_root=None)
        assert raised.value.capabilities == ("ocr_processor", "face_processor")


@pytest.mark.parametrize(
    ("mode", "required"),
    [
        ("hide_image_1", ("yolo_classifier", "clip_classifier")),
        (
            "hide_image_2",
            ("face_processor", "ocr_processor", "content_classifier_processor"),
        ),
    ],
)
def test_distributed_image_preflight_targets_only_model_lab_workers(mode, required):
    calls = []

    class Repository:
        def ready_worker_for_capabilities(self, model_keys, *, worker_classes):
            calls.append((model_keys, worker_classes))
            return True

    preflight(
        {"hide_mode": mode}, distributed=True,
        repository=Repository(), model_root=None,
    )

    assert calls == [(required, ("model-lab",))]


@pytest.mark.parametrize("active,state,release,expected", [
    (True, "ready", "current", True),
    (True, "missing", "current", False),
    (True, "ready", "retired", False),
    (False, "ready", "current", False),
])
def test_repository_only_accepts_ready_capabilities_from_active_release(active, state, release, expected):
    database = InventoryDatabase([("worker", "ocr_processor", release, state)], active=active)
    repository = PostgresModelRepository(database)
    assert hasattr(repository, "ready_worker_for_capabilities"), "capability query is missing"
    assert repository.ready_worker_for_capabilities(("ocr_processor",)) is expected
    assert len(database.statements) == 1
    sql, parameters = database.statements[0]
    assert "ocr_processor" not in sql
    assert "ocr_processor" in parameters


def test_repository_rejects_unknown_capability_without_binding_it():
    database = InventoryDatabase([("worker", "invented_processor", "current", "ready")])
    repository = PostgresModelRepository(database)
    assert hasattr(repository, "ready_worker_for_capabilities"), "capability query is missing"
    assert repository.ready_worker_for_capabilities(("invented_processor",)) is False
    assert database.statements == []


@pytest.mark.parametrize("worker_class,age,state,expected", [
    ("cpu-video", 0, "ready", True),
    ("cpu-audio", 0, "ready", False),
    ("model-lab", 0, "ready", False),
    (None, 0, "ready", False),
    ("cpu-video", 3600, "ready", False),
    ("cpu-video", 0, "warming", False),
])
def test_repository_requires_eligible_live_ready_worker(worker_class, age, state, expected):
    heartbeat = datetime.now(timezone.utc) - timedelta(seconds=age)
    repository = PostgresModelRepository(InventoryDatabase([
        ("worker", "ocr_processor", "current", state, worker_class, heartbeat),
    ]))
    assert repository.ready_worker_for_capabilities(("ocr_processor",)) is expected


@pytest.mark.parametrize("complete", [False, True])
def test_repository_accepts_complete_model_lab_only_when_explicitly_requested(complete):
    rows = [
        ("image-worker", "yolo_classifier", "current", "ready", "model-lab",
         datetime.now(timezone.utc)),
    ]
    if complete:
        rows.append(
            ("image-worker", "clip_classifier", "current", "ready", "model-lab",
             datetime.now(timezone.utc)),
        )
    repository = PostgresModelRepository(InventoryDatabase(rows))
    required = ("yolo_classifier", "clip_classifier")

    assert repository.ready_worker_for_capabilities(required) is False
    assert repository.ready_worker_for_capabilities(
        required, worker_classes=("model-lab",),
    ) is complete


@pytest.mark.parametrize("state", ["missing", "incompatible", "disabled", "optional"])
def test_inventory_preserves_bounded_catalog_states(state):
    assert validate_worker_state(state) == state


def test_preparation_records_capabilities_after_warmup(monkeypatch, tmp_path):
    import hashlib
    import json
    from backend.models.capability_catalog import CAPABILITIES, CapabilityStatus

    rows = []
    warmed = []
    artifact = tmp_path / "ocr/dbnet_resnet18.pt"
    artifact.parent.mkdir()
    artifact.write_bytes(b"installed")
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"schema_version": 2, "release": "release-1", "models": [{
        "id": "ocr", "version": "release-1", "source": "operator", "required": True,
        "destination": "ocr/dbnet_resnet18.pt", "r2_key": "models/releases/release-1/ocr.pt",
        "sha256": hashlib.sha256(b"installed").hexdigest(), "size_bytes": 9,
    }]}))
    monkeypatch.setattr(worker_readiness.ArtifactSynchronizer, "sync",
                        lambda *_: SimpleNamespace(verified=0))
    statuses = {
        key: CapabilityStatus(key, item.role, item.provider, item.model_id,
                              "ready" if key == "ocr_processor" else "disabled",
                              "" if key == "ocr_processor" else "capability_disabled")
        for key, item in CAPABILITIES.items()
    }

    def inspect(root, device_class):
        assert warmed == [True]
        assert root == tmp_path
        assert device_class == "cpu"
        return statuses

    monkeypatch.setattr(worker_readiness, "inspect_local_capabilities", inspect, raising=False)
    repository = SimpleNamespace(
        active_release=lambda: {"id": "release-id", "release": "release-1",
                               "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest()},
        record_worker_state=lambda **values: rows.append(values),
    )
    result = worker_readiness.prepare_worker_models(
        worker_id="cpu-video-1", object_store=object(), model_repository=repository,
        cache_root=tmp_path, manifest_path=manifest_path,
        warm=lambda *_: warmed.append(True), device_class="cpu",
    )
    assert result.ready
    assert {row["model_key"] for row in rows} == set(CAPABILITIES) | {"ocr"}
    assert next(row for row in rows if row["model_key"] == "ocr_processor")["state"] == "ready"
    disabled = next(row for row in rows if row["model_key"] == "ocr_validator")
    assert disabled["state"] == "disabled"
    assert disabled["message"] == "capability_disabled"
