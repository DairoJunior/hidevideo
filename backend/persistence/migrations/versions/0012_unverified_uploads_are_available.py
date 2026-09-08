"""An assembled upload is available, whether or not a worker has opened it.

Revision ID: 0012
Revises: 0011

``uploads`` carries two state columns and they had drifted into describing the
same thing badly. ``state`` is the storage question — are the bytes there and
may they be read — and ``multipart_state`` is the verdict question — has
anything opened the file. Completing a multipart upload set the second and
left the first at ``missing``, which was simply false: the object is in the
bucket at that point, assembled and size-checked.

The falsehood was load-bearing in two ways that had nothing to do with
validation. ``ReserveMultipart`` counts ``missing`` rows against a user's
three-upload limit and sums their ``expected_size`` against the global storage
cap; and none of the retention sweeps in ``backend/storage/upload_repository``
match ``(state='missing', multipart_state='uploaded_unverified')`` — the
incomplete sweeps want ``multipart_state`` null or still in flight, and the
unreferenced sweep wants ``state='available'``. So an upload whose verdict
never arrived held a quota slot permanently, with nothing in the system able
to reclaim it. Three of those and the account could not upload again, ever.

That is not hypothetical: it is what happened when the validate worker pool
turned out not to exist, and it is what this backfills.

Data only — no schema change. The predicate is the shape the code used to
write and no longer does, so this cannot touch a row created after the
accompanying change to ``MarkUploadedUnverified``. Restricted to rows that
actually completed: ``upload_completed_at`` is set in the same statement that
recorded the assembled size, and ``object_key`` names the object, so together
they say the bytes are really there.
"""

from alembic import op

from backend.persistence.models import SCHEMA

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_PREDICATE = f"""
     where multipart_state = 'uploaded_unverified'
       and upload_completed_at is not null
       and coalesce(object_key, '') <> ''
"""


def upgrade() -> None:
    op.execute(
        f"""
        update {SCHEMA}.uploads
           set state = 'available', updated_at = now()
        {_PREDICATE}
           and state = 'missing'
        """
    )


def downgrade() -> None:
    # Only the rows this migration could have moved: an upload that has since
    # earned a verdict is 'available' for a different reason and must keep it.
    op.execute(
        f"""
        update {SCHEMA}.uploads
           set state = 'missing', updated_at = now()
        {_PREDICATE}
           and state = 'available'
        """
    )
