package httpapi

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"strings"

	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/progress"
)

// JobWriter is the job-state surface the worker callbacks need. Interface so
// the handlers can be tested without a database.
type JobWriter interface {
	RecordProgress(ctx context.Context, jobID, workerID string, percent int, stage string) (jobs.Outcome, error)
	Complete(ctx context.Context, jobID, workerID string, result jobs.Result) (jobs.Outcome, error)
	Fail(ctx context.Context, jobID, workerID, reason string) (jobs.Outcome, error)
}

// maxCallbackBody bounds a worker's request. The completion payload carries
// classification summaries, which are small; anything near this is a bug or an
// attack, and reading it unbounded would be a cheap way to exhaust memory.
const maxCallbackBody = 512 << 10 // 512 KiB

// registerInternalRoutes mounts the endpoints engine/worker_tasks.py posts to.
//
// These are the counterpart to HttpCallbackProgressSink: workers hold no
// database credentials, so this is how job state actually gets written. They
// are not part of the public API and must never be exposed through the edge
// router — only the worker platform should reach them.
func (s *Server) registerInternalRoutes(mux *http.ServeMux) {
	mux.Handle("POST /internal/jobs/{id}/progress", s.requireInternalToken(http.HandlerFunc(s.handleJobProgress)))
	mux.Handle("POST /internal/jobs/{id}/complete", s.requireInternalToken(http.HandlerFunc(s.handleJobComplete)))
	mux.Handle("POST /internal/jobs/{id}/fail", s.requireInternalToken(http.HandlerFunc(s.handleJobFail)))
}

// requireInternalToken authenticates a worker by shared secret.
//
// Fails closed when no token is configured: an unauthenticated write path into
// job state is worse than the endpoint being unavailable, so a missing secret
// disables the route rather than allowing everything through.
func (s *Server) requireInternalToken(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if s.cfg.InternalToken == "" {
			s.log.Error("internal callback rejected: HIDEVIDEO_INTERNAL_API_TOKEN is not set")
			writeError(w, http.StatusServiceUnavailable, "internal_api_disabled",
				"Worker callbacks are not configured.")
			return
		}

		presented := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
		// Constant-time compare so a wrong token cannot be recovered by timing.
		if subtle.ConstantTimeCompare([]byte(presented), []byte(s.cfg.InternalToken)) != 1 {
			writeError(w, http.StatusUnauthorized, "unauthorized", "Invalid worker credentials.")
			return
		}
		next.ServeHTTP(w, r)
	})
}

// progressRequest matches HttpCallbackProgressSink.progress. Percent arrives as
// a JSON number that may be fractional (the pipeline reports floats), so it is
// decoded as a float and truncated the way Python's int() does.
type progressRequest struct {
	WorkerID string  `json:"worker_id"`
	Percent  float64 `json:"percent"`
	Stage    string  `json:"stage"`
}

func (s *Server) handleJobProgress(w http.ResponseWriter, r *http.Request) {
	var body progressRequest
	if !decodeBody(w, r, &body) {
		return
	}
	outcome, err := s.jobs.RecordProgress(r.Context(), r.PathValue("id"),
		body.WorkerID, int(body.Percent), body.Stage)
	s.writeOutcome(w, r, "progress", outcome, err)
}

// completeRequest matches HttpCallbackProgressSink.report_completion.
type completeRequest struct {
	WorkerID  string         `json:"worker_id"`
	ObjectKey string         `json:"object_key"`
	ByteSize  int64          `json:"byte_size"`
	Checksum  string         `json:"checksum"`
	Payload   map[string]any `json:"payload"`
}

func (s *Server) handleJobComplete(w http.ResponseWriter, r *http.Request) {
	var body completeRequest
	if !decodeBody(w, r, &body) {
		return
	}
	outcome, err := s.jobs.Complete(r.Context(), r.PathValue("id"), body.WorkerID, jobs.Result{
		ObjectKey: body.ObjectKey,
		// The worker does not know which bucket the control plane is
		// configured against, so the backend label is recorded here rather
		// than taken from the request.
		StorageBackend: s.cfg.ObjectStorageBackend,
		ByteSize:       body.ByteSize,
		Checksum:       body.Checksum,
		Payload:        body.Payload,
	})
	s.writeOutcome(w, r, "complete", outcome, err)
}

// failRequest matches HttpCallbackProgressSink.report_failure.
type failRequest struct {
	WorkerID string `json:"worker_id"`
	Error    string `json:"error"`
}

func (s *Server) handleJobFail(w http.ResponseWriter, r *http.Request) {
	var body failRequest
	if !decodeBody(w, r, &body) {
		return
	}
	outcome, err := s.jobs.Fail(r.Context(), r.PathValue("id"), body.WorkerID, body.Error)
	s.writeOutcome(w, r, "fail", outcome, err)
}

// outcomeResponse tells the worker what happened. `applied: false` means the
// job was already terminal and the callback was ignored — a retry, not a
// failure, so it is still a 200.
type outcomeResponse struct {
	Applied  bool   `json:"applied"`
	State    string `json:"state"`
	Progress int    `json:"progress"`
}

func (s *Server) writeOutcome(w http.ResponseWriter, r *http.Request, kind string, outcome jobs.Outcome, err error) {
	switch {
	case errors.Is(err, jobs.ErrNotFound):
		writeError(w, http.StatusNotFound, "job_not_found", "No such job.")
		return
	case err != nil:
		s.log.Error("worker callback failed",
			slog.String("callback", kind),
			slog.String("job_id", r.PathValue("id")),
			slog.String("error", err.Error()))
		writeError(w, http.StatusInternalServerError, "write_failed",
			"Could not record the job update.")
		return
	}

	if !outcome.Applied {
		s.log.Info("worker callback ignored for a finished job",
			slog.String("callback", kind),
			slog.String("job_id", r.PathValue("id")),
			slog.String("state", outcome.State))
	} else if s.progress != nil {
		// The write is committed, so every stream watching this job can read
		// the new state. This is what makes progress arrive the moment a
		// worker reports it instead of on the next poll.
		s.progress.Publish(progress.Signal{JobID: r.PathValue("id")})
	}
	writeJSON(w, http.StatusOK, outcomeResponse{
		Applied:  outcome.Applied,
		State:    outcome.State,
		Progress: outcome.Progress,
	})
}

func decodeBody(w http.ResponseWriter, r *http.Request, target any) bool {
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, maxCallbackBody))
	// Reject unknown fields: a worker and this server disagreeing about the
	// callback shape should be loud, not silently dropped.
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_body", "Request body is not valid JSON.")
		return false
	}
	return true
}

type errorResponse struct {
	Error   string `json:"error"`
	Message string `json:"message"`
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, errorResponse{Error: code, Message: message})
}
