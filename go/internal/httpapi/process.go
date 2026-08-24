package httpapi

import (
	"context"
	"errors"
	"log/slog"
	"net/http"

	"github.com/DairoJunior/hidevideo/go/internal/execpolicy"
	"github.com/DairoJunior/hidevideo/go/internal/jobconfig"
	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

// JobEnqueuer admits a job. Separate from JobWriter and JobReader because it
// is the only surface that takes the enqueue lock and the quotas with it.
type JobEnqueuer interface {
	Create(ctx context.Context, job jobs.NewJob, quotas jobs.Quotas) (string, error)
}

// UploadReader is how the route checks that the media exists and belongs to
// the caller.
type UploadReader interface {
	GetOwned(ctx context.Context, uploadID, ownerID string) (uploads.Record, error)
	GetAny(ctx context.Context, uploadID string) (uploads.Record, error)
}

// poolByModule routes a module to a worker profile, mirroring POOL_MODULES in
// engine/beam_app.py and the backfill in migration 0009. Recorded on the job
// now so dispatch has nothing left to decide.
var poolByModule = map[string]string{
	"hide_video_2": "cpu", "hide_image_1": "cpu", "hide_image_2": "cpu",
	"hide_video_1": "cuda", "hide_video_3": "cuda",
	"hide_video_4": "whisper",
}

func (s *Server) registerProcessRoutes(mux *http.ServeMux) {
	if s.enqueue == nil || s.uploads == nil {
		return
	}
	mux.Handle("POST /api/process", s.requireUser(http.HandlerFunc(s.handleProcess)))
}

// maxProcessBody bounds the request. Sixty short parameters is a couple of
// kilobytes; anything near this is a mistake.
const maxProcessBody = 64 << 10

type processResponse struct {
	JobID            string   `json:"job_id"`
	Status           string   `json:"status"`
	Message          string   `json:"message"`
	ExecutionRoute   string   `json:"execution_route"`
	ExecutionReasons []string `json:"execution_reasons"`
}

// routeConflict is the 409 body for a module that cannot run where it was
// asked to. FastAPI puts a whole object in `detail` here, and
// frontend/js/execution-routing.js reads `data.detail.message`, so the shape
// matters.
type routeConflict struct {
	Message  string              `json:"message"`
	Decision execpolicy.Decision `json:"decision"`
}

func (s *Server) handleProcess(w http.ResponseWriter, r *http.Request) {
	var body map[string]any
	if !decodeJSONInto(w, r, &body, maxProcessBody) {
		return
	}

	config, err := jobconfig.Build(body)
	if err != nil {
		writeDetail(w, http.StatusUnprocessableEntity, err.Error())
		return
	}

	user := currentUser(r)
	module := config.String("hide_mode")

	// Defence in depth: the frontend hides modules a user was not granted, but
	// nothing stops a request being made directly.
	if !allowedModule(user.EffectiveModules(), module) {
		writeDetail(w, http.StatusForbidden, "You do not have access to this module.")
		return
	}

	decision, err := execpolicy.Resolve(module, config.String("execution_route"))
	if err != nil {
		// Both failures are impossible after jobconfig's patterns, so this is
		// a wiring bug rather than a bad request.
		s.log.Error("routing rejected a request the config accepted",
			slog.String("module", module), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not route the job.")
		return
	}
	if decision.SelectedRoute == "unavailable" {
		writeJSON(w, http.StatusConflict, detailEnvelope{Detail: routeConflict{
			Message:  "Este computador não atende aos requisitos seguros do módulo.",
			Decision: decision,
		}})
		return
	}
	if decision.SelectedRoute == "local" {
		// The control plane dispatches; it does not run pipelines.
		writeDetail(w, http.StatusConflict, "Local execution is unavailable on web")
		return
	}

	videoID := config.String("video_id")
	upload, err := s.uploads.GetOwned(r.Context(), videoID, user.ID)
	if errors.Is(err, uploads.ErrNotFound) && user.IsAdmin() {
		// An admin may process anyone's upload, so fall back to an unscoped
		// read — but only after the owned lookup misses.
		upload, err = s.uploads.GetAny(r.Context(), videoID)
	}
	switch {
	case errors.Is(err, uploads.ErrNotFound):
		// Missing and not-yours are the same answer, so ids cannot be probed.
		writeDetail(w, http.StatusNotFound, "Video "+videoID+" not found")
		return
	case err != nil:
		s.log.Error("could not read the upload",
			slog.String("upload_id", videoID), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not start processing.")
		return
	}

	if reference, set := config.OptString("face_reference_id"); set {
		if !s.faceReferenceIsUsable(r.Context(), reference, user.ID, user.IsAdmin(), w) {
			return
		}
	}

	// Record how the route was chosen, so a decision can be explained later
	// even after the policy has moved on.
	config.Values["execution_route_requested"] = decision.RequestedRoute
	config.Values["execution_route"] = decision.SelectedRoute
	config.Values["execution_policy_version"] = decision.PolicyVersion
	config.Values["execution_reasons"] = decision.Reasons

	jobID, err := s.enqueue.Create(r.Context(), jobs.NewJob{
		OwnerID:  user.ID,
		UploadID: upload.UploadID,
		ModuleID: module,
		Pool:     poolByModule[module],
		Config:   config.Values,
	}, jobs.Quotas{
		MaxActivePerUser: s.cfg.Jobs.MaxActivePerUser,
		MaxPendingGlobal: s.cfg.Jobs.MaxPendingGlobal,
	})
	switch {
	case errors.Is(err, jobs.ErrDuplicateJob), errors.Is(err, jobs.ErrUserBusy),
		errors.Is(err, jobs.ErrQueueFull):
		// 429, as Python answers for a full queue: the request was fine, the
		// system is busy, and the client should retry later.
		writeDetail(w, http.StatusTooManyRequests, err.Error())
		return
	case errors.Is(err, jobs.ErrUploadMissing):
		writeDetail(w, http.StatusNotFound, "Video "+videoID+" not found")
		return
	case err != nil:
		s.log.Error("could not enqueue the job", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not start processing.")
		return
	}

	s.log.Info("job enqueued",
		slog.String("job_id", jobID), slog.String("module", module),
		slog.String("pool", poolByModule[module]), slog.String("owner", user.ID))

	writeJSON(w, http.StatusOK, processResponse{
		JobID:  jobID,
		Status: "pending",
		// "Processing queued" is what Python says when workers are
		// distributed, which is always true here — this tier never runs a
		// pipeline itself.
		Message:          "Processing queued",
		ExecutionRoute:   decision.SelectedRoute,
		ExecutionReasons: decision.Reasons,
	})
}

// faceReferenceIsUsable checks an impersonation reference belongs to the
// caller and is actually an image. Writes the response and returns false when
// it does not.
func (s *Server) faceReferenceIsUsable(ctx context.Context, referenceID, userID string, isAdmin bool, w http.ResponseWriter) bool {
	reference, err := s.uploads.GetOwned(ctx, referenceID, userID)
	if errors.Is(err, uploads.ErrNotFound) && isAdmin {
		reference, err = s.uploads.GetAny(ctx, referenceID)
	}
	switch {
	case errors.Is(err, uploads.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "Face reference not found")
		return false
	case err != nil:
		s.log.Error("could not read the face reference", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not start processing.")
		return false
	}
	if reference.Kind != "image" && reference.Kind != "face_reference" {
		writeDetail(w, http.StatusBadRequest, "Invalid face reference")
		return false
	}
	return true
}

func allowedModule(granted []string, module string) bool {
	for _, item := range granted {
		if item == module {
			return true
		}
	}
	return false
}

// detailEnvelope carries a structured detail, which FastAPI allows and the
// execution-routing client reads.
type detailEnvelope struct {
	Detail any `json:"detail"`
}
