// Package admin serves the operator surface: what the queue is doing, and
// which model release the workers are running.
//
// Everything here is admin-only, and that is enforced at the route rather than
// here — but the shapes are built with it in mind. Each row is assembled field
// by field from an allowlist rather than serialised wholesale, because these
// tables carry things an operator has no reason to receive: an owner's id, a
// job's configuration, a worker's observed checksums. A struct that grows a
// field is a struct that starts sending it.
package admin

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// ErrNotFound means the release does not exist. Distinguished so a route can
// answer 404 rather than 500.
var ErrNotFound = errors.New("admin: not found")

type Store struct {
	pool *pgxpool.Pool
}

func New(pool *pgxpool.Pool) *Store { return &Store{pool: pool} }

// --- the queue ------------------------------------------------------------

// PoolDepth is one worker pool's share of the queue.
//
// The pools are what the plan's three Beam apps map onto — cpu, cuda,
// whisper — and they cost very different amounts per second, so a backlog on
// one is a different problem from a backlog on another.
type PoolDepth struct {
	Pool       string `json:"pool"`
	Pending    int    `json:"pending"`
	Queued     int    `json:"queued"`
	Processing int    `json:"processing"`
}

// ActiveJob is one job currently being worked on. Deliberately not the job
// row: no owner, no configuration, no error text.
type ActiveJob struct {
	JobID     string  `json:"job_id"`
	ModuleID  string  `json:"module_id"`
	Pool      string  `json:"pool"`
	WorkerID  string  `json:"worker_id"`
	Percent   int     `json:"percent"`
	Attempt   int     `json:"attempt"`
	StartedAt *string `json:"started_at"`
}

// LegacyWorker keeps the shape backend/api/routes_workers.py returns, because
// the old admin page reads it and both stacks are live during the cutover.
type LegacyWorker struct {
	WorkerID       string  `json:"worker_id"`
	ActiveJobs     int     `json:"active_jobs"`
	LeaseExpiresAt *string `json:"lease_expires_at"`
}

// QueueStatus is the workers view.
//
// `pending_jobs` and `workers` are the Python payload unchanged. Everything
// else is additive, which is what lets the edge move this route to Go without
// the legacy page noticing.
type QueueStatus struct {
	PendingJobs int            `json:"pending_jobs"`
	Workers     []LegacyWorker `json:"workers"`

	// Pending means admitted but not handed to a platform; queued means the
	// task queue has it. The gap between them is what the reconciler sweeps,
	// and a growing one is the signal that dispatch is failing.
	QueuedJobs      int         `json:"queued_jobs"`
	ProcessingJobs  int         `json:"processing_jobs"`
	Undispatched    int         `json:"undispatched_jobs"`
	Pools           []PoolDepth `json:"pools"`
	Active          []ActiveJob `json:"active"`
	OldestPendingAt *string     `json:"oldest_pending_at"`
}

