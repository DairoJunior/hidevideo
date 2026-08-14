"""Add direct R2 multipart upload lifecycle.

Revision ID: 0004
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from backend.persistence.models import SCHEMA

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("uploads", sa.Column("idempotency_key", sa.String(length=128)), schema=SCHEMA)
    op.add_column("uploads", sa.Column("multipart_upload_id", sa.Text()), schema=SCHEMA)
    op.add_column("uploads", sa.Column("multipart_state", sa.String(length=24)), schema=SCHEMA)
    op.add_column(
        "uploads",
        sa.Column(
            "multipart_parts",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        schema=SCHEMA,
    )
    op.add_column("uploads", sa.Column("validation_error", sa.Text()), schema=SCHEMA)
    op.create_unique_constraint(
        "uq_uploads_owner_idempotency", "uploads", ["owner_id", "idempotency_key"], schema=SCHEMA
    )
    op.create_check_constraint(
        "ck_uploads_multipart_state",
        "uploads",
        "multipart_state is null or multipart_state in "
        "('multipart_pending','multipart_uploading','multipart_completing',"
        "'uploaded_unverified','available','rejected','deleted')",
        schema=SCHEMA,
    )
    op.create_index(
        "ix_uploads_active_multipart_expiry",
        "uploads",
        ["expires_at"],
        schema=SCHEMA,
        postgresql_where=sa.text(
            "multipart_state in ('multipart_pending','multipart_uploading','multipart_completing') "
            "and expires_at is not null"
        ),
    )
    op.drop_constraint("ck_uploads_expected_size", "uploads", schema=SCHEMA)
    op.create_check_constraint(
        "ck_uploads_expected_size",
        "uploads",
        "expected_size is null or expected_size between 0 and 314572800 "
        "or upload_completed_at is not null or state in ('deleted', 'expired')",
        schema=SCHEMA,
    )


def downgrade():
    op.drop_constraint("ck_uploads_expected_size", "uploads", schema=SCHEMA)
    op.create_check_constraint(
        "ck_uploads_expected_size",
        "uploads",
        "expected_size is null or expected_size between 0 and 524288000",
        schema=SCHEMA,
    )
    op.drop_index("ix_uploads_active_multipart_expiry", table_name="uploads", schema=SCHEMA)
    op.drop_constraint("ck_uploads_multipart_state", "uploads", schema=SCHEMA)
    op.drop_constraint("uq_uploads_owner_idempotency", "uploads", schema=SCHEMA)
    op.drop_column("uploads", "validation_error", schema=SCHEMA)
    op.drop_column("uploads", "multipart_parts", schema=SCHEMA)
    op.drop_column("uploads", "multipart_state", schema=SCHEMA)
    op.drop_column("uploads", "multipart_upload_id", schema=SCHEMA)
    op.drop_column("uploads", "idempotency_key", schema=SCHEMA)
