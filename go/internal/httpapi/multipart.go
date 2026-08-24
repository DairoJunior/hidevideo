package httpapi

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"regexp"
	"unicode/utf8"

	"github.com/DairoJunior/hidevideo/go/internal/multipart"
	"github.com/DairoJunior/hidevideo/go/internal/objectstore"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

// MultipartService is the upload orchestration the routes drive.
type MultipartService interface {
	Start(ctx context.Context, ownerID, filename string, size int64, mediaType, kind, idempotencyKey string) (multipart.View, error)
	Status(ctx context.Context, uploadID, ownerID string) (multipart.View, error)
	SignParts(ctx context.Context, uploadID, ownerID string, partNumbers []int) ([]multipart.SignedPart, error)
	Complete(ctx context.Context, uploadID, ownerID string, parts []objectstore.Part) (uploads.Record, error)
	Abort(ctx context.Context, uploadID, ownerID string) (bool, error)
}

func (s *Server) registerMultipartRoutes(mux *http.ServeMux) {
	if s.multipart == nil {
		// Direct upload is a feature flag on the Python side too; without a
		// bucket configured the routes must not exist rather than fail oddly.
		return
	}
	mux.Handle("POST /api/multipart/start", s.requireUser(http.HandlerFunc(s.handleMultipartStart)))
	mux.Handle("GET /api/multipart/{upload_id}", s.requireUser(http.HandlerFunc(s.handleMultipartStatus)))
	mux.Handle("POST /api/multipart/{upload_id}/parts/sign", s.requireUser(http.HandlerFunc(s.handleMultipartSign)))
	mux.Handle("POST /api/multipart/{upload_id}/complete", s.requireUser(http.HandlerFunc(s.handleMultipartComplete)))
	mux.Handle("DELETE /api/multipart/{upload_id}", s.requireUser(http.HandlerFunc(s.handleMultipartAbort)))
}

// startRequest matches StartMultipartRequest in routes_multipart_upload.py.
type startRequest struct {
	Filename       string `json:"filename"`
	Size           int64  `json:"size"`
	MediaType      string `json:"media_type"`
	Kind           string `json:"kind"`
	IdempotencyKey string `json:"idempotency_key"`
}

// idempotencyPattern and the size ceiling are enforced here rather than in the
// service because pydantic enforces them on StartMultipartRequest — which
// means the Python route answers 422 for them, before any business rule runs.
// The service checks them again; this is about matching the status code a
// client sees.
var idempotencyPattern = regexp.MustCompile(`^[A-Za-z0-9._:-]{8,128}$`)

func (b startRequest) validate(maxBytes int64) string {
	if n := utf8.RuneCountInString(b.Filename); n < 1 || n > 512 {
		return "filename must be between 1 and 512 characters"
	}
	// The ceiling is the video maximum whatever the kind, as the pydantic
	// model has it; the per-kind image limit is a business rule and stays in
	// the service, where it answers 400.
	if b.Size <= 0 || b.Size > maxBytes {
		return fmt.Sprintf("size must be between 1 and %d", maxBytes)
	}
	if utf8.RuneCountInString(b.MediaType) > 128 {
		return "media_type must be at most 128 characters"
	}
	if b.Kind != "video" && b.Kind != "image" {
		return "kind must be video or image"
	}
	if !idempotencyPattern.MatchString(b.IdempotencyKey) {
		return "idempotency_key must be 8 to 128 characters of A-Z a-z 0-9 . _ : -"
	}
	return ""
}

// viewResponse is the shape both start and status return, matching
// routes_multipart_upload.py::_public_start.
type viewResponse struct {
	UploadID       string          `json:"upload_id"`
	PartSize       int64           `json:"part_size"`
	ExpectedParts  int             `json:"expected_parts"`
	CompletedParts []completedPart `json:"completed_parts"`
	State          string          `json:"state"`

	// The verdict, once a worker has produced one. The client polls this
	// endpoint after completing an upload, so both outcomes have to be
	// readable here — omitted while there is nothing to say.
	MediaInfo       map[string]any `json:"media_info,omitempty"`
	ValidationError string         `json:"validation_error,omitempty"`
}

// completedPart mirrors the dict object_store.py::list_uploaded_parts builds;
// the resumable client reads part_number and etag from it.
type completedPart struct {
	PartNumber int    `json:"part_number"`
	ETag       string `json:"etag"`
	Size       int64  `json:"size"`
}

func viewPayload(view multipart.View) viewResponse {
	parts := make([]completedPart, 0, len(view.CompletedParts))
	for _, part := range view.CompletedParts {
		parts = append(parts, completedPart{
			PartNumber: part.PartNumber, ETag: part.ETag, Size: part.Size,
		})
	}
	response := viewResponse{
		UploadID: view.UploadID, PartSize: view.PartSize,
		ExpectedParts: view.ExpectedParts, CompletedParts: parts, State: view.State,
		ValidationError: view.ValidationError,
	}
	if len(view.MediaFacts) > 0 {
		response.MediaInfo = view.MediaFacts
	}
	return response
}

func (s *Server) handleMultipartStart(w http.ResponseWriter, r *http.Request) {
	var body startRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	if problem := body.validate(s.cfg.Uploads.MaxVideoBytes); problem != "" {
		writeDetail(w, http.StatusUnprocessableEntity, problem)
		return
	}

	view, err := s.multipart.Start(r.Context(), currentUser(r).ID,
		body.Filename, body.Size, body.MediaType, body.Kind, body.IdempotencyKey)
	if err != nil {
		s.writeMultipartError(w, r, "start", err)
		return
	}
	writeJSON(w, http.StatusOK, viewPayload(view))
}

