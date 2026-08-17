import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException

from backend.api.routes_admin_models import ReleaseAction, get_model_status, promote_model_release
from backend.auth.models import User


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
    response = asyncio.run(get_model_status(repository=Repository(), _admin=user()))
    assert response["releases"][0]["release"] == "v1"
    assert "r2_key" not in str(response).lower()


def test_mutation_requires_enabled_2fa_and_explicit_confirmation():
    payload = ReleaseAction(release_id=str(uuid4()), confirmation="PROMOVER")
    with pytest.raises(HTTPException) as raised:
        asyncio.run(promote_model_release(payload, repository=Repository(), admin=user(two_factor=False)))
    assert raised.value.status_code == 403
    with pytest.raises(HTTPException) as raised:
        asyncio.run(promote_model_release(payload.model_copy(update={"confirmation": "não"}), repository=Repository(), admin=user()))
    assert raised.value.status_code == 400
