import importlib


def test_runpod_attempt_migration_extends_current_head_and_catalog_tracks_ids():
    migration = importlib.import_module(
        "backend.persistence.migrations.versions.0013_runpod_attempt_tracking"
    )
    models = importlib.import_module("backend.persistence.models")

    assert migration.revision == "0013"
    assert migration.down_revision == "0012"
    assert {"runpod_attempt_id", "runpod_request_id"} <= set(models.jobs.c.keys())
    assert "ix_jobs_runpod_request_id" in {index.name for index in models.jobs.indexes}
