"""Immutable model release registry and worker inventory.

Revision ID: 0008
Revises: 0007
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None
SCHEMA = "hidevideo"


def upgrade():
    op.create_table(
        "model_releases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("release", sa.String(64), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="candidate"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("artifact_count", sa.Integer(), nullable=False),
        sa.Column("total_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="SET NULL")),
        sa.Column("promoted_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("status in ('candidate','approved','retired','rejected')", name="ck_model_releases_status"),
        sa.CheckConstraint("artifact_count > 0 and total_size_bytes > 0", name="ck_model_releases_sizes"),
        schema=SCHEMA,
    )
    op.create_index("uq_model_releases_one_active", "model_releases", ["active"], unique=True, schema=SCHEMA, postgresql_where=sa.text("active = true"))
    op.create_table(
        "model_artifacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("release_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.model_releases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_key", sa.String(96), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("r2_key", sa.Text(), nullable=False, unique=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("destination", sa.Text(), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("modules", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("runtime_constraint", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("model_key", "version", name="uq_model_artifact_key_version"),
        sa.CheckConstraint("size_bytes > 0", name="ck_model_artifacts_size"),
        schema=SCHEMA,
    )
    op.create_index("ix_model_artifacts_release", "model_artifacts", ["release_id"], schema=SCHEMA)
    op.create_table(
        "worker_model_inventory",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column("release_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.model_releases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_key", sa.String(96), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("observed_sha256", sa.String(64)),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("message", sa.String(500), nullable=False, server_default=""),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("last_heartbeat", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("worker_id", "model_key", name="uq_worker_model_inventory"),
        sa.CheckConstraint("state in ('starting','syncing','verifying','warming','ready','degraded','blocked')", name="ck_worker_model_inventory_state"),
        schema=SCHEMA,
    )
    op.create_index("ix_worker_model_inventory_release_state", "worker_model_inventory", ["release_id", "state"], schema=SCHEMA)
    op.create_table(
        "model_update_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("release_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.model_releases.id", ondelete="SET NULL")),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="SET NULL")),
        sa.Column("worker_id", sa.String(128)),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema=SCHEMA,
    )
    op.create_index("ix_model_update_events_release_created", "model_update_events", ["release_id", "created_at"], schema=SCHEMA)


def downgrade():
    op.drop_table("model_update_events", schema=SCHEMA)
    op.drop_table("worker_model_inventory", schema=SCHEMA)
    op.drop_table("model_artifacts", schema=SCHEMA)
    op.drop_table("model_releases", schema=SCHEMA)
