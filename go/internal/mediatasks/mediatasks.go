// Package mediatasks tracks the short compute that is not a pipeline run.
//
// Three of the product's surfaces do work inside the request that asks for
// them: re-encoding an upload to shrink it, rescaling a finished result on the
// way out, and turning a reference photo into a face embedding. A control
// plane that dispatches rather than processes cannot answer any of them
// synchronously, so each becomes a row here, a task on the same Beam queues
// the pipeline uses, and a verdict reported back over HTTP.
//
// The row is not a job. A job has progress, a module, a config carrying a
// schema version and a result artifact the export routes serve; a media task
// has one input, one output and a yes or no. Keeping them apart is what lets
// `jobs` keep the constraints that make a job a job.
//
// Targets Alembic revision 0011. A task moves pending -> queued ->
// completed|failed. There is no processing state: a worker reports once.
package mediatasks

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/DairoJunior/hidevideo/go/internal/ids"
)

// The states the table admits. Mirrors TASK_STATES in migration 0011; the
// Python contract test reads both and compares them.
const (
	StatePending   = "pending"
	StateQueued    = "queued"
	StateCompleted = "completed"
	StateFailed    = "failed"
)

// The kinds the table admits, mirroring TASK_KINDS in migration 0011.
const (
	KindCompress      = "compress"
	KindRescale       = "rescale"
	KindReferenceFace = "reference_face"
)

// ErrNotFound means no task with that id belongs to that caller. As with
// uploads, missing and not-yours are the same answer so ids cannot be probed.
var ErrNotFound = errors.New("mediatasks: task not found")

// Record is a task as a caller sees it.
type Record struct {
	ID      string
	OwnerID string
	Kind    string
	State   string
	Pool    string

	// Exactly one of these is set; the database enforces it.
	UploadID string
	JobID    string

	// Params is what the worker is told. It carries the object keys, because a
	// worker holds no database credentials and cannot look anything up.
	Params map[string]any
	// Result is the worker's verdict, stored as given.
	Result map[string]any

	Error          string
	ExternalTaskID string
	Attempts       int

	CreatedAt  time.Time
	UpdatedAt  time.Time
	FinishedAt time.Time
}

// Done reports whether the task has reached a state nothing will move it out
// of.
func (r Record) Done() bool { return r.State == StateCompleted || r.State == StateFailed }

// Request is a task about to be opened.
type Request struct {
	OwnerID string
	Kind    string
	Pool    string
	// UploadID or JobID, not both.
	UploadID string
	JobID    string
	Params   map[string]any
	// DedupeKey is what makes a repeat ask the same ask. Built by the caller
	// from the kind and the subject, because only the caller knows which of a
	// task's parameters distinguish one request from another — two rescales of
	// the same job differ by resolution, two compressions of the same upload
	// do not differ at all.
	DedupeKey string
}

// Store is the only writer of the table.
type Store struct {
	pool  *pgxpool.Pool
	now   func() time.Time
	newID func() (string, error)
}

func NewStore(pool *pgxpool.Pool) *Store {
	return &Store{
		pool:  pool,
		now:   func() time.Time { return time.Now().UTC() },
		newID: ids.New,
	}
}

// Open returns the task for a request, creating one if none is open.
//
// Reported as created or not, because the two are different answers to the
// caller: a new task has to be dispatched, an existing one is already someone
// else's problem — possibly already finished, in which case the answer is
// available immediately and nothing should pay for a second container.
//
// The race is settled by the database. Two concurrent asks for the same
// rescale both try to insert; the partial unique index lets one through and
// turns the other into a lookup, so the loser gets the winner's task rather
// than an error or a duplicate container.
func (s *Store) Open(ctx context.Context, request Request) (Record, bool, error) {
	if request.DedupeKey == "" {
		return Record{}, false, errors.New("mediatasks: a dedupe key is required")
	}
	id, err := s.newID()
	if err != nil {
		return Record{}, false, err
	}
	params, err := json.Marshal(orEmpty(request.Params))
	if err != nil {
		return Record{}, false, err
	}
	now := s.now()

	rows, err := s.pool.Query(ctx, `
		insert into hidevideo.media_tasks
			(id, owner_id, kind, state, pool, upload_id, job_id, params, dedupe_key,
			 created_at, updated_at)
		values ($1, $2, $3, $4, $5, nullif($6, '')::uuid, nullif($7, '')::uuid, $8, $9, $10, $10)
		on conflict (owner_id, dedupe_key) where state <> 'failed' do nothing
		returning `+recordColumns,
		id, request.OwnerID, request.Kind, StatePending, request.Pool,
		request.UploadID, request.JobID, params, request.DedupeKey, now)
	if err != nil {
		return Record{}, false, err
	}
	record, err := collectOne(rows)
	switch {
	case err == nil:
		return record, true, nil
	case !errors.Is(err, ErrNotFound):
		return Record{}, false, err
	}

	// The insert was refused: an open task for this request already exists.
	existing, err := s.byDedupe(ctx, request.OwnerID, request.DedupeKey)
	if err != nil {
		return Record{}, false, err
	}
	return existing, false, nil
}

