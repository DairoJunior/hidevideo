package jobs

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/ids"
	"github.com/jackc/pgx/v5"
)

// Summary is a job as the history screens see it: enough to list it, say what
// it was, and say whether its output still exists.
//
// Separate from Snapshot, which is the watching-one-job view. The two overlap
// on state and little else — a list needs the filename and the module, and has
// no use for frame counts or the result payload, which is the expensive half.
type Summary struct {
	ID       string
	OwnerID  string
	ModuleID string
	State    string
	Percent  int

	// Filename and Kind come from the upload the job ran on. Empty only if
	// that row has been deleted out from under the job.
	Filename string
	Kind     string

	QueuedAt    time.Time
	StartedAt   *time.Time
	CompletedAt *time.Time

	// ArtifactState is "" until a worker reports a result; otherwise one of
	// available / expired / deleted / missing. ExpiresAt is when the media
	// goes, and is nil for a local run that never had a retention clock.
	ArtifactState string
	ExpiresAt     *time.Time

	Error *string
}

// Expired reports whether the media is gone while the record remains — the
// state the history screen draws differently, because the parameters can still
// be reused even though there is nothing left to download.
//
// Two ways to be gone, and the second is the one that bites. `artifact_state`
// only reaches "expired" when something explicitly deletes the job
// (job_repository.py::delete); nothing sweeps rows whose retention deadline has
// simply passed, even though `ix_job_results_expiry` is indexed for exactly
// that query. So a row can sit at "available" with an `expires_at` days in the
// past — which is what the local stack shows — and a screen trusting the state
// column alone offers a download for an object that may already be collected.
//
// Takes the clock rather than reading it, so the boundary is testable and so a
// list cannot disagree with itself halfway down the page.
func (s Summary) Expired(now time.Time) bool {
	if s.ArtifactState == "expired" || s.ArtifactState == "deleted" {
		return true
	}
	return s.ExpiresAt != nil && now.After(*s.ExpiresAt)
}

// VisibleTo mirrors Snapshot.VisibleTo, and exists for the same reason: the
// caller must answer 404 rather than 403, or an id becomes probeable.
func (s Summary) VisibleTo(userID string, isAdmin bool) bool {
	return isAdmin || s.OwnerID == userID
}

// Detail is one job's summary plus the configuration it ran with, which is
// what lets a finished job be repeated and what the parameters panel reads.
type Detail struct {
	Summary
	Config map[string]any
}

// Counts are the totals behind the history screen's stat row. Computed in the
// database rather than from a page of results: the page is 25 rows and the
// answer is about all of them.
type Counts struct {
	Total int `json:"total"`
	// Active is pending plus processing — the two states that are still moving.
	Active    int `json:"active"`
	ThisMonth int `json:"this_month"`
}

// listColumns is shared by List and GetDetail so the two cannot drift on what
// a Summary is made of.
const listColumns = `
	j.id, j.owner_id, j.module_id, j.state, j.progress_percent, j.error_summary,
	coalesce(u.original_filename, ''), coalesce(u.kind, ''),
	j.queued_at, j.started_at, j.completed_at,
	coalesce(r.artifact_state, ''), r.expires_at`

const listJoins = `
	  from hidevideo.jobs j
	  left join hidevideo.uploads u on u.id = j.upload_id
	  left join hidevideo.job_results r on r.job_id = j.id`

func scanSummary(row pgx.Row) (Summary, error) {
	var s Summary
	err := row.Scan(
		&s.ID, &s.OwnerID, &s.ModuleID, &s.State, &s.Percent, &s.Error,
		&s.Filename, &s.Kind,
		&s.QueuedAt, &s.StartedAt, &s.CompletedAt,
		&s.ArtifactState, &s.ExpiresAt)
	return s, err
}

// MaxPageSize bounds what a caller may ask for in one request. A person's own
// history is small, and an unbounded limit is a way to make the database do
// arbitrary work on request.
const MaxPageSize = 100

