import importlib


def test_worker_capability_migration_is_head_and_models_allow_audio():
    migration = importlib.import_module(
        "backend.persistence.migrations.versions.0010_worker_capabilities"
    )
    from backend.persistence.models import jobs, uploads

    assert migration.revision == "0010"
    assert migration.down_revision == "0009"
    assert "claimed_worker_class" in jobs.c
    upload_constraints = " ".join(
        str(constraint.sqltext) for constraint in uploads.constraints
        if getattr(constraint, "sqltext", None) is not None
    )
    assert "'audio'" in upload_constraints
