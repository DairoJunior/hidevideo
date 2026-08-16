"""Add subscription state and transactional usage accounting.

Revision ID: 0006
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from backend.persistence.models import SCHEMA

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "billing_plans",
        sa.Column("slug", sa.String(32), primary_key=True),
        sa.Column("display_name", sa.String(80), nullable=False),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="BRL"),
        sa.Column("video_limit", sa.Integer()),
        sa.Column("image_limit", sa.Integer()),
        sa.Column("features", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("hubla_product_id", sa.Text(), unique=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("price_cents >= 0", name="ck_billing_plans_price"),
        sa.CheckConstraint("video_limit is null or video_limit >= 0", name="ck_billing_plans_video_limit"),
        sa.CheckConstraint("image_limit is null or image_limit >= 0", name="ck_billing_plans_image_limit"),
        schema=SCHEMA,
    )
    op.create_table(
        "subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_slug", sa.String(32), sa.ForeignKey(f"{SCHEMA}.billing_plans.slug"), nullable=False),
        sa.Column("provider", sa.String(24), nullable=False, server_default="hubla"),
        sa.Column("external_subscription_id", sa.Text(), nullable=False),
        sa.Column("external_customer_id", sa.Text()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("provider", "external_subscription_id", name="uq_subscriptions_provider_external"),
        sa.CheckConstraint("status in ('incomplete','active','cancelled','inactive')", name="ck_subscriptions_status"),
        sa.CheckConstraint("current_period_end > current_period_start", name="ck_subscriptions_period"),
        schema=SCHEMA,
    )
    op.create_index("ix_subscriptions_user_status_period", "subscriptions", ["user_id", "status", "current_period_end"], schema=SCHEMA)
    op.create_table(
        "billing_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("provider", sa.String(24), nullable=False, server_default="hubla"),
        sa.Column("provider_event_id", sa.Text(), nullable=False),
        sa.Column("event_type", sa.String(96), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        sa.Column("state", sa.String(16), nullable=False, server_default="received"),
        sa.Column("error_summary", sa.Text()),
        sa.UniqueConstraint("provider", "provider_event_id", name="uq_billing_events_provider_event"),
        sa.CheckConstraint("state in ('received','processed','ignored','failed')", name="ck_billing_events_state"),
        schema=SCHEMA,
    )
    op.create_table(
        "usage_periods",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_slug", sa.String(32), sa.ForeignKey(f"{SCHEMA}.billing_plans.slug"), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("video_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("image_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("user_id", "period_start", "period_end", name="uq_usage_periods_user_period"),
        sa.CheckConstraint("period_end > period_start", name="ck_usage_periods_period"),
        sa.CheckConstraint("video_used >= 0 and image_used >= 0", name="ck_usage_periods_nonnegative"),
        schema=SCHEMA,
    )
    op.create_index("ix_usage_periods_user_period", "usage_periods", ["user_id", "period_end"], schema=SCHEMA)
    op.create_table(
        "usage_ledger",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("period_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.usage_periods.id", ondelete="CASCADE"), nullable=False),
        sa.Column("upload_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.uploads.id", ondelete="SET NULL")),
        sa.Column("media_kind", sa.String(16), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_usage_ledger_user_idempotency"),
        sa.CheckConstraint("media_kind in ('video','image')", name="ck_usage_ledger_media_kind"),
        sa.CheckConstraint("delta > 0", name="ck_usage_ledger_delta"),
        schema=SCHEMA,
    )
    op.create_table(
        "billing_overrides",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_slug", sa.String(32), sa.ForeignKey(f"{SCHEMA}.billing_plans.slug"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.users.id"), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("expires_at > starts_at", name="ck_billing_overrides_period"),
        schema=SCHEMA,
    )
    op.create_index("ix_billing_overrides_user_expiry", "billing_overrides", ["user_id", "expires_at"], schema=SCHEMA)


def downgrade():
    op.drop_table("billing_overrides", schema=SCHEMA)
    op.drop_table("usage_ledger", schema=SCHEMA)
    op.drop_table("usage_periods", schema=SCHEMA)
    op.drop_table("billing_events", schema=SCHEMA)
    op.drop_table("subscriptions", schema=SCHEMA)
    op.drop_table("billing_plans", schema=SCHEMA)
