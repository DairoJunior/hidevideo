"""Catalog shared artifacts and bounded worker leases.

Revision ID: 0003
"""

from alembic import op
import sqlalchemy as sa

from backend.persistence.models import SCHEMA

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("uploads", sa.Column("object_key", sa.Text()), schema=SCHEMA)
    op.add_column("uploads", sa.Column("storage_backend", sa.String(length=16)), schema=SCHEMA)
    op.create_unique_constraint("uq_uploads_object_key", "uploads", ["object_key"], schema=SCHEMA)

    op.add_column(
        "jobs", sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        schema=SCHEMA,
    )
    op.add_column(
        "jobs", sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_jobs_attempt_count", "jobs",
        "attempt_count >= 0 and attempt_count <= max_attempts", schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_jobs_max_attempts", "jobs", "max_attempts between 1 and 10", schema=SCHEMA,
    )
    op.create_index(
        "ix_jobs_expired_lease", "jobs", ["lease_expires_at"], schema=SCHEMA,
        postgresql_where=sa.text("state = 'processing' and lease_expires_at is not null"),
    )

    op.add_column("job_results", sa.Column("object_key", sa.Text()), schema=SCHEMA)
    op.add_column("job_results", sa.Column("storage_backend", sa.String(length=16)), schema=SCHEMA)
    op.create_unique_constraint("uq_job_results_object_key", "job_results", ["object_key"], schema=SCHEMA)


def downgrade():
    op.drop_constraint("uq_job_results_object_key", "job_results", schema=SCHEMA)
    op.drop_column("job_results", "storage_backend", schema=SCHEMA)
    op.drop_column("job_results", "object_key", schema=SCHEMA)

    op.drop_index("ix_jobs_expired_lease", table_name="jobs", schema=SCHEMA)
    op.drop_constraint("ck_jobs_max_attempts", "jobs", schema=SCHEMA)
    op.drop_constraint("ck_jobs_attempt_count", "jobs", schema=SCHEMA)
    op.drop_column("jobs", "max_attempts", schema=SCHEMA)
    op.drop_column("jobs", "attempt_count", schema=SCHEMA)

    op.drop_constraint("uq_uploads_object_key", "uploads", schema=SCHEMA)
    op.drop_column("uploads", "storage_backend", schema=SCHEMA)
    op.drop_column("uploads", "object_key", schema=SCHEMA)
