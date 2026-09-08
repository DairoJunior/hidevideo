"""Dispatch bookkeeping for the Beam task queue.

Revision ID: 0010
Revises: 0009

Additive and deliberately tolerant of the strangler window. The FastAPI app
still creates jobs and knows nothing about a pool or a dispatch, so ``pool``
has to stay nullable and ``queued`` has to be a state both stacks accept
before either one starts writing it. Tightening ``pool`` to NOT NULL belongs
in a later migration, once the Python enqueue path is gone.
"""

from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None
SCHEMA = "hidevideo"

# Mirrors POOL_MODULES in engine/beam_app.py. Duplicated rather than imported:
# a migration must keep producing the same SQL forever, and importing a value
# that later changes would silently rewrite history.
POOL_BY_MODULE = {
    "cpu": ("hide_video_2", "hide_image_1", "hide_image_2", "compress"),
    "cuda": ("hide_video_1", "hide_video_3", "hide_video_5"),
    "whisper": ("hide_video_4",),
}

# 'queued' sits between pending and processing: the job has been handed to
# Beam and is waiting for a container. There is no lease — Beam owns worker
# liveness — so the reconciler watches dispatched_at instead.
#
# 'blocked' is 0009's, from HV5's content screening. It has to be repeated here
# because this migration rewrites the whole check constraint: listing only the
# states this change introduces would silently drop the one before it, and the
# first blocked job written afterwards would fail its insert.
JOB_STATES = (
    "pending", "queued", "processing", "completed",
    "failed", "blocked", "interrupted", "expired", "cancelled",
)


def _state_constraint(states):
    return "state in (" + ", ".join(f"'{state}'" for state in states) + ")"


def upgrade():
    op.add_column("jobs", sa.Column("external_task_id", sa.Text()), schema=SCHEMA)
    op.add_column("jobs", sa.Column("dispatched_at", sa.DateTime(timezone=True)), schema=SCHEMA)
    op.add_column("jobs", sa.Column("pool", sa.Text()), schema=SCHEMA)

    # Backfill before the constraint, so an existing row with a module this
    # build does not know about is left null rather than failing the migration.
    for pool, modules in POOL_BY_MODULE.items():
        op.execute(
            sa.text(
                f"update {SCHEMA}.jobs set pool = :pool "
                f"where pool is null and module_id in :modules"
            ).bindparams(sa.bindparam("modules", value=modules, expanding=True), pool=pool)
        )

    op.create_check_constraint(
        "ck_jobs_pool", "jobs",
        "pool is null or pool in ('cpu', 'cuda', 'whisper')",
        schema=SCHEMA,
    )

    # A check constraint cannot be altered in place.
    op.drop_constraint("ck_jobs_state", "jobs", schema=SCHEMA)
    op.create_check_constraint(
        "ck_jobs_state", "jobs", _state_constraint(JOB_STATES), schema=SCHEMA
    )

    # The reconciler's sweep: jobs handed to Beam that have not reported back.
    # Partial, because only non-terminal rows are ever swept and they are a
    # small fraction of the table.
    op.create_index(
        "ix_jobs_dispatch_watchdog", "jobs", ["dispatched_at"], schema=SCHEMA,
        postgresql_where=sa.text("state in ('queued', 'processing')"),
    )


def downgrade():
    op.drop_index("ix_jobs_dispatch_watchdog", "jobs", schema=SCHEMA)

    # Nothing may be left in a state the older constraint forbids.
    op.execute(f"update {SCHEMA}.jobs set state = 'pending' where state = 'queued'")
    op.drop_constraint("ck_jobs_state", "jobs", schema=SCHEMA)
    op.create_check_constraint(
        "ck_jobs_state", "jobs",
        _state_constraint(tuple(state for state in JOB_STATES if state != "queued")),
        schema=SCHEMA,
    )

    op.drop_constraint("ck_jobs_pool", "jobs", schema=SCHEMA)
    op.drop_column("jobs", "pool", schema=SCHEMA)
    op.drop_column("jobs", "dispatched_at", schema=SCHEMA)
    op.drop_column("jobs", "external_task_id", schema=SCHEMA)
