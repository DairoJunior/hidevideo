import asyncio
import json
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException

from backend.api import routes_admin_models
from backend.api.routes_admin_models import ReleaseAction, get_model_status, promote_model_release
from backend.auth.dependencies import get_current_user
from backend.auth.models import User
from backend.models.capability_catalog import CapabilityStatus


class Repository:
    def __init__(self):
        self.promoted = []
    def list_releases(self): return [{"release": "v1", "active": True, "artifact_count": 14}]
    def worker_inventory(self): return [{"worker_id": "gpu-1", "state": "ready", "message": "ok"}]
    def events(self, limit=100): return []
    def promote_release(self, release_id, actor): self.promoted.append((release_id, actor))


def user(role="admin", two_factor=True):
    return User(id=str(uuid4()), username="admin", password_hash="x", role=role, totp_enabled=two_factor)


def test_admin_model_status_is_bounded_and_contains_no_storage_secrets():
    response = asyncio.run(get_model_status(repository=Repository(), capability_statuses=[], _admin=user()))
    assert response["releases"][0]["release"] == "v1"
    assert response["workers"][0]["worker_id"] == "gpu-1"
    assert response["events"] == []
    assert "r2_key" not in str(response).lower()


def test_admin_model_status_exposes_only_allowlisted_capability_fields():
    response = asyncio.run(get_model_status(
        repository=Repository(), _admin=user(), capability_statuses=[{
            "id": "ocr_processor", "role": "processor", "provider": "pytorch",
            "model_id": "dbnet-resnet18", "state": "missing", "reason": "artifact_missing",
            "path": "/private/model.pt", "sha256": "secret-hash",
            "r2_key": "secret-storage-key", "checksum": "secret-checksum",
            "environment": {"TOKEN": "secret-env"}, "hardware": "secret-hardware",
            "license_note": "secret-license", "unknown": "secret-extra",
        }],
    ))
    assert response["capabilities"] == [{
        "id": "ocr_processor", "role": "processor", "provider": "pytorch",
        "model_id": "dbnet-resnet18", "state": "missing", "reason": "artifact_missing",
    }]
    assert "/private" not in str(response)
    assert "secret" not in str(response)


def test_admin_model_status_maps_internal_capability_id_at_api_boundary():
    response = asyncio.run(get_model_status(
        repository=Repository(), _admin=user(), capability_statuses=[CapabilityStatus(
            capability_id="ocr_processor", role="processor", provider="pytorch",
            model_id="dbnet-resnet18", state="ready",
        )],
    ))
    assert response["capabilities"] == [{
        "id": "ocr_processor", "role": "processor", "provider": "pytorch",
        "model_id": "dbnet-resnet18", "state": "ready", "reason": "",
    }]
    assert "capability_id" not in response["capabilities"][0]


@pytest.mark.parametrize("message", [
    "Cannot read /private/secret/model.pt",
    "storage_key=models/releases/secret/weights.pt",
    "sha256=secret-checksum",
    "TOKEN=secret-environment-value",
    "RuntimeError: secret-exception-detail",
    {"path": "/private/secret", "environment": {"TOKEN": "secret"}},
])
def test_admin_worker_status_does_not_forward_private_error_messages(message):
    class PrivateWorkerRepository(Repository):
        def worker_inventory(self):
            return [{
                "worker_id": "cpu-video-1", "model_key": "ocr_processor",
                "version": "v1", "state": "blocked", "message": message,
                "verified_at": None, "last_heartbeat": None,
            }]

    status, payload, response_text = request_model_status(user(), PrivateWorkerRepository)
    assert status == 200
    assert payload["workers"] == [{
        "worker_id": "cpu-video-1", "model_key": "ocr_processor",
        "version": "v1", "state": "blocked",
        "verified_at": None, "last_heartbeat": None,
    }]
    assert "secret" not in response_text
    assert "/private" not in response_text


@pytest.mark.parametrize("field,limit", [
    ("id", 96), ("role", 32), ("provider", 64),
    ("model_id", 96), ("state", 32), ("reason", 96),
])
def test_capability_strings_are_bounded(field, limit):
    response = asyncio.run(get_model_status(
        repository=Repository(), _admin=user(), capability_statuses=[{field: "x" * (limit + 20)}],
    ))
    assert response["capabilities"][0][field] == "x" * limit
    assert set(response["capabilities"][0]) == {"id", "role", "provider", "model_id", "state", "reason"}


def test_capability_fields_do_not_stringify_nested_private_data():
    response = asyncio.run(get_model_status(
        repository=Repository(), _admin=user(), capability_statuses=[{
            "id": "ocr_processor", "role": None, "provider": {"path": "/private/provider"},
            "model_id": ["secret-model"], "state": "missing", "reason": {"sha256": "secret-hash"},
        }],
    ))
    assert response["capabilities"] == [{
        "id": "ocr_processor", "role": "", "provider": "", "model_id": "",
        "state": "missing", "reason": "",
    }]


