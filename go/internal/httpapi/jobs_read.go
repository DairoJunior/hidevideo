package httpapi

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"strconv"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/labels"
	"github.com/DairoJunior/hidevideo/go/internal/progress"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// JobReader is the read side of job state. Separate from JobWriter because the
// two have genuinely different callers: workers write through /internal/*,
// while these routes serve the person who submitted the job.
type JobReader interface {
	Get(ctx context.Context, jobID string) (jobs.Snapshot, error)

	// The history side of the same question: which jobs are mine, and what was
	// this one. Here rather than in an interface of their own because they are
	// the same store answering for the same person — the split that matters is
	// reader/writer, and these are reads.
	List(ctx context.Context, ownerID string, limit, offset int) ([]jobs.Summary, error)
	CountFor(ctx context.Context, ownerID string) (jobs.Counts, error)
	GetDetail(ctx context.Context, jobID string) (jobs.Detail, error)
}

// ProgressBroker fans worker callbacks out to connected streams.
type ProgressBroker interface {
	Subscribe(jobID string) (<-chan struct{}, func())
	Publish(signal progress.Signal)
}

// registerJobReadRoutes mounts the surfaces a client uses to watch its own job.
func (s *Server) registerJobReadRoutes(mux *http.ServeMux) {
	mux.Handle("GET /api/status/{job_id}", s.requireUser(http.HandlerFunc(s.handleJobStatus)))
	mux.Handle("GET /api/results/{job_id}", s.requireUser(http.HandlerFunc(s.handleJobResults)))
	s.registerJobHistoryRoutes(mux)
}

// percent renders an integer percentage the way Python renders it.
//
// job_repository.py::_load casts progress_percent to a float, so the Python
// payload carries "percent": 30.0 where Go's encoder would write 30. The two
// parse to the same number in a browser, but during the cutover an operator
// diffing the two responses should see no difference at all — a spurious diff
// is what hides a real one.
type percent int

func (p percent) MarshalJSON() ([]byte, error) {
	return []byte(strconv.Itoa(int(p)) + ".0"), nil
}

// loadVisibleJob fetches a job the caller is allowed to see.
//
// A job that does not exist and a job belonging to someone else produce the
// identical 404, with the identical message. Anything else — a 403, a different
// wording, even a different response time — lets an authenticated user
// enumerate other people's jobs by id.
func (s *Server) loadVisibleJob(w http.ResponseWriter, r *http.Request) (jobs.Snapshot, *users.User, bool) {
	user := currentUser(r)
	jobID := r.PathValue("job_id")

	snapshot, err := s.jobReader.Get(r.Context(), jobID)
	switch {
	case errors.Is(err, jobs.ErrNotFound):
		writeDetail(w, http.StatusNotFound, notFoundMessage(jobID))
		return jobs.Snapshot{}, nil, false
	case err != nil:
		s.log.Error("could not load job",
			slog.String("job_id", jobID), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not load the job.")
		return jobs.Snapshot{}, nil, false
	}

	if !snapshot.VisibleTo(user.ID, user.IsAdmin()) {
		writeDetail(w, http.StatusNotFound, notFoundMessage(jobID))
		return jobs.Snapshot{}, nil, false
	}
	return snapshot, user, true
}

// notFoundMessage matches routes_results.py's f"Job {job_id} not found".
func notFoundMessage(jobID string) string {
	return fmt.Sprintf("Job %s not found", jobID)
}

// maskError decides what a caller is told about a failure.
//
// This used to mask the model names inside the reason and pass the rest
// through, which was already stricter than the Python app of the time. Python
// has since gone further — `error_for_user` hands a regular user a whitelisted
// sentence or a generic one and never the diagnostic — and this follows it,
// because the two stacks answer the same routes during the cutover and a user
// must not learn more by being served by one than by the other.
//
// The reasoning behind the stricter rule is worth keeping: masking a reason
// like "model_artifact_missing:yolov8n.pt" leaves "model_artifact_missing:
// Modelo A", and the shape of that is informative on its own. The set of
// failure reasons a system emits is a map of how it works.
//
// Nil in, nil out: Python's routes do `error_for_user(...) if job.error else
// None`, so a job that has not failed still serialises `"error": null`.
func maskError(reason *string, isAdmin bool) *string {
	if reason == nil || *reason == "" {
		return reason
	}
	shown := labels.ErrorForUser(*reason, isAdmin)
	return &shown
}

// --- /api/status ----------------------------------------------------------

type statusProgress struct {
	Percent      percent `json:"percent"`
	Stage        string  `json:"stage"`
	FrameCurrent int     `json:"frame_current"`
	FrameTotal   int     `json:"frame_total"`
	Message      string  `json:"message"`
}

type statusPayload struct {
	JobID    string         `json:"job_id"`
	Status   string         `json:"status"`
	Progress statusProgress `json:"progress"`
	Error    *string        `json:"error"`
}

func (s *Server) handleJobStatus(w http.ResponseWriter, r *http.Request) {
	snapshot, user, ok := s.loadVisibleJob(w, r)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, statusPayloadFor(snapshot, user.IsAdmin()))
}

