"""Add replay-resistant desktop pairing state.

Revision ID: 0005
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from backend.persistence.models import SCHEMA

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "desktop_authorizations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("pkce_challenge", sa.String(length=128), nullable=False),
        sa.Column("public_key", sa.String(length=128), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("callback_uri", sa.Text(), nullable=False),
        sa.Column("client_name", sa.String(length=128), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("state in ('pending','consumed','expired')", name="ck_desktop_authorizations_state"),
        schema=SCHEMA,
    )
    op.create_index("ix_desktop_authorizations_expiry", "desktop_authorizations", ["expires_at"], schema=SCHEMA)
    op.create_index("ix_desktop_authorizations_user", "desktop_authorizations", ["user_id"], schema=SCHEMA)

    op.create_table(
        "desktop_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("public_key", sa.String(length=128), nullable=False),
        sa.Column("client_name", sa.String(length=128), nullable=False),
        sa.Column("refresh_token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("refresh_history", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("refresh_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("state", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_reason", sa.Text()),
        sa.CheckConstraint("state in ('active','revoked','expired')", name="ck_desktop_sessions_state"),
        schema=SCHEMA,
    )
    op.create_index("ix_desktop_sessions_family", "desktop_sessions", ["family_id"], schema=SCHEMA)
    op.create_index("ix_desktop_sessions_user", "desktop_sessions", ["user_id"], schema=SCHEMA)
    op.create_index("ix_desktop_sessions_expiry", "desktop_sessions", ["expires_at"], schema=SCHEMA)


def downgrade():
    op.drop_table("desktop_sessions", schema=SCHEMA)
    op.drop_table("desktop_authorizations", schema=SCHEMA)