// recordColumns is the projection every read shares, so a column added to one
// is added to all of them.
const recordColumns = `
	id, owner_id, kind, state, pool,
	coalesce(upload_id::text, ''), coalesce(job_id::text, ''),
	params, result, coalesce(error_summary, ''),
	coalesce(external_task_id, ''), attempts,
	created_at, updated_at, finished_at`

// Find looks up the open or finished task for a request, without opening one.
//
// This is what lets a read-only route answer "is this ready?" — the export
// redirect asks it before deciding whether it has bytes to hand out.
func (s *Store) Find(ctx context.Context, ownerID, dedupeKey string) (Record, error) {
	return s.byDedupe(ctx, ownerID, dedupeKey)
}

func (s *Store) byDedupe(ctx context.Context, ownerID, key string) (Record, error) {
	rows, err := s.pool.Query(ctx, `
		select `+recordColumns+`
		  from hidevideo.media_tasks
		 where owner_id = $1 and dedupe_key = $2 and state <> 'failed'`, ownerID, key)
	if err != nil {
		return Record{}, err
	}
	return collectOne(rows)
}

// GetOwned reads a task the caller owns.
func (s *Store) GetOwned(ctx context.Context, taskID, ownerID string) (Record, error) {
	if !ids.IsUUID(taskID) {
		return Record{}, ErrNotFound
	}
	rows, err := s.pool.Query(ctx, `
		select `+recordColumns+`
		  from hidevideo.media_tasks where id = $1 and owner_id = $2`, taskID, ownerID)
	if err != nil {
		return Record{}, err
	}
	return collectOne(rows)
}

// GetAny reads a task regardless of owner, for an admin.
func (s *Store) GetAny(ctx context.Context, taskID string) (Record, error) {
	if !ids.IsUUID(taskID) {
		return Record{}, ErrNotFound
	}
	rows, err := s.pool.Query(ctx, `
		select `+recordColumns+` from hidevideo.media_tasks where id = $1`, taskID)
	if err != nil {
		return Record{}, err
	}
	return collectOne(rows)
}

