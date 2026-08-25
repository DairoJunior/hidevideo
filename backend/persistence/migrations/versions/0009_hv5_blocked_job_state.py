"""Allow policy-blocked jobs to persist as a terminal state.

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None
SCHEMA = "hidevideo"

_WITH_BLOCKED = (
    "state in ('pending','processing','completed','failed','blocked',"
    "'interrupted','expired','cancelled')"
)
_WITHOUT_BLOCKED = (
    "state in ('pending','processing','completed','failed',"
    "'interrupted','expired','cancelled')"
)


def upgrade():
    op.drop_constraint(
        "ck_jobs_state", "jobs", schema=SCHEMA, type_="check"
    )
    op.create_check_constraint(
        "ck_jobs_state", "jobs", _WITH_BLOCKED, schema=SCHEMA
    )


def downgrade():
    op.execute(
        "UPDATE hidevideo.jobs SET state = 'failed', "
        "error_summary = COALESCE(error_summary, 'content_policy_blocked') "
        "WHERE state = 'blocked'"
    )
    op.drop_constraint(
        "ck_jobs_state", "jobs", schema=SCHEMA, type_="check"
    )
    op.create_check_constraint(
        "ck_jobs_state", "jobs", _WITHOUT_BLOCKED, schema=SCHEMA
    )
