"""Retain bounded model capability states in worker inventory.

Revision ID: 0012
Revises: 0011
"""

from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None
SCHEMA = "hidevideo"


def upgrade():
    op.add_column("worker_model_inventory", sa.Column("worker_class", sa.String(32)), schema=SCHEMA)
    op.drop_constraint("ck_worker_model_inventory_state", "worker_model_inventory", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_worker_model_inventory_state", "worker_model_inventory",
        "state in ('starting','syncing','verifying','warming','ready','degraded','blocked',"
        "'missing','incompatible','disabled','optional')",
        schema=SCHEMA,
    )


def downgrade():
    op.execute(
        "UPDATE hidevideo.worker_model_inventory SET state = 'blocked' "
        "WHERE state in ('missing','incompatible','disabled','optional')"
    )
    op.drop_constraint("ck_worker_model_inventory_state", "worker_model_inventory", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_worker_model_inventory_state", "worker_model_inventory",
        "state in ('starting','syncing','verifying','warming','ready','degraded','blocked')",
        schema=SCHEMA,
    )
    op.drop_column("worker_model_inventory", "worker_class", schema=SCHEMA)
