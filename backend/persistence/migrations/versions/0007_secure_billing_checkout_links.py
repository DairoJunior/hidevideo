"""Secure checkout correlation and monotonic provider versions.

Revision ID: 0007
Revises: 0006
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None
SCHEMA = "hidevideo"


def upgrade():
    op.add_column(
        "subscriptions",
        sa.Column("provider_version", sa.Integer(), nullable=False, server_default="0"),
        schema=SCHEMA,
    )
    op.create_table(
        "billing_checkout_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "plan_slug",
            sa.String(32),
            sa.ForeignKey(f"{SCHEMA}.billing_plans.slug"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("token_hash", name="uq_billing_checkout_links_token_hash"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_billing_checkout_links_user_expiry",
        "billing_checkout_links",
        ["user_id", "expires_at"],
        schema=SCHEMA,
    )


def downgrade():
    op.drop_table("billing_checkout_links", schema=SCHEMA)
    op.drop_column("subscriptions", "provider_version", schema=SCHEMA)
