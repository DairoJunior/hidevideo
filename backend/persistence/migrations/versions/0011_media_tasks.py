"""Media tasks: the short ffmpeg/embedding work that is not a pipeline run.

Revision ID: 0011
Revises: 0010

Three surfaces stayed on FastAPI because they do compute inside the request
that asks for them: ``/api/compress/{video_id}``, the ``?resolution=WxH``
carve-out of ``/api/export/{job_id}``, and ``/api/upload-reference-face``.
None of them can move to a control plane that dispatches rather than
processes, so they become tasks with their own row, dispatched to the same
Beam queues the pipeline uses and polled by the client.

Deliberately its own table rather than more columns on ``jobs``. A job is a
module run against an upload, with progress, a config that carries a schema
version, and a result artifact the export routes serve; a media task has none
of that, and widening ``jobs`` would mean loosening every constraint that
makes a job a job — starting with ``config ? 'schema_version'`` and the
not-null ``upload_id`` a rescale does not have.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from backend.persistence.models import SCHEMA

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

# The states a media task is ever written in. There is no 'processing': a
# worker reports a verdict once and never reports progress, so a state nothing
# would write would only be a state something has to handle.
TASK_STATES = ("pending", "queued", "completed", "failed")

TASK_KINDS = ("compress", "rescale", "reference_face")


def upgrade():
    op.create_table(
        "media_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("pool", sa.String(length=16), nullable=False),
        # Exactly one subject, enforced below. compress and reference_face act
        # on an upload; rescale acts on a finished job's result.
        sa.Column(
            "upload_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.uploads.id", ondelete="CASCADE"),
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.jobs.id", ondelete="CASCADE"),
        ),
        sa.Column("params", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("result", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("error_summary", sa.Text()),
        sa.Column("external_task_id", sa.Text()),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        # What makes a repeat request the same request. The service builds it
        # from the kind and the subject, so asking twice for the same rescale
        # returns the task already running instead of paying for it twice.
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("dispatched_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "state in (" + ", ".join(f"'{state}'" for state in TASK_STATES) + ")",
            name="ck_media_tasks_state",
        ),
        sa.CheckConstraint(
            "kind in (" + ", ".join(f"'{kind}'" for kind in TASK_KINDS) + ")",
            name="ck_media_tasks_kind",
        ),
        sa.CheckConstraint("pool in ('cpu', 'cuda', 'whisper')", name="ck_media_tasks_pool"),
        # A task with neither subject has nothing to act on; one with both is
        # ambiguous about which object the worker should read.
        sa.CheckConstraint(
            "(upload_id is not null) <> (job_id is not null)",
            name="ck_media_tasks_one_subject",
        ),
        sa.CheckConstraint("attempts >= 0 and attempts <= 10", name="ck_media_tasks_attempts"),
        schema=SCHEMA,
    )

    # Partial on purpose: a failed task must not block a retry of the same
    # request, and a completed one must still be found by a repeat ask so the
    # answer comes back without another container.
    op.create_index(
        "uq_media_tasks_dedupe",
        "media_tasks",
        ["owner_id", "dedupe_key"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("state <> 'failed'"),
    )
    op.create_index("ix_media_tasks_owner", "media_tasks", ["owner_id", "created_at"], schema=SCHEMA)
    # The reconciler's sweep: a task handed to Beam whose verdict never came
    # back looks exactly like a job whose callback was lost.
    op.create_index(
        "ix_media_tasks_watchdog",
        "media_tasks",
        ["updated_at"],
        schema=SCHEMA,
        postgresql_where=sa.text("state in ('pending', 'queued')"),
    )


def downgrade():
    op.drop_table("media_tasks", schema=SCHEMA)
