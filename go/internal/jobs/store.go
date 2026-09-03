// Package jobs writes job state on behalf of the workers.
//
// Workers hold no database credentials (see engine/runpod_handler.py): they report
// over HTTP and this package performs the write, which keeps the control plane
// the single writer and stops a scale-to-zero pool from stampeding the
// connection pool.
//
// Everything here targets Alembic revision 0009, which added the `queued` state
// and the dispatch bookkeeping (`external_task_id`, `dispatched_at`, `pool`).
// A job moves pending -> queued -> processing -> completed|failed: `pending`
// means admitted but not yet handed to the worker platform, `queued` means the
// task queue has it, and the first progress callback promotes it to
// `processing`. Transitions are guarded on the current state rather than on a
// lease — a Runpod worker holds none — and nothing may move a job out of a
// terminal state.
//
// The gap between pending and queued is what the reconciler sweeps: a job the
// platform never accepted has no `dispatched_at`, and is re-dispatched rather
// than left as invisible work.
package jobs

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// ErrNotFound means no job row has that id.
var ErrNotFound = errors.New("jobs: job not found")

// Outcome describes what a write actually did, so the handler can distinguish
// "applied" from "ignored because the job was already finished". A retried
// callback is normal — Runpod retries tasks — and must not be reported as an
// error.
type Outcome struct {
	Applied  bool
	State    string
	Progress int
}

// resultRetention matches PostgresJobRepository's retention_hours default, so
// artifacts written by either stack expire on the same schedule.
const resultRetention = 24 * time.Hour

// Store performs the job-state writes.
type Store struct {
	pool *pgxpool.Pool
	now  func() time.Time
}

func NewStore(pool *pgxpool.Pool) *Store {
	return &Store{pool: pool, now: func() time.Time { return time.Now().UTC() }}
}

// RecordProgress stores an intermediate progress update.
//
// The first progress callback is also the evidence that a worker picked the job
// up, so it moves a pending job to processing and stamps started_at. That is
// the Runpod equivalent of the lease claim the Postgres-polling worker used to
// perform.
func (s *Store) RecordProgress(ctx context.Context, jobID, workerID string, percent int, stage string) (Outcome, error) {
	percent = clampPercent(percent)
	now := s.now()

	var outcome Outcome
	err := s.inTx(ctx, func(tx pgx.Tx) error {
		previous, err := lockJob(ctx, tx, jobID)
		if err != nil {
			return err
		}
		outcome.State = previous.state
		outcome.Progress = previous.progress

		if !isLive(previous.state) {
			// Already finished: a late progress callback is not an error, but it
			// must not resurrect or rewind the job.
			return nil
		}

		_, err = tx.Exec(ctx, `
			update hidevideo.jobs
			   set state = 'processing',
			       progress_percent = $2,
			       stage = $3,
			       worker_id = $4,
			       started_at = coalesce(started_at, $5),
			       updated_at = $5
			 where id = $1`,
			jobID, percent, stage, workerID, now)
		if err != nil {
			return err
		}

		// Python appends an event on a state change or a crossed 10% milestone;
		// mirror that so the event stream has the same shape whichever stack
		// wrote it.
		if previous.state != "processing" || crossedMilestone(previous.progress, percent) {
			if err := appendEvent(ctx, tx, jobID, "processing", percent, now); err != nil {
				return err
			}
		}
		outcome.Applied = true
		outcome.State = "processing"
		outcome.Progress = percent
		return nil
	})
	return outcome, err
}

// Result is the artifact a finished job produced.
type Result struct {
	ObjectKey      string
	StorageBackend string
	ByteSize       int64
	Checksum       string
	Payload        map[string]any
}

