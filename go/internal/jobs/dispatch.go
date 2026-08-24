package jobs

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// MarkDispatched records that a job is now with the worker platform.
//
// pending -> queued, guarded in the WHERE clause: a job that has already been
// picked up (a worker's first callback moves it to processing) must not be
// dragged backwards by a dispatch response that arrived late.
//
// taskID may be empty. The platform's HTTP response shape is not part of its
// documented contract, and an accepted task with no id is still accepted — the
// reconciler sweeps on dispatched_at, which is always set.
func (s *Store) MarkDispatched(ctx context.Context, jobID, taskID string) (bool, error) {
	now := s.now()
	tag, err := s.pool.Exec(ctx, `
		update hidevideo.jobs
		   set state = 'queued',
		       external_task_id = $2,
		       dispatched_at = $3,
		       updated_at = $3
		 where id = $1 and state = 'pending'`, jobID, nullable(taskID), now)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

// MarkDispatchFailed fails a job the platform would not accept.
//
// The alternative — leaving it pending — is worse in a deployment whose only
// worker is the task queue: nothing would ever claim it, and it would sit
// consuming the account's quota with no sign of trouble. A visible failure the
// user can retry is the honest outcome.
//
// This becomes the reconciler's job once that exists, at which point an
// undispatched job can be retried on a timer instead of failed outright.
func (s *Store) MarkDispatchFailed(ctx context.Context, jobID, reason string) error {
	now := s.now()
	if len(reason) > 4000 {
		reason = reason[:4000]
	}
	return s.inTx(ctx, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `
			update hidevideo.jobs
			   set state = 'failed',
			       error_summary = $2,
			       completed_at = $3,
			       updated_at = $3
			 where id = $1 and state = 'pending'`, jobID, reason, now)
		if err != nil {
			return err
		}
		if tag.RowsAffected() != 1 {
			// Something else moved it first; leave that alone.
			return nil
		}
		return appendEvent(ctx, tx, jobID, "failed", 0, now)
	})
}
