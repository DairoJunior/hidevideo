"""Track authenticated RunPod attempts and provider request ids.

Revision ID: 0013
Revises: 0012
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None
SCHEMA = "hidevideo"


def upgrade():
    op.add_column(
        "jobs", sa.Column("runpod_attempt_id", postgresql.UUID(as_uuid=True)),
        schema=SCHEMA,
    )
    op.add_column("jobs", sa.Column("runpod_request_id", sa.Text()), schema=SCHEMA)
    op.create_index(
        "ix_jobs_runpod_request_id", "jobs", ["runpod_request_id"],
        schema=SCHEMA,
    )


def downgrade():
    op.drop_index("ix_jobs_runpod_request_id", table_name="jobs", schema=SCHEMA)
    op.drop_column("jobs", "runpod_request_id", schema=SCHEMA)
    op.drop_column("jobs", "runpod_attempt_id", schema=SCHEMA)