// MarkDispatched records that the platform accepted the task.
//
// Guarded on pending, so a verdict that beat the bookkeeping — a cpu task can
// finish in under a second — is not overwritten by a state it has already left.
func (s *Store) MarkDispatched(ctx context.Context, taskID, externalID string) (bool, error) {
	now := s.now()
	tag, err := s.pool.Exec(ctx, `
		update hidevideo.media_tasks
		   set state = $2, external_task_id = nullif($3, ''),
		       dispatched_at = $4, updated_at = $4,
		       attempts = attempts + 1
		 where id = $1 and state = $5`,
		taskID, StateQueued, externalID, now, StatePending)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

// Complete records a worker's verdict.
//
// Guarded on a non-terminal state: Beam retries a task whose callback did not
// land, so the same verdict can arrive twice and the second must be a no-op
// rather than a second write.
func (s *Store) Complete(ctx context.Context, taskID string, result map[string]any) (bool, error) {
	payload, err := json.Marshal(orEmpty(result))
	if err != nil {
		return false, err
	}
	now := s.now()
	tag, err := s.pool.Exec(ctx, `
		update hidevideo.media_tasks
		   set state = $2, result = $3, error_summary = null,
		       finished_at = $4, updated_at = $4
		 where id = $1 and state in ($5, $6)`,
		taskID, StateCompleted, payload, now, StatePending, StateQueued)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

// Fail records a task that could not be done.
//
// A failed row leaves the dedupe index — the index is partial on exactly this
// — so the next ask opens a fresh task rather than being handed the failure
// forever.
func (s *Store) Fail(ctx context.Context, taskID, reason string) (bool, error) {
	if len(reason) > 500 {
		reason = reason[:500]
	}
	now := s.now()
	tag, err := s.pool.Exec(ctx, `
		update hidevideo.media_tasks
		   set state = $2, error_summary = $3, finished_at = $4, updated_at = $4
		 where id = $1 and state in ($5, $6)`,
		taskID, StateFailed, reason, now, StatePending, StateQueued)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

// FindStalled returns tasks whose verdict never arrived.
//
// The same hole the jobs and uploads sweeps cover: the platform took the task
// and nothing came back, or it never took it at all. Params carry everything a
// re-dispatch needs, so the sweep does not have to reconstruct the request.
func (s *Store) FindStalled(ctx context.Context, before time.Time, limit int) ([]Record, error) {
	rows, err := s.pool.Query(ctx, `
		select `+recordColumns+`
		  from hidevideo.media_tasks
		 where state in ($1, $2) and updated_at < $3
		 order by updated_at
		 limit $4`, StatePending, StateQueued, before, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var out []Record
	for rows.Next() {
		record, err := scan(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, record)
	}
	return out, rows.Err()
}

// Redispatched re-arms a swept task: back to queued under a new platform id,
// with the attempt counted.
//
// Conditional on updated_at not having moved, so a verdict that landed while
// the sweep was deciding wins over the sweep.
func (s *Store) Redispatched(ctx context.Context, taskID, externalID string, seen time.Time) (bool, error) {
	now := s.now()
	tag, err := s.pool.Exec(ctx, `
		update hidevideo.media_tasks
		   set state = $2, external_task_id = nullif($3, ''),
		       dispatched_at = $4, updated_at = $4, attempts = attempts + 1
		 where id = $1 and state in ($5, $2) and updated_at = $6`,
		taskID, StateQueued, externalID, now, StatePending, seen)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

// GiveUp fails a task that has been re-dispatched as often as it is worth.
func (s *Store) GiveUp(ctx context.Context, taskID string, seen time.Time, reason string) (bool, error) {
	now := s.now()
	tag, err := s.pool.Exec(ctx, `
		update hidevideo.media_tasks
		   set state = $2, error_summary = $3, finished_at = $4, updated_at = $4
		 where id = $1 and state in ($5, $6) and updated_at = $7`,
		taskID, StateFailed, reason, now, StatePending, StateQueued, seen)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

func collectOne(rows pgx.Rows) (Record, error) {
	defer rows.Close()
	if !rows.Next() {
		if err := rows.Err(); err != nil {
			return Record{}, err
		}
		return Record{}, ErrNotFound
	}
	record, err := scan(rows)
	if err != nil {
		return Record{}, err
	}
	return record, rows.Err()
}

func scan(rows pgx.Rows) (Record, error) {
	var (
		record     Record
		params     []byte
		result     []byte
		finishedAt *time.Time
	)
	if err := rows.Scan(
		&record.ID, &record.OwnerID, &record.Kind, &record.State, &record.Pool,
		&record.UploadID, &record.JobID,
		&params, &result, &record.Error,
		&record.ExternalTaskID, &record.Attempts,
		&record.CreatedAt, &record.UpdatedAt, &finishedAt,
	); err != nil {
		return Record{}, err
	}
	if err := json.Unmarshal(params, &record.Params); err != nil {
		return Record{}, fmt.Errorf("mediatasks: unreadable params on %s: %w", record.ID, err)
	}
	if err := json.Unmarshal(result, &record.Result); err != nil {
		return Record{}, fmt.Errorf("mediatasks: unreadable result on %s: %w", record.ID, err)
	}
	if finishedAt != nil {
		record.FinishedAt = *finishedAt
	}
	return record, nil
}

func orEmpty(values map[string]any) map[string]any {
	if values == nil {
		return map[string]any{}
	}
	return values
}
