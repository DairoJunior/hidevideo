package jobs

import (
	"context"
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