func statusPayloadFor(snapshot jobs.Snapshot, isAdmin bool) statusPayload {
	stage, message := labels.Progress(snapshot.Percent, snapshot.Stage, snapshot.Message, isAdmin)
	return statusPayload{
		JobID:  snapshot.ID,
		Status: snapshot.State,
		Progress: statusProgress{
			Percent:      percent(snapshot.Percent),
			Stage:        stage,
			FrameCurrent: snapshot.ProcessedFrames,
			FrameTotal:   snapshot.TotalFrames,
			Message:      message,
		},
		Error: maskError(snapshot.Error, isAdmin),
	}
}

// --- /api/results ---------------------------------------------------------

// Three shapes rather than one with optional fields, mirroring routes_results.py:
// a running job reports only how far along it is, a failed one reports why, and
// a finished one carries the artifact.
type resultsProcessing struct {
	JobID    string `json:"job_id"`
	Status   string `json:"status"`
	Progress struct {
		Percent percent `json:"percent"`
		Stage   string  `json:"stage"`
	} `json:"progress"`
}

type resultsFailed struct {
	JobID  string  `json:"job_id"`
	Status string  `json:"status"`
	Error  *string `json:"error"`
}

type resultsPayload struct {
	JobID   string `json:"job_id"`
	Status  string `json:"status"`
	Results any    `json:"results"`
}

func (s *Server) handleJobResults(w http.ResponseWriter, r *http.Request) {
	snapshot, user, ok := s.loadVisibleJob(w, r)
	if !ok {
		return
	}
	isAdmin := user.IsAdmin()

	switch snapshot.State {
	case "processing":
		stage, _ := labels.Progress(snapshot.Percent, snapshot.Stage, snapshot.Message, isAdmin)
		payload := resultsProcessing{JobID: snapshot.ID, Status: "processing"}
		payload.Progress.Percent = percent(snapshot.Percent)
		payload.Progress.Stage = stage
		writeJSON(w, http.StatusOK, payload)

	case "failed":
		writeJSON(w, http.StatusOK, resultsFailed{
			JobID: snapshot.ID, Status: "failed", Error: maskError(snapshot.Error, isAdmin),
		})

	default:
		// Every other state — including pending — reports the artifact, which
		// is null until there is one. Sanitize is what keeps model and
		// technique names out of a non-admin's copy.
		var results any
		if snapshot.Results != nil {
			results = labels.Sanitize(snapshot.Results, isAdmin)
		}
		writeJSON(w, http.StatusOK, resultsPayload{
			JobID: snapshot.ID, Status: snapshot.State, Results: results,
		})
	}
}