// Complete marks a job completed and records its artifact.
//
// Idempotent by design: Runpod retries tasks, and a retry that arrives after a
// successful completion must be a no-op rather than a duplicate-key error. The
// job_results row is upserted on job_id exactly as Python does.
func (s *Store) Complete(ctx context.Context, jobID, workerID string, result Result) (Outcome, error) {
	now := s.now()

	payload := result.Payload
	if payload == nil {
		payload = map[string]any{}
	}
	// The schema enforces `payload ? 'schema_version'`; a missing key would be
	// rejected by a check constraint rather than stored.
	if _, ok := payload["schema_version"]; !ok {
		payload["schema_version"] = 1
	}
	encoded, err := json.Marshal(payload)
	if err != nil {
		return Outcome{}, err
	}

	var outcome Outcome
	err = s.inTx(ctx, func(tx pgx.Tx) error {
		previous, err := lockJob(ctx, tx, jobID)
		if err != nil {
			return err
		}
		outcome.State = previous.state
		outcome.Progress = previous.progress

		if !isLive(previous.state) {
			return nil
		}

		if _, err := tx.Exec(ctx, `
			update hidevideo.jobs
			   set state = 'completed',
			       progress_percent = 100,
			       worker_id = $2,
			       completed_at = $3,
			       lease_expires_at = null,
			       updated_at = $3
			 where id = $1`, jobID, workerID, now); err != nil {
			return err
		}

		if result.ObjectKey != "" {
			if _, err := tx.Exec(ctx, `
				insert into hidevideo.job_results
				    (job_id, payload, object_key, storage_backend, byte_size,
				     checksum, artifact_state, created_at, expires_at)
				values ($1, $2, $3, $4, $5, $6, 'available', $7, $8)
				on conflict (job_id) do update set
				    payload = excluded.payload,
				    object_key = excluded.object_key,
				    storage_backend = excluded.storage_backend,
				    byte_size = excluded.byte_size,
				    checksum = excluded.checksum,
				    artifact_state = 'available',
				    expires_at = excluded.expires_at`,
				jobID, encoded, result.ObjectKey, result.StorageBackend,
				result.ByteSize, result.Checksum, now, now.Add(resultRetention)); err != nil {
				return err
			}
		}

		if err := appendEvent(ctx, tx, jobID, "completed", 100, now); err != nil {
			return err
		}
		outcome.Applied = true
		outcome.State = "completed"
		outcome.Progress = 100
		return nil
	})
	return outcome, err
}

// Fail marks a job failed with a reason.
//
// Note this records a terminal failure rather than scheduling a retry: Runpod
// owns retry, and its own attempt would arrive as a fresh callback. Requeue
// remains the reconciler's job.
func (s *Store) Fail(ctx context.Context, jobID, workerID, reason string) (Outcome, error) {
	now := s.now()

	// error_summary is free text but there is no reason to store an unbounded
	// blob from a worker.
	if len(reason) > 4000 {
		reason = reason[:4000]
	}

	var outcome Outcome
	err := s.inTx(ctx, func(tx pgx.Tx) error {
		previous, err := lockJob(ctx, tx, jobID)
		if err != nil {
			return err
		}
		outcome.State = previous.state
		outcome.Progress = previous.progress

		if !isLive(previous.state) {
			return nil
		}

		if _, err := tx.Exec(ctx, `
			update hidevideo.jobs
			   set state = 'failed',
			       error_summary = $2,
			       worker_id = $3,
			       completed_at = $4,
			       lease_expires_at = null,
			       updated_at = $4
			 where id = $1`, jobID, reason, workerID, now); err != nil {
			return err
		}
		if err := appendEvent(ctx, tx, jobID, "failed", previous.progress, now); err != nil {
			return err
		}
		outcome.Applied = true
		outcome.State = "failed"
		return nil
	})
	return outcome, err
}

type jobRow struct {
	state    string
	progress int
}

// lockJob reads the row FOR UPDATE so a concurrent callback for the same job
// serialises behind it instead of racing on the state transition.
func lockJob(ctx context.Context, tx pgx.Tx, jobID string) (jobRow, error) {
	var row jobRow
	err := tx.QueryRow(ctx,
		`select state, progress_percent from hidevideo.jobs where id = $1 for update`,
		jobID).Scan(&row.state, &row.progress)
	if errors.Is(err, pgx.ErrNoRows) {
		return row, ErrNotFound
	}
	return row, err
}

func appendEvent(ctx context.Context, tx pgx.Tx, jobID, eventType string, progress int, now time.Time) error {
	payload, err := json.Marshal(map[string]any{"schema_version": 1, "progress": progress})
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx,
		`insert into hidevideo.job_events (job_id, event_type, payload, created_at)
		 values ($1, $2, $3, $4)`,
		jobID, eventType, payload, now)
	return err
}

func (s *Store) inTx(ctx context.Context, fn func(pgx.Tx) error) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() {
		// Rollback is a no-op once committed.
		_ = tx.Rollback(ctx)
	}()
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// isLive reports whether a job may still be moved.
//
// 'queued' counts: it is what a job becomes the moment it is handed to Runpod,
// and the very next thing to happen is a worker callback. Treating it as
// finished would drop that callback and strand the job at 0%.
func isLive(state string) bool {
	return state == "pending" || state == "queued" || state == "processing"
}

// crossedMilestone matches Python's `previous // 10 != current // 10`.
func crossedMilestone(previous, current int) bool {
	return previous/10 != current/10
}

func clampPercent(percent int) int {
	if percent < 0 {
		return 0
	}
	if percent > 100 {
		return 100
	}
	return percent
}
