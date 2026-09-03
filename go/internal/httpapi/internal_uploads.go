package httpapi

import (
	"context"
	"log/slog"
	"net/http"

	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

// UploadValidator is the verdict surface a validation worker reports to.
//
// Separate from the multipart service because these are not user requests:
// they come from a worker holding a shared secret, not a session, and they are
// the only way an upload becomes usable.
type UploadValidator interface {
	MarkAvailable(ctx context.Context, uploadID string, verdict uploads.Verdict) (bool, error)
	MarkValidationFailed(ctx context.Context, uploadID, reason string) (bool, error)
}

// registerInternalUploadRoutes mounts the callbacks engine/worker_tasks.py's
// validate_upload posts to. Same shared-secret gate as the job callbacks, and
// like them they must never be reachable through the public edge.
func (s *Server) registerInternalUploadRoutes(mux *http.ServeMux) {
	if s.validator == nil {
		return
	}
	mux.Handle("POST /internal/uploads/{id}/validated",
		s.requireInternalToken(http.HandlerFunc(s.handleUploadValidated)))
	mux.Handle("POST /internal/uploads/{id}/rejected",
		s.requireInternalToken(http.HandlerFunc(s.handleUploadRejected)))
}

// validatedRequest matches UploadValidationCallback.validated. media_facts is
// whatever the probe produced — width, height, fps, duration for a video — and
// is stored as given, because the pipeline is what reads it.
type validatedRequest struct {
	WorkerID   string         `json:"worker_id"`
	ByteSize   int64          `json:"byte_size"`
	Checksum   string         `json:"checksum"`
	MediaFacts map[string]any `json:"media_facts"`
}

func (s *Server) handleUploadValidated(w http.ResponseWriter, r *http.Request) {
	var body validatedRequest
	if !decodeBody(w, r, &body) {
		return
	}
	uploadID := r.PathValue("id")

	applied, err := s.validator.MarkAvailable(r.Context(), uploadID, uploads.Verdict{
		ByteSize:   body.ByteSize,
		Checksum:   body.Checksum,
		MediaFacts: body.MediaFacts,
	})
	s.writeVerdict(w, "validated", uploadID, body.WorkerID, applied, err)
}

type rejectedRequest struct {
	WorkerID string `json:"worker_id"`
	Reason   string `json:"reason"`
}

func (s *Server) handleUploadRejected(w http.ResponseWriter, r *http.Request) {
	var body rejectedRequest
	if !decodeBody(w, r, &body) {
		return
	}
	uploadID := r.PathValue("id")

	applied, err := s.validator.MarkValidationFailed(r.Context(), uploadID, body.Reason)
	if applied {
		// Worth a line: a rejected upload is a user whose file did not make it,
		// and the reason is the only record of why.
		s.log.Info("upload rejected by validation",
			slog.String("upload_id", uploadID),
			slog.String("worker_id", body.WorkerID),
			slog.String("reason", body.Reason))
	}
	s.writeVerdict(w, "rejected", uploadID, body.WorkerID, applied, err)
}

// writeVerdict answers the worker.
//
// `applied: false` means the upload had already left the unverified state — a
// retried callback, which Beam produces whenever a verdict's post did not
// land. It is a 200: the worker's job is done either way, and an error would
// make it retry forever.
func (s *Server) writeVerdict(w http.ResponseWriter, kind, uploadID, workerID string, applied bool, err error) {
	if err != nil {
		s.log.Error("could not record a validation verdict",
			slog.String("verdict", kind),
			slog.String("upload_id", uploadID),
			slog.String("worker_id", workerID),
			slog.String("error", err.Error()))
		writeError(w, http.StatusInternalServerError, "write_failed",
			"Could not record the validation verdict.")
		return
	}
	if !applied {
		s.log.Info("validation verdict ignored for an upload that had already moved on",
			slog.String("verdict", kind), slog.String("upload_id", uploadID))
	}
	writeJSON(w, http.StatusOK, verdictResponse{Applied: applied})
}

type verdictResponse struct {
	Applied bool `json:"applied"`
}
