package jobs

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"

	"github.com/DairoJunior/hidevideo/go/internal/ids"
	"github.com/jackc/pgx/v5"
)

// Snapshot is a job as a reader sees it: the row joined with its result
// artifact, which is what backend/storage/job_repository.py::_load builds.
//
// Deliberately read-only and separate from the write path above. The callbacks
// mutate narrow slices of a job under a lock; this reads the whole thing for
// /api/status, /api/results and the progress streams.
type Snapshot struct {
	ID       string
	OwnerID  string
	UploadID string
	State    string

	Percent         int
	Stage           string
	Message         string
	ProcessedFrames int
	TotalFrames     int

	// Error is job.error in Python — nil when the job has not failed, which is
	// distinguishable from an empty message and is serialised as null.
	Error *string

	// Results is job_results.payload with schema_version stripped, and nil when
	// there is no artifact yet or the payload was empty. Python collapses an
	// empty dict to None and the client checks for it.
	Results map[string]any

	// ResultObjectKey is where the finished media actually lives. Empty until
	// a worker reports a completion, and the only thing the export routes need
	// in order to hand a client a signed URL for it.
	ResultObjectKey string
}

// Terminal reports whether the job has stopped moving, so a progress stream
// knows to close rather than wait for an update that will never come.
//
// Three states, matching the Python WebSocket loop, which breaks on exactly
// these (`backend/api/websocket_progress.py`). interrupted/expired/cancelled
// are terminal in the schema but that loop never broke on them, and closing
// early on a state the client does not expect would be a behaviour change
// rather than a fix.
//
// `blocked` was missing here, and it is a state the deployed system produces
// today: HV5's content screening refuses some media outright and the
// Postgres-lease worker records it (`backend/workers/runner.py` →
// `block_owned`). A watcher on this stream then waited for an update that was
// never coming — the row had already reached its terminal state — while the
// same job watched through Python's loop closed correctly. The stream is the
// SPA's only view of a job, so "not terminal" reads to a user as a job that
// hangs at whatever percentage it stopped at.
func (s Snapshot) Terminal() bool {
	return s.State == "completed" || s.State == "failed" || s.State == "blocked"
}

// Get loads one job. Returns ErrNotFound for both a missing row and a
// malformed id — the caller turns either into the same 404 an unauthorised
// reader gets, so an id cannot be probed.
func (s *Store) Get(ctx context.Context, jobID string) (Snapshot, error) {
	var snapshot Snapshot
	if !ids.IsUUID(jobID) {
		return snapshot, ErrNotFound
	}

	var (
		stage, message *string
		processed      *int
		total          *int
		payload        []byte
	)
	// Left join: a job that has not finished has no job_results row, and an
	// inner join would make it look missing.
	err := s.pool.QueryRow(ctx, `
		select j.id, j.owner_id, j.upload_id, j.state, j.progress_percent,
		       j.stage, j.message, j.processed_frames, j.total_frames,
		       j.error_summary, r.payload, coalesce(r.object_key, '')
		  from hidevideo.jobs j
		  left join hidevideo.job_results r on r.job_id = j.id
		 where j.id = $1`, jobID).Scan(
		&snapshot.ID, &snapshot.OwnerID, &snapshot.UploadID, &snapshot.State,
		&snapshot.Percent, &stage, &message, &processed, &total,
		&snapshot.Error, &payload, &snapshot.ResultObjectKey)
	if errors.Is(err, pgx.ErrNoRows) {
		return Snapshot{}, ErrNotFound
	}
	if err != nil {
		return Snapshot{}, err
	}

	// The columns are nullable; Python coerces each to its empty value.
	snapshot.Stage = deref(stage)
	snapshot.Message = deref(message)
	snapshot.ProcessedFrames = derefInt(processed)
	snapshot.TotalFrames = derefInt(total)

	if len(payload) > 0 {
		// UseNumber keeps every number exactly as it was stored instead of
		// routing it through float64. Two reasons, both real: the stored
		// payload writes 0.0 and 10.0 where Go's encoder would re-emit 0 and
		// 10, which shows up as a difference when the two stacks' responses
		// are compared; and a float64 silently loses precision above 2^53,
		// which an integer byte count in a result payload can reach.
		decoder := json.NewDecoder(bytes.NewReader(payload))
		decoder.UseNumber()
		var results map[string]any
		if err := decoder.Decode(&results); err != nil {
			return Snapshot{}, err
		}
		// An internal versioning field, not something a client should see or
		// that Python has ever sent.
		delete(results, "schema_version")
		if len(results) > 0 {
			snapshot.Results = results
		}
	}
	return snapshot, nil
}

// VisibleTo enforces per-user access. Admins see every job; everyone else sees
// only their own.
//
// The caller must answer 404 rather than 403 when this is false: a 403 would
// confirm the job exists, which is enough to enumerate other users' work.
func (s Snapshot) VisibleTo(userID string, isAdmin bool) bool {
	return isAdmin || s.OwnerID == userID
}

func deref(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}

func derefInt(value *int) int {
	if value == nil {
		return 0
	}
	return *value
}
