"""Persist multiple downloadable artifacts for one processing job.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None
SCHEMA = "hidevideo"


def upgrade():
    op.create_table(
        "job_artifacts",
        sa.Column(
            "job_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("artifact_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("relative_path", sa.Text(), nullable=True),
        sa.Column("object_key", sa.Text(), nullable=True, unique=True),
        sa.Column("storage_backend", sa.String(length=16), nullable=True),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False, server_default="available"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("job_id", "artifact_id", name="pk_job_artifacts"),
        sa.CheckConstraint(
            "state in ('available','expired','deleted','missing')",
            name="ck_job_artifacts_state",
        ),
        sa.CheckConstraint("byte_size >= 0", name="ck_job_artifacts_byte_size"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_job_artifacts_expiry",
        "job_artifacts",
        ["expires_at"],
        schema=SCHEMA,
        postgresql_where=sa.text("state = 'available' and expires_at is not null"),
    )


def downgrade():
    op.drop_index("ix_job_artifacts_expiry", table_name="job_artifacts", schema=SCHEMA)
    op.drop_table("job_artifacts", schema=SCHEMA)