// DefaultPageSize is what an unspecified or unusable limit becomes.
const DefaultPageSize = 25

// pageBounds clamps the paging arguments.
//
// Out of range becomes the default rather than an error: these arrive from a
// query string, and a hand-edited URL asking for a million rows should get a
// page, not a 400 — but it must not get a million rows, which is why the
// ceiling is not negotiable. Extracted so the ceiling is testable without a
// database, since it is the part that decides how much work a request costs.
func pageBounds(limit, offset int) (int, int) {
	if limit <= 0 || limit > MaxPageSize {
		limit = DefaultPageSize
	}
	if offset < 0 {
		offset = 0
	}
	return limit, offset
}

// List returns one page of a user's jobs, newest first.
//
// Ordered by queued_at with the id as a tiebreak: two jobs submitted in the
// same transaction share a timestamp, and without the second key their order
// varies between calls, which makes an offset page drop or repeat a row.
func (s *Store) List(ctx context.Context, ownerID string, limit, offset int) ([]Summary, error) {
	if !ids.IsUUID(ownerID) {
		return nil, ErrNotFound
	}
	limit, offset = pageBounds(limit, offset)

	rows, err := s.pool.Query(ctx, `
		select`+listColumns+listJoins+`
		 where j.owner_id = $1
		 order by j.queued_at desc, j.id desc
		 limit $2 offset $3`, ownerID, limit, offset)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	// Non-nil so an empty history serialises as [] rather than null.
	summaries := make([]Summary, 0, limit)
	for rows.Next() {
		summary, err := scanSummary(rows)
		if err != nil {
			return nil, err
		}
		summaries = append(summaries, summary)
	}
	return summaries, rows.Err()
}

// CountFor totals a user's jobs for the stat row.
func (s *Store) CountFor(ctx context.Context, ownerID string) (Counts, error) {
	var counts Counts
	if !ids.IsUUID(ownerID) {
		return counts, ErrNotFound
	}
	err := s.pool.QueryRow(ctx, `
		select count(*),
		       count(*) filter (where state in ('pending', 'processing')),
		       count(*) filter (where queued_at >= date_trunc('month', now()))
		  from hidevideo.jobs
		 where owner_id = $1`, ownerID).Scan(&counts.Total, &counts.Active, &counts.ThisMonth)
	return counts, err
}

// GetDetail loads one job's summary and the config it ran with.
//
// Returns ErrNotFound for a malformed id as well as a missing row, so that a
// caller answering 404 does not have to tell the two apart.
func (s *Store) GetDetail(ctx context.Context, jobID string) (Detail, error) {
	if !ids.IsUUID(jobID) {
		return Detail{}, ErrNotFound
	}

	var (
		detail Detail
		raw    []byte
	)
	row := s.pool.QueryRow(ctx, `
		select`+listColumns+`, j.config`+listJoins+`
		 where j.id = $1`, jobID)

	err := row.Scan(
		&detail.ID, &detail.OwnerID, &detail.ModuleID, &detail.State, &detail.Percent, &detail.Error,
		&detail.Filename, &detail.Kind,
		&detail.QueuedAt, &detail.StartedAt, &detail.CompletedAt,
		&detail.ArtifactState, &detail.ExpiresAt, &raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return Detail{}, ErrNotFound
	}
	if err != nil {
		return Detail{}, err
	}

	if len(raw) > 0 {
		// UseNumber for the same reason Get has it: the stored payload holds
		// numbers as written, and routing them through float64 both changes
		// how they re-serialise and loses precision past 2^53.
		decoder := json.NewDecoder(bytes.NewReader(raw))
		decoder.UseNumber()
		var config map[string]any
		if err := decoder.Decode(&config); err != nil {
			return Detail{}, err
		}
		// Internal bookkeeping the client has never been sent.
		delete(config, "schema_version")
		if len(config) > 0 {
			detail.Config = config
		}
	}
	return detail, nil
}
