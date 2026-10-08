import importlib
from unittest.mock import patch

import sqlalchemy as sa


def test_job_artifact_migration_contract():
    migration = importlib.import_module(
        "backend.persistence.migrations.versions.0011_job_artifacts"
    )
    assert migration.revision == "0011"
    assert migration.down_revision == "0010"

    with patch.object(migration.op, "create_table") as create_table, patch.object(
        migration.op, "create_index"
    ) as create_index:
        migration.upgrade()

    args = create_table.call_args.args
    assert args[0] == "job_artifacts"
    columns = {value.name: value for value in args[1:] if isinstance(value, sa.Column)}
    constraints = [value for value in args[1:] if isinstance(value, sa.Constraint)]
    assert next(iter(columns["job_id"].foreign_keys)).ondelete == "CASCADE"
    primary = next(value for value in constraints if isinstance(value, sa.PrimaryKeyConstraint))
    assert list(primary._pending_colargs) == ["job_id", "artifact_id"]
    assert columns["object_key"].unique
    state = next(value for value in constraints if value.name == "ck_job_artifacts_state")
    assert all(name in str(state.sqltext) for name in ("available", "expired", "deleted", "missing"))
    assert any(call.args[0] == "ix_job_artifacts_expiry" for call in create_index.call_args_list)


def test_job_artifact_model_uses_composite_primary_key_and_closed_state():
    from backend.persistence.models import job_artifacts

    assert [column.name for column in job_artifacts.primary_key.columns] == ["job_id", "artifact_id"]
    assert job_artifacts.c.object_key.unique
    constraints = {constraint.name: str(constraint.sqltext) for constraint in job_artifacts.constraints if constraint.name}
    assert "ck_job_artifacts_state" in constraints
    assert all(state in constraints["ck_job_artifacts_state"] for state in ("available", "expired", "deleted", "missing"))
    assert "ix_job_artifacts_expiry" in {index.name for index in job_artifacts.indexes}
