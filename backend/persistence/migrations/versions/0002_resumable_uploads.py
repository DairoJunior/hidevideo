"""Add durable resumable upload offsets.

Revision ID: 0002
"""

from alembic import op
import sqlalchemy as sa

from backend.persistence.models import SCHEMA

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("uploads", sa.Column("expected_size", sa.BigInteger()), schema=SCHEMA)
    op.add_column("uploads", sa.Column("received_size", sa.BigInteger(), nullable=False, server_default="0"), schema=SCHEMA)
    op.add_column("uploads", sa.Column("upload_completed_at", sa.DateTime(timezone=True)), schema=SCHEMA)
    op.create_check_constraint("ck_uploads_expected_size", "uploads", "expected_size is null or expected_size between 0 and 524288000", schema=SCHEMA)
    op.create_check_constraint("ck_uploads_received_size", "uploads", "received_size >= 0", schema=SCHEMA)


def downgrade():
    op.drop_constraint("ck_uploads_received_size", "uploads", schema=SCHEMA)
    op.drop_constraint("ck_uploads_expected_size", "uploads", schema=SCHEMA)
    op.drop_column("uploads", "upload_completed_at", schema=SCHEMA)
    op.drop_column("uploads", "received_size", schema=SCHEMA)
    op.drop_column("uploads", "expected_size", schema=SCHEMA)
