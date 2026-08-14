"""Create the private persistence schema.

Revision ID: 0001
"""

from alembic import op
from sqlalchemy import text

from backend.persistence.migrations.baseline_0001 import SCHEMA, metadata

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    bind.execute(text(f'create schema if not exists "{SCHEMA}"'))
    metadata.create_all(bind=bind, checkfirst=False)
    bind.execute(text(f'revoke all on schema "{SCHEMA}" from public'))
    for role in ("anon", "authenticated"):
        bind.execute(text(f"""
            do $$
            begin
                if exists (select 1 from pg_roles where rolname = '{role}') then
                    revoke all on schema "{SCHEMA}" from "{role}";
                    revoke all on all tables in schema "{SCHEMA}" from "{role}";
                end if;
            end
            $$
        """))


def downgrade():
    bind = op.get_bind()
    metadata.drop_all(bind=bind, checkfirst=False)
    bind.execute(text(f'drop schema if exists "{SCHEMA}"'))
