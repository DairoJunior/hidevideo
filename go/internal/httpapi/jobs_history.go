package httpapi

import (
	"errors"
	"log/slog"
	"net/http"
	"strconv"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/labels"
)

// registerJobHistoryRoutes mounts the two surfaces the history screens read.
//
// Neither existed in the Python app, so neither has a payload to stay
// compatible with — which is why these are shaped for the client that reads
// them rather than for parity, and why the percentages here are plain integers
// instead of the "30.0" that /api/status still emits.
func (s *Server) registerJobHistoryRoutes(mux *http.ServeMux) {
	mux.Handle("GET /api/jobs", s.requireUser(http.HandlerFunc(s.handleJobList)))
	mux.Handle("GET /api/jobs/{job_id}", s.requireUser(http.HandlerFunc(s.handleJobDetail)))
}

// jobSummary is one row of the history.
//
// module_id is sent as stored. It is not one of the masked names — the label
// table covers models and techniques, not the product's own module ids, and
// the client is already told which modules it may use by /api/config-schema.
// What a module is *called* is role-dependent and comes from that schema; this
// only says which one ran.
type jobSummary struct {
	JobID    string `json:"job_id"`
	ModuleID string `json:"module_id"`
	Status   string `json:"status"`
	Percent  int    `json:"percent"`

	Filename string `json:"filename"`
	Kind     string `json:"kind"`

	QueuedAt    time.Time  `json:"queued_at"`
	StartedAt   *time.Time `json:"started_at"`
	CompletedAt *time.Time `json:"completed_at"`

	// ArtifactState is "" while no result row exists yet. Expired is derived
	// rather than left to the client, so "the media is gone" is decided in one
	// place instead of by each screen comparing states it has to know about.
	ArtifactState string     `json:"artifact_state"`
	ExpiresAt     *time.Time `json:"expires_at"`
	Expired       bool       `json:"expired"`

	Error *string `json:"error"`
}

type jobListPayload struct {
	Jobs   []jobSummary `json:"jobs"`
	Counts jobs.Counts  `json:"counts"`
}

type jobDetailPayload struct {
	jobSummary
	// Config is what the job ran with, so it can be read back and repeated.
	// Sanitised for a non-admin: the values are the wire contract and safe,
	// but a free-text field can hold anything a person typed.
	Config any `json:"config"`
}

func summaryPayload(summary jobs.Summary, isAdmin bool, now time.Time) jobSummary {
	return jobSummary{
		JobID:         summary.ID,
		ModuleID:      summary.ModuleID,
		Status:        summary.State,
		Percent:       summary.Percent,
		Filename:      summary.Filename,
		Kind:          summary.Kind,
		QueuedAt:      summary.QueuedAt,
		StartedAt:     summary.StartedAt,
		CompletedAt:   summary.CompletedAt,
		ArtifactState: summary.ArtifactState,
		ExpiresAt:     summary.ExpiresAt,
		Expired:       summary.Expired(now),
		Error:         maskError(summary.Error, isAdmin),
	}
}

// queryInt reads a bounded integer query parameter, falling back to the
// default rather than refusing: a hand-edited URL should not be an error page.
func queryInt(r *http.Request, name string, fallback int) int {
	raw := r.URL.Query().Get(name)
	if raw == "" {
		return fallback
	}
	value, err := strconv.Atoi(raw)
	if err != nil {
		return fallback
	}
	return value
}

// handleJobList answers with the caller's own jobs, newest first.
//
// Always the caller's own, admin included: this is the "your processing"
// screen, and an admin opening it wants their work rather than everyone's.
// Oversight of the whole queue is /api/admin/workers, which is a different
// question asked by a different screen.
func (s *Server) handleJobList(w http.ResponseWriter, r *http.Request) {
	user := currentUser(r)
	limit := queryInt(r, "limit", 25)
	offset := queryInt(r, "offset", 0)

	summaries, err := s.jobReader.List(r.Context(), user.ID, limit, offset)
	if err != nil {
		s.log.Error("could not list jobs",
			slog.String("owner_id", user.ID), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not load the jobs.")
		return
	}

	counts, err := s.jobReader.CountFor(r.Context(), user.ID)
	if err != nil {
		s.log.Error("could not count jobs",
			slog.String("owner_id", user.ID), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not load the jobs.")
		return
	}

	// One clock for the whole page, so two rows either side of the boundary
	// cannot be judged against different instants.
	isAdmin, now := user.IsAdmin(), s.now()
	payload := jobListPayload{Jobs: make([]jobSummary, 0, len(summaries)), Counts: counts}
	for _, summary := range summaries {
		payload.Jobs = append(payload.Jobs, summaryPayload(summary, isAdmin, now))
	}
	writeJSON(w, http.StatusOK, payload)
}

// handleJobDetail answers with one job, or the same 404 a stranger's job gets.
func (s *Server) handleJobDetail(w http.ResponseWriter, r *http.Request) {
	user := currentUser(r)
	jobID := r.PathValue("job_id")

	detail, err := s.jobReader.GetDetail(r.Context(), jobID)
	switch {
	case errors.Is(err, jobs.ErrNotFound):
		writeDetail(w, http.StatusNotFound, notFoundMessage(jobID))
		return
	case err != nil:
		s.log.Error("could not load job detail",
			slog.String("job_id", jobID), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not load the job.")
		return
	}

	isAdmin := user.IsAdmin()
	if !detail.VisibleTo(user.ID, isAdmin) {
		writeDetail(w, http.StatusNotFound, notFoundMessage(jobID))
		return
	}

	var config any
	if detail.Config != nil {
		config = labels.Sanitize(detail.Config, isAdmin)
	}
	writeJSON(w, http.StatusOK, jobDetailPayload{
		jobSummary: summaryPayload(detail.Summary, isAdmin, s.now()),
		Config:     config,
	})
}
