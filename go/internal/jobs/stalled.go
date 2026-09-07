package jobs

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// Stalled is a job the reconciler found waiting on something that is not
// coming: a dispatch that never reached the platform, a container that never
// started, or a worker that stopped reporting.
type Stalled struct {
	JobID     string
	OwnerID   string
	UploadID  string
	ObjectKey string
	Pool      string
	State     string
	Attempt   int
	MaxTries  int
	Config    map[string]any

	// Seen is the row's updated_at when it was read. Every write the
	// reconciler makes is conditional on it, so a job that a worker touched
	// between the scan and the decision is left alone rather than clobbered.
	Seen time.Time
}

// Retriable reports whether another attempt is allowed. The schema constrains
// attempt_count to at most max_attempts, so this is also what stops the bump
// from violating it.
func (s Stalled) Retriable() bool { return s.Attempt < s.MaxTries }

// FindStalled returns jobs whose last update is older than the cutoff for
// their state.
//
// The three cutoffs are separate because the states mean different things: a
// pending job with no dispatched_at never reached the platform, a queued one
// is waiting for a container that should have started in seconds, and a
// processing one has a worker that has gone quiet mid-job.
func (s *Store) FindStalled(ctx context.Context, pendingBefore, queuedBefore, processingBefore time.Time, limit int) ([]Stalled, error) {
	rows, err := s.pool.Query(ctx, `
		select j.id, j.owner_id, j.upload_id, coalesce(u.object_key, ''), coalesce(j.pool, ''),
		       j.state, j.attempt_count, j.max_attempts, j.config, j.updated_at
		  from hidevideo.jobs j
		  join hidevideo.uploads u on u.id = j.upload_id
		 where (j.state = 'pending'    and j.dispatched_at is null and j.updated_at < $1)
		    or (j.state = 'queued'     and j.updated_at < $2)
		    or (j.state = 'processing' and j.updated_at < $3)
		 order by j.updated_at
		 limit $4`, pendingBefore, queuedBefore, processingBefore, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var out []Stalled
	for rows.Next() {
		var (
			job    Stalled
			config []byte
		)
		if err := rows.Scan(&job.JobID, &job.OwnerID, &job.UploadID, &job.ObjectKey,
			&job.Pool, &job.State, &job.Attempt, &job.MaxTries, &config, &job.Seen); err != nil {
			return nil, err
		}
		if err := json.Unmarshal(config, &job.Config); err != nil {
			return nil, err
		}
		out = append(out, job)
	}
	return out, rows.Err()
}

// ErrJobMoved means the row changed between being scanned and being written,
// so the decision made about it no longer applies.
var ErrJobMoved = errors.New("jobs: the job moved while it was being reconciled")

// BeginRetry claims a stalled job for another attempt.
//
// The claim is the attempt bump itself, written back to 'queued' with the
// worker and lease cleared. Conditional on updated_at, so a worker that
// reported progress a moment ago keeps its job: the reconciler is a backstop,
// not an authority on liveness.
func (s *Store) BeginRetry(ctx context.Context, job Stalled) (int, error) {
	attempt := job.Attempt + 1
	now := s.now()

	var applied int
	err := s.inTx(ctx, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `
			update hidevideo.jobs
			   set state = 'queued',
			       attempt_count = $2,
			       worker_id = null,
			       lease_expires_at = null,
			       external_task_id = null,
			       dispatched_at = null,
			       progress_percent = 0,
			       stage = null,
			       updated_at = $3
			 where id = $1 and state = $4 and updated_at = $5`,
			job.JobID, attempt, now, job.State, job.Seen)
		if err != nil {
			return err
		}
		if tag.RowsAffected() != 1 {
			return ErrJobMoved
		}
		applied = attempt
		// Recorded so the job's history shows why it started over.
		return appendEvent(ctx, tx, job.JobID, "queued", 0, now)
	})
	return applied, err
}

// FailStalled gives up on a job, either because it is out of attempts or
// because re-dispatching it failed again.
func (s *Store) FailStalled(ctx context.Context, job Stalled, reason string) error {
	now := s.now()
	if len(reason) > 4000 {
		reason = reason[:4000]
	}
	return s.inTx(ctx, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `
			update hidevideo.jobs
			   set state = 'failed',
			       error_summary = $2,
			       worker_id = null,
			       lease_expires_at = null,
			       completed_at = $3,
			       updated_at = $3
			 where id = $1 and state = any($4)`,
			job.JobID, reason, now, activeStates)
		if err != nil {
			return err
		}
		if tag.RowsAffected() != 1 {
			// Already finished by someone else, which is a fine outcome.
			return nil
		}
		return appendEvent(ctx, tx, job.JobID, "failed", 0, now)
	})
}

// MarkRedispatched records a successful re-dispatch. Separate from
// MarkDispatched because the row is already queued at this point — the retry
// claimed it that way — so the guard is different.
func (s *Store) MarkRedispatched(ctx context.Context, jobID, taskID string) error {
	now := s.now()
	_, err := s.pool.Exec(ctx, `
		update hidevideo.jobs
		   set external_task_id = $2, dispatched_at = $3, updated_at = $3
		 where id = $1 and state = 'queued'`, jobID, nullable(taskID), now)
	return err
}