def request_model_status(current_user, repository):
    app = FastAPI()
    app.include_router(routes_admin_models.router)
    app.dependency_overrides[get_current_user] = lambda: current_user
    app.dependency_overrides[routes_admin_models._repository] = repository
    async def request():
        messages = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        await app({
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": "GET", "scheme": "http", "path": "/api/admin/models",
            "raw_path": b"/api/admin/models", "query_string": b"", "headers": [],
            "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 80),
        }, receive, send)
        status = next(message["status"] for message in messages if message["type"] == "http.response.start")
        body = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
        return status, json.loads(body), body.decode()

    return asyncio.run(request())


def test_common_user_cannot_receive_or_resolve_model_diagnostics():
    def forbidden_repository():
        pytest.fail("Common users must be rejected before resolving model diagnostics")

    status, payload, _ = request_model_status(user(role="user"), forbidden_repository)
    assert status == 403
    assert payload == {"detail": "Admin privileges required"}


def test_production_dependency_reports_local_artifact_status_without_paths(monkeypatch, tmp_path):
    from backend import config

    monkeypatch.setattr(config, "USE_DISTRIBUTED_WORKERS", False)
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    (tmp_path / "ocr").mkdir()
    (tmp_path / "ocr/dbnet_resnet18.pt").write_bytes(b"fixture")
    status, payload, text = request_model_status(user(), Repository)
    assert status == 200
    capabilities = {row["id"]: row for row in payload["capabilities"]}
    assert capabilities["ocr_processor"]["state"] == "ready"
    assert capabilities["face_processor"]["state"] == "missing"
    assert capabilities["face_processor"]["reason"] == "artifact_missing"
    assert capabilities["video_temporal_validator"]["state"] == "disabled"
    assert str(tmp_path) not in text


def test_production_dependency_uses_repository_readiness_in_distributed_mode(monkeypatch, tmp_path):
    from backend import config

    monkeypatch.setattr(config, "USE_DISTRIBUTED_WORKERS", True)
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)

    class DistributedRepository(Repository):
        def ready_worker_for_capabilities(self, model_keys):
            return tuple(model_keys) == ("ocr_processor",)

    status, payload, text = request_model_status(user(), DistributedRepository)
    assert status == 200
    capabilities = {row["id"]: row for row in payload["capabilities"]}
    assert capabilities["ocr_processor"]["state"] == "ready"
    assert capabilities["face_processor"]["state"] == "missing"
    assert capabilities["face_processor"]["reason"] == "no_ready_worker"
    assert capabilities["video_temporal_validator"]["state"] == "disabled"
    assert str(tmp_path) not in text


def test_serverless_validator_is_distinguished_from_persistent_worker_readiness(monkeypatch, tmp_path):
    from backend import config

    monkeypatch.setattr(config, "USE_DISTRIBUTED_WORKERS", True)
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    monkeypatch.setenv("RUNPOD_ENDPOINT_ID", "endpoint-configured")
    monkeypatch.setenv("RUNPOD_API_KEY", "private-key")
    monkeypatch.setenv("RUNPOD_BRIDGE_URL", "https://app.example.com")
    monkeypatch.setenv("RUNPOD_BRIDGE_SIGNING_SECRET", "private-signing-secret")

    class NoReadyWorkers(Repository):
        def ready_worker_for_capabilities(self, _model_keys):
            return False

    status, payload, text = request_model_status(user(), NoReadyWorkers)
    assert status == 200
    capabilities = {row["id"]: row for row in payload["capabilities"]}
    assert capabilities["face_validator"]["state"] == "optional"
    assert capabilities["face_validator"]["reason"] == "serverless_per_job_result"
    assert "endpoint-configured" not in text
    assert "private-key" not in text


def test_incomplete_serverless_bridge_is_not_reported_as_available(monkeypatch, tmp_path):
    from backend import config

    monkeypatch.setattr(config, "USE_DISTRIBUTED_WORKERS", True)
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    monkeypatch.setenv("RUNPOD_ENDPOINT_ID", "endpoint-configured")
    monkeypatch.setenv("RUNPOD_API_KEY", "private-key")
    monkeypatch.delenv("RUNPOD_BRIDGE_URL", raising=False)
    monkeypatch.delenv("RUNPOD_BRIDGE_SIGNING_SECRET", raising=False)

    class NoReadyWorkers(Repository):
        def ready_worker_for_capabilities(self, _model_keys):
            return False

    status, payload, text = request_model_status(user(), NoReadyWorkers)
    assert status == 200
    capabilities = {row["id"]: row for row in payload["capabilities"]}
    assert capabilities["face_validator"]["state"] == "missing"
    assert capabilities["face_validator"]["reason"] == "no_ready_worker"
    assert "endpoint-configured" not in text
    assert "private-key" not in text


def test_mutation_requires_enabled_2fa_and_explicit_confirmation():
    payload = ReleaseAction(release_id=str(uuid4()), confirmation="PROMOVER")
    with pytest.raises(HTTPException) as raised:
        asyncio.run(promote_model_release(payload, repository=Repository(), admin=user(two_factor=False)))
    assert raised.value.status_code == 403
    with pytest.raises(HTTPException) as raised:
        asyncio.run(promote_model_release(payload.model_copy(update={"confirmation": "não"}), repository=Repository(), admin=user()))
    assert raised.value.status_code == 400
