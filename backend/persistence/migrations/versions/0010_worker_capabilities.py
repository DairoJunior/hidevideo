"""Add audio uploads and worker-class claim diagnostics.

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None
SCHEMA = "hidevideo"


def upgrade():
    op.drop_constraint("ck_uploads_kind", "uploads", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_uploads_kind",
        "uploads",
        "kind in ('video', 'audio', 'image', 'face_reference')",
        schema=SCHEMA,
    )
    op.add_column(
        "jobs",
        sa.Column("claimed_worker_class", sa.String(length=32), nullable=True),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_jobs_claimed_worker_class",
        "jobs",
        ["claimed_worker_class"],
        schema=SCHEMA,
    )


def downgrade():
    op.drop_index("ix_jobs_claimed_worker_class", table_name="jobs", schema=SCHEMA)
    op.drop_column("jobs", "claimed_worker_class", schema=SCHEMA)
    op.execute("UPDATE hidevideo.uploads SET kind = 'video' WHERE kind = 'audio'")
    op.drop_constraint("ck_uploads_kind", "uploads", schema=SCHEMA, type_="check")
    op.create_check_constraint(
        "ck_uploads_kind",
        "uploads",
        "kind in ('video', 'image', 'face_reference')",
        schema=SCHEMA,
    )