func (s *Store) QueueStatus(ctx context.Context) (QueueStatus, error) {
	status := QueueStatus{
		Workers: []LegacyWorker{},
		Pools:   []PoolDepth{},
		Active:  []ActiveJob{},
	}

	// One pass over the open states rather than a count per state: three
	// sequential scans of the same rows to produce three numbers is the kind
	// of thing that only shows up as a problem once the table is large.
	rows, err := s.pool.Query(ctx, `
		select coalesce(pool, 'unassigned') as pool,
		       count(*) filter (where state = 'pending')    as pending,
		       count(*) filter (where state = 'queued')     as queued,
		       count(*) filter (where state = 'processing') as processing
		  from hidevideo.jobs
		 where state in ('pending', 'queued', 'processing')
		 group by 1
		 order by 1`)
	if err != nil {
		return QueueStatus{}, fmt.Errorf("admin: queue depth: %w", err)
	}
	for rows.Next() {
		var depth PoolDepth
		if err := rows.Scan(&depth.Pool, &depth.Pending, &depth.Queued, &depth.Processing); err != nil {
			rows.Close()
			return QueueStatus{}, fmt.Errorf("admin: queue depth: %w", err)
		}
		status.PendingJobs += depth.Pending
		status.QueuedJobs += depth.Queued
		status.ProcessingJobs += depth.Processing
		status.Pools = append(status.Pools, depth)
	}
	if err := rows.Err(); err != nil {
		return QueueStatus{}, fmt.Errorf("admin: queue depth: %w", err)
	}

	// Admitted but never handed to a platform. Exactly what the reconciler
	// sweeps for, so a number that stays above zero means it is not keeping up
	// — or is not running.
	if err := s.pool.QueryRow(ctx, `
		select count(*), min(created_at)
		  from hidevideo.jobs
		 where state = 'pending' and dispatched_at is null`,
	).Scan(&status.Undispatched, &oldest{&status.OldestPendingAt}); err != nil {
		return QueueStatus{}, fmt.Errorf("admin: undispatched: %w", err)
	}

	active, err := s.pool.Query(ctx, `
		select id::text, module_id, coalesce(pool, ''), coalesce(worker_id, ''),
		       progress_percent, attempt_count, started_at
		  from hidevideo.jobs
		 where state = 'processing'
		 order by started_at nulls last
		 limit 100`)
	if err != nil {
		return QueueStatus{}, fmt.Errorf("admin: active jobs: %w", err)
	}
	defer active.Close()
	for active.Next() {
		var job ActiveJob
		var startedAt *time.Time
		if err := active.Scan(&job.JobID, &job.ModuleID, &job.Pool, &job.WorkerID,
			&job.Percent, &job.Attempt, &startedAt); err != nil {
			return QueueStatus{}, fmt.Errorf("admin: active jobs: %w", err)
		}
		job.StartedAt = isoOrNil(startedAt)
		status.Active = append(status.Active, job)
	}
	if err := active.Err(); err != nil {
		return QueueStatus{}, fmt.Errorf("admin: active jobs: %w", err)
	}

	legacy, err := s.pool.Query(ctx, `
		select worker_id, count(*), max(lease_expires_at)
		  from hidevideo.jobs
		 where state = 'processing' and worker_id is not null
		 group by worker_id
		 order by worker_id`)
	if err != nil {
		return QueueStatus{}, fmt.Errorf("admin: workers: %w", err)
	}
	defer legacy.Close()
	for legacy.Next() {
		var worker LegacyWorker
		var expires *time.Time
		if err := legacy.Scan(&worker.WorkerID, &worker.ActiveJobs, &expires); err != nil {
			return QueueStatus{}, fmt.Errorf("admin: workers: %w", err)
		}
		worker.LeaseExpiresAt = isoOrNil(expires)
		status.Workers = append(status.Workers, worker)
	}
	if err := legacy.Err(); err != nil {
		return QueueStatus{}, fmt.Errorf("admin: workers: %w", err)
	}

	return status, nil
}

// --- model releases -------------------------------------------------------

// Release mirrors _safe_release in routes_admin_models.py: the allowlist, not
// the row. `manifest_sha256` and `created_by` are deliberately not in it.
type Release struct {
	ID             string  `json:"id"`
	Release        string  `json:"release"`
	Status         string  `json:"status"`
	Active         bool    `json:"active"`
	ArtifactCount  int     `json:"artifact_count"`
	TotalSizeBytes int64   `json:"total_size_bytes"`
	CreatedAt      *string `json:"created_at"`
	PromotedAt     *string `json:"promoted_at"`
}

// WorkerModel is one worker's report about one artifact, bounded exactly as
// _safe_worker bounds it.
type WorkerModel struct {
	WorkerID      string  `json:"worker_id"`
	ModelKey      string  `json:"model_key"`
	Version       string  `json:"version"`
	State         string  `json:"state"`
	Message       string  `json:"message"`
	VerifiedAt    *string `json:"verified_at"`
	LastHeartbeat *string `json:"last_heartbeat"`
}

type ReleaseEvent struct {
	ID        int64   `json:"id"`
	ReleaseID *string `json:"release_id"`
	EventType string  `json:"event_type"`
	WorkerID  *string `json:"worker_id"`
	CreatedAt *string `json:"created_at"`
}

type ModelStatus struct {
	Releases []Release      `json:"releases"`
	Workers  []WorkerModel  `json:"workers"`
	Events   []ReleaseEvent `json:"events"`
}

