package jobs

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/DairoJunior/hidevideo/go/internal/ids"
)

// enqueueLock is the advisory lock job_repository.py::create takes. Same
// number, because the two stacks have to serialise against each other: two
// concurrent enqueues, one per stack, would otherwise both read the quota as
// free and both insert.
const enqueueLock = 884211

// Quotas are the admission limits, from backend/config.py.
type Quotas struct {
	MaxActivePerUser int
	MaxPendingGlobal int
}

// The three refusals, each with the message Python returns. They are rendered
// to the user, so no package prefix.
var (
	ErrDuplicateJob  = errors.New("This upload already has an active job")
	ErrUserBusy      = errors.New("Too many active jobs for this account")
	ErrQueueFull     = errors.New("Processing queue is temporarily full")
	ErrUploadMissing = errors.New("jobs: upload not found")
)

// NewJob is a job about to be enqueued.
type NewJob struct {
	OwnerID  string
	UploadID string
	// ModuleID is the hide_mode; Pool is where it will run, derived from it.
	ModuleID string
	Pool     string
	Config   map[string]any
}

// Create admits a job and records it as pending.
//
// Pending, not queued: nothing dispatches yet, so the job is left in the state
// the existing Postgres lease worker claims. When dispatch lands it moves to
// queued with the task id — which is what migration 0009 added the columns
// for. Doing it in this order means the route can be cut over and exercised
// before the worker platform exists.
func (s *Store) Create(ctx context.Context, job NewJob, quotas Quotas) (string, error) {
	if !ids.IsUUID(job.OwnerID) || !ids.IsUUID(job.UploadID) {
		return "", ErrUploadMissing
	}
	jobID, err := ids.New()
	if err != nil {
		return "", err
	}
	// The engine's config carries a version so a worker can tell what shape it
	// is reading; the schema enforces the key is present.
	config := make(map[string]any, len(job.Config)+1)
	for key, value := range job.Config {
		config[key] = value
	}
	if _, ok := config["schema_version"]; !ok {
		config["schema_version"] = 1
	}
	encoded, err := json.Marshal(config)
	if err != nil {
		return "", err
	}

	now := s.now()
	err = s.inTx(ctx, func(tx pgx.Tx) error {
		// Everything below runs under the lock: the counts and the insert have
		// to be one atomic decision or the quota is advisory only.
		if _, err := tx.Exec(ctx, `select pg_advisory_xact_lock($1)`, enqueueLock); err != nil {
			return err
		}

		var ownerActive, totalActive int
		if err := tx.QueryRow(ctx, `
			select count(*) filter (where owner_id = $1), count(*)
			  from hidevideo.jobs
			 where state = any($2)`, job.OwnerID, activeStates).Scan(&ownerActive, &totalActive); err != nil {
			return err
		}

		var duplicate string
		err := tx.QueryRow(ctx, `
			select id from hidevideo.jobs
			 where owner_id = $1 and upload_id = $2 and state = any($3)
			 limit 1`, job.OwnerID, job.UploadID, activeStates).Scan(&duplicate)
		switch {
		case err == nil:
			// Checked before the quotas, as Python does: a user retrying the
			// same upload should be told that, not that they are over quota.
			return ErrDuplicateJob
		case errors.Is(err, pgx.ErrNoRows):
		default:
			return err
		}

		if ownerActive >= quotas.MaxActivePerUser {
			return ErrUserBusy
		}
		if totalActive >= quotas.MaxPendingGlobal {
			return ErrQueueFull
		}

		if _, err := tx.Exec(ctx, `
			insert into hidevideo.jobs
				(id, owner_id, upload_id, module_id, pool, state, priority,
				 queue_sequence, progress_percent, config, queued_at, created_at, updated_at)
			values ($1, $2, $3, $4, $5, 'pending', 0, $6, 0, $7, $8, $8, $8)`,
			jobID, job.OwnerID, job.UploadID, job.ModuleID, nullable(job.Pool),
			// queue_sequence orders the claim queue within a priority; Python
			// uses time.time_ns() for the same purpose.
			now.UnixNano(), encoded, now); err != nil {
			return mapForeignKey(err)
		}

		return appendCreatedEvent(ctx, tx, jobID, now)
	})
	if err != nil {
		return "", err
	}
	return jobID, nil
}

// activeStates is ACTIVE_JOB_STATES: a job in any of them still owns its
// quota slot. Declared as a slice so it can be passed as a Postgres array.
var activeStates = []string{"pending", "queued", "processing"}

func appendCreatedEvent(ctx context.Context, tx pgx.Tx, jobID string, now time.Time) error {
	payload, err := json.Marshal(map[string]any{"schema_version": 1, "state": "pending"})
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `
		insert into hidevideo.job_events (job_id, event_type, payload, created_at)
		 values ($1, 'created', $2, $3)`, jobID, payload, now)
	return err
}

// mapForeignKey turns "the upload does not exist" into something the route can
// answer 404 for, rather than a 500 from a constraint name.
func mapForeignKey(err error) error {
	if isForeignKeyViolation(err) {
		return ErrUploadMissing
	}
	return fmt.Errorf("jobs: insert failed: %w", err)
}

func nullable(value string) any {
	if value == "" {
		return nil
	}
	return value
}
