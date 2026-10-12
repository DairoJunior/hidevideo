import importlib
import importlib.util
from io import StringIO

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import CheckConstraint, Column, MetaData, String, Table, create_engine
from sqlalchemy.exc import IntegrityError

from backend.persistence.models import worker_model_inventory


def accepts_state(expression, state):
    engine = create_engine("sqlite://")
    table = Table("inventory", MetaData(), Column("state", String), CheckConstraint(expression))
    table.create(engine)
    try:
        with engine.begin() as connection:
            connection.execute(table.insert().values(state=state))
    except IntegrityError:
        return False
    return True


@pytest.mark.parametrize("state", [
    "starting", "syncing", "verifying", "warming", "ready", "degraded", "blocked",
    "missing", "incompatible", "disabled", "optional",
])
def test_inventory_schema_accepts_lifecycle_and_catalog_states(state):
    constraint = next(item for item in worker_model_inventory.constraints
                      if item.name == "ck_worker_model_inventory_state")
    assert accepts_state(str(constraint.sqltext), state)
    assert not accepts_state(str(constraint.sqltext), "invented")


def test_forward_migration_extends_inventory_check_from_current_head():
    name = "backend.persistence.migrations.versions.0012_model_capability_states"
    assert importlib.util.find_spec(name) is not None, "catalog inventory migration is missing"
    migration = importlib.import_module(name)
    assert migration.revision == "0012"
    assert migration.down_revision == "0011"
    assert "worker_class" in worker_model_inventory.c
    output = StringIO()
    context = MigrationContext.configure(dialect_name="postgresql", opts={
        "as_sql": True, "output_buffer": output,
    })
    with Operations.context(context):
        migration.upgrade()
    sql = output.getvalue()
    assert "DROP CONSTRAINT ck_worker_model_inventory_state" in sql
    expression = sql.split("CHECK (", 1)[1].rsplit(");", 1)[0]
    for state in ("ready", "blocked", "missing", "incompatible", "disabled", "optional"):
        assert accepts_state(expression, state)
    assert not accepts_state(expression, "invented")


def test_migration_downgrade_preserves_nonready_rows_as_blocked():
    name = "backend.persistence.migrations.versions.0012_model_capability_states"
    assert importlib.util.find_spec(name) is not None, "catalog inventory migration is missing"
    migration = importlib.import_module(name)
    output = StringIO()
    context = MigrationContext.configure(dialect_name="postgresql", opts={
        "as_sql": True, "output_buffer": output,
    })
    with Operations.context(context):
        migration.downgrade()
    statements = output.getvalue().split(";")
    updates = [sql.strip() for sql in statements if sql.strip().startswith("UPDATE")]
    assert len(updates) == 1
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS hidevideo")
        connection.exec_driver_sql("CREATE TABLE hidevideo.worker_model_inventory (state TEXT)")
        for state in ("missing", "disabled", "incompatible", "optional", "ready"):
            connection.exec_driver_sql("INSERT INTO hidevideo.worker_model_inventory VALUES (?)", (state,))
        connection.exec_driver_sql(updates[0])
        states = connection.exec_driver_sql("SELECT state FROM hidevideo.worker_model_inventory").scalars().all()
    assert states == ["blocked", "blocked", "blocked", "blocked", "ready"]
    expression = output.getvalue().split("CHECK (", 1)[1].rsplit(");", 1)[0]
    assert all(accepts_state(expression, state) for state in states)
    assert not accepts_state(expression, "missing")