func (s *Store) ModelStatus(ctx context.Context) (ModelStatus, error) {
	status := ModelStatus{
		Releases: []Release{}, Workers: []WorkerModel{}, Events: []ReleaseEvent{},
	}

	releases, err := s.pool.Query(ctx, `
		select id::text, release, status, active, artifact_count, total_size_bytes,
		       created_at, promoted_at
		  from hidevideo.model_releases
		 order by created_at desc`)
	if err != nil {
		return ModelStatus{}, fmt.Errorf("admin: releases: %w", err)
	}
	defer releases.Close()
	for releases.Next() {
		var release Release
		var createdAt, promotedAt *time.Time
		if err := releases.Scan(&release.ID, &release.Release, &release.Status,
			&release.Active, &release.ArtifactCount, &release.TotalSizeBytes,
			&createdAt, &promotedAt); err != nil {
			return ModelStatus{}, fmt.Errorf("admin: releases: %w", err)
		}
		release.CreatedAt = isoOrNil(createdAt)
		release.PromotedAt = isoOrNil(promotedAt)
		status.Releases = append(status.Releases, release)
	}
	if err := releases.Err(); err != nil {
		return ModelStatus{}, fmt.Errorf("admin: releases: %w", err)
	}

	workers, err := s.pool.Query(ctx, `
		select worker_id, model_key, version, state, message, verified_at, last_heartbeat
		  from hidevideo.worker_model_inventory
		 order by worker_id, model_key`)
	if err != nil {
		return ModelStatus{}, fmt.Errorf("admin: worker inventory: %w", err)
	}
	defer workers.Close()
	for workers.Next() {
		var worker WorkerModel
		var verifiedAt, heartbeat *time.Time
		if err := workers.Scan(&worker.WorkerID, &worker.ModelKey, &worker.Version,
			&worker.State, &worker.Message, &verifiedAt, &heartbeat); err != nil {
			return ModelStatus{}, fmt.Errorf("admin: worker inventory: %w", err)
		}
		worker.VerifiedAt = isoOrNil(verifiedAt)
		worker.LastHeartbeat = isoOrNil(heartbeat)
		status.Workers = append(status.Workers, worker)
	}
	if err := workers.Err(); err != nil {
		return ModelStatus{}, fmt.Errorf("admin: worker inventory: %w", err)
	}

	events, err := s.pool.Query(ctx, `
		select id, release_id::text, event_type, worker_id, created_at
		  from hidevideo.model_update_events
		 order by created_at desc
		 limit 50`)
	if err != nil {
		return ModelStatus{}, fmt.Errorf("admin: events: %w", err)
	}
	defer events.Close()
	for events.Next() {
		var event ReleaseEvent
		var createdAt *time.Time
		if err := events.Scan(&event.ID, &event.ReleaseID, &event.EventType,
			&event.WorkerID, &createdAt); err != nil {
			return ModelStatus{}, fmt.Errorf("admin: events: %w", err)
		}
		event.CreatedAt = isoOrNil(createdAt)
		status.Events = append(status.Events, event)
	}
	if err := events.Err(); err != nil {
		return ModelStatus{}, fmt.Errorf("admin: events: %w", err)
	}

	return status, nil
}

// Promote makes one release the active one.
//
// The invariant is that exactly one release is active, and it is held by doing
// both writes in one transaction behind a row lock — two administrators
// promoting different releases at the same moment would otherwise interleave
// into a state with two active releases, or none.
//
// `eventType` is what the audit row records: promoting and rolling back are the
// same write and differ only in what an operator meant by it, which is exactly
// the thing an audit log exists to preserve.
func (s *Store) Promote(ctx context.Context, releaseID, actorID, eventType string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return fmt.Errorf("admin: promote: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	// Lock the target first, and fail closed if it is not there: promoting a
	// release that does not exist would otherwise retire the active one and
	// leave nothing active at all.
	var exists string
	err = tx.QueryRow(ctx,
		`select id::text from hidevideo.model_releases where id = $1 for update`,
		releaseID).Scan(&exists)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrNotFound
	}
	if err != nil {
		return fmt.Errorf("admin: promote: %w", err)
	}

	if _, err := tx.Exec(ctx, `
		update hidevideo.model_releases
		   set active = false, status = 'retired', updated_at = now()
		 where active is true and id <> $1`, releaseID); err != nil {
		return fmt.Errorf("admin: retire previous: %w", err)
	}
	if _, err := tx.Exec(ctx, `
		update hidevideo.model_releases
		   set active = true, status = 'approved', promoted_at = now(), updated_at = now()
		 where id = $1`, releaseID); err != nil {
		return fmt.Errorf("admin: promote: %w", err)
	}

	// The audit row is part of the same transaction: a promotion nobody can
	// attribute is worse than one that did not happen.
	if _, err := tx.Exec(ctx, `
		insert into hidevideo.model_update_events (release_id, event_type, actor_user_id, payload)
		values ($1, $2, $3, '{}'::jsonb)`, releaseID, eventType, actorID); err != nil {
		return fmt.Errorf("admin: audit: %w", err)
	}

	return tx.Commit(ctx)
}

// isoOrNil formats a nullable timestamp the way Python's isoformat() does, so
// a client parses both stacks' output identically.
func isoOrNil(value *time.Time) *string {
	if value == nil {
		return nil
	}
	formatted := value.UTC().Format("2006-01-02T15:04:05.000000-07:00")
	return &formatted
}

// oldest scans a nullable timestamp straight into an ISO string field.
type oldest struct{ into **string }

func (o oldest) Scan(src any) error {
	switch value := src.(type) {
	case nil:
		*o.into = nil
	case time.Time:
		*o.into = isoOrNil(&value)
	default:
		return fmt.Errorf("admin: unexpected timestamp %T", src)
	}
	return nil
}
