import uuid

import pytest

from backend.models.artifact_repository import bounded_worker_message, validate_worker_state
from backend.persistence.models import (
    model_artifacts,
    model_releases,
    model_update_events,
    worker_model_inventory,
)


def test_model_registry_metadata_enforces_release_and_worker_identity():
    assert model_releases.schema == "hidevideo"
    assert model_artifacts.c.release_id.foreign_keys
    assert worker_model_inventory.c.worker_id.nullable is False
    assert worker_model_inventory.c.model_key.nullable is False
    assert model_update_events.c.event_type.nullable is False
    constraint_names = {item.name for item in model_artifacts.constraints if item.name}
    assert "uq_model_artifact_key_version" in constraint_names


@pytest.mark.parametrize("state", ["starting", "syncing", "verifying", "warming", "ready", "degraded", "blocked"])
def test_worker_state_accepts_only_public_lifecycle_states(state):
    assert validate_worker_state(state) == state


def test_worker_state_and_message_are_bounded():
    with pytest.raises(ValueError, match="invalid_worker_state"):
        validate_worker_state("executing-secret-command")
    assert bounded_worker_message("x" * 600) == "x" * 500