func (s *Server) handleMultipartStatus(w http.ResponseWriter, r *http.Request) {
	view, err := s.multipart.Status(r.Context(), r.PathValue("upload_id"), currentUser(r).ID)
	if err != nil {
		s.writeMultipartError(w, r, "status", err)
		return
	}
	writeJSON(w, http.StatusOK, viewPayload(view))
}

type signRequest struct {
	PartNumbers []int `json:"part_numbers"`
}

type signedPartResponse struct {
	PartNumber int    `json:"part_number"`
	URL        string `json:"url"`
	ExpiresIn  int    `json:"expires_in"`
}

type signResponse struct {
	Parts []signedPartResponse `json:"parts"`
}

func (s *Server) handleMultipartSign(w http.ResponseWriter, r *http.Request) {
	var body signRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	// Bounded like the pydantic model: a client asks for the parts it is about
	// to upload concurrently, not for all ten thousand at once.
	if len(body.PartNumbers) < 1 || len(body.PartNumbers) > 64 {
		writeDetail(w, http.StatusUnprocessableEntity,
			"part_numbers must contain between 1 and 64 entries")
		return
	}

	signed, err := s.multipart.SignParts(r.Context(),
		r.PathValue("upload_id"), currentUser(r).ID, body.PartNumbers)
	if err != nil {
		s.writeMultipartError(w, r, "sign", err)
		return
	}

	parts := make([]signedPartResponse, 0, len(signed))
	for _, part := range signed {
		parts = append(parts, signedPartResponse{
			PartNumber: part.PartNumber, URL: part.URL, ExpiresIn: part.ExpiresIn,
		})
	}
	writeJSON(w, http.StatusOK, signResponse{Parts: parts})
}

type completePart struct {
	PartNumber int    `json:"part_number"`
	ETag       string `json:"etag"`
}

type completeRequestBody struct {
	Parts []completePart `json:"parts"`
}

// completeResponse matches what the Python route returned, with one change
// that is unavoidable: media_info is empty here.
//
// The probe now runs on a worker, so the facts do not exist yet when this
// answers. `state` reports where the upload really is — uploaded_unverified —
// and the client waits for it to become available. Keeping the field means a
// client that reads it gets null rather than a missing key.
type completeResponse struct {
	UploadID  string         `json:"upload_id"`
	State     string         `json:"state"`
	Size      int64          `json:"size"`
	MediaInfo map[string]any `json:"media_info"`
}

func (s *Server) handleMultipartComplete(w http.ResponseWriter, r *http.Request) {
	var body completeRequestBody
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	// Bounded like the pydantic model: an upload has at most ten thousand
	// parts, and a list longer than that is not a real one.
	if len(body.Parts) < 1 || len(body.Parts) > 10000 {
		writeDetail(w, http.StatusUnprocessableEntity,
			"parts must contain between 1 and 10000 entries")
		return
	}

	parts := make([]objectstore.Part, 0, len(body.Parts))
	for _, part := range body.Parts {
		parts = append(parts, objectstore.Part{PartNumber: part.PartNumber, ETag: part.ETag})
	}

	record, err := s.multipart.Complete(r.Context(),
		r.PathValue("upload_id"), currentUser(r).ID, parts)
	if errors.Is(err, multipart.ErrValidationNotStarted) {
		// The object is assembled and recorded; only the verdict request did
		// not go out. The sweep will ask again, so this is a normal response
		// with the upload sitting unverified — not a failure.
		s.log.Warn("upload assembled but validation was not dispatched",
			slog.String("upload_id", record.UploadID))
	} else if err != nil {
		s.writeMultipartError(w, r, "complete", err)
		return
	}

	writeJSON(w, http.StatusOK, completeResponse{
		UploadID: record.UploadID,
		State:    record.MultipartState,
		Size:     record.Size,
		// Deliberately empty: the probe has not run yet.
		MediaInfo: map[string]any{},
	})
}

func (s *Server) handleMultipartAbort(w http.ResponseWriter, r *http.Request) {
	ok, err := s.multipart.Abort(r.Context(), r.PathValue("upload_id"), currentUser(r).ID)
	if err != nil {
		s.writeMultipartError(w, r, "abort", err)
		return
	}
	writeJSON(w, http.StatusOK, okResponse{OK: ok})
}

// writeMultipartError maps a failure to the status and PT-BR message the
// Python routes return, so the existing client behaves the same — in
// particular frontend/js/multipart-upload.js falls back to the legacy upload
// path on a 503 and on nothing else.
func (s *Server) writeMultipartError(w http.ResponseWriter, r *http.Request, operation string, err error) {
	switch {
	case errors.Is(err, uploads.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "Upload nao encontrado")

	case errors.Is(err, uploads.ErrIdempotencyConflict),
		errors.Is(err, uploads.ErrTooManyIncomplete),
		errors.Is(err, uploads.ErrStorageQuota),
		errors.Is(err, multipart.ErrRejected),
		errors.Is(err, multipart.ErrNotUploadable),
		errors.Is(err, objectstore.ErrInvalidKey):
		// Python surfaces str(exc) for a ValueError; these carry the same
		// information and are safe to show.
		writeDetail(w, http.StatusBadRequest, err.Error())

	default:
		// Anything else is the bucket or the database being unavailable. 503
		// specifically, because that is the status the browser client treats
		// as "fall back to the legacy upload" — a 500 would fail the upload
		// outright instead.
		s.log.Error("multipart operation failed",
			slog.String("operation", operation),
			slog.String("upload_id", r.PathValue("upload_id")),
			slog.String("error", err.Error()))
		writeDetail(w, http.StatusServiceUnavailable,
			"Armazenamento temporariamente indisponivel")
	}
}
