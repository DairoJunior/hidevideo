package httpapi

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/dispatch"

	"github.com/DairoJunior/hidevideo/go/internal/execpolicy"
	"github.com/DairoJunior/hidevideo/go/internal/jobconfig"
	"github.com/DairoJunior/hidevideo/go/internal/jobs"
	"github.com/DairoJunior/hidevideo/go/internal/mediatasks"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// JobDispatcher hands an admitted job to the worker platform and records the
// outcome. Split from JobEnqueuer because dispatch happens after the row
// exists and can fail on its own.
type JobDispatcher interface {
	MarkDispatched(ctx context.Context, jobID, taskID string) (bool, error)
}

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
// engine/worker_tasks.py and the backfill in migration 0009. Recorded on the job
// now so dispatch has nothing left to decide.
var poolByModule = map[string]string{
	"hide_video_2": "cpu", "hide_image_1": "cpu", "hide_image_2": "cpu",
	"hide_video_1": "cuda", "hide_video_3": "cuda", "hide_video_5": "cuda",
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

	// Two gates, because they answer two different questions and only one of
	// them is negotiable.
	//
	// Are the bytes there at all: never negotiable. A rejected or expired
	// upload has no object behind it.
	if upload.State != uploads.StateAvailable {
		writeDetail(w, http.StatusConflict, "O arquivo não está disponível para processamento.")
		return
	}
	// Has anyone looked at them: gated on the flag. Dispatching an unverified
	// upload means paying for a container to open a file that may be junk,
	// which is why this is on by default — but the check has exactly one
	// implementation, on a worker, so a deployment without a validate pool has
	// to be able to turn it off rather than refuse every upload forever.
	if s.cfg.RequireUploadValidation && upload.MultipartState == uploads.StateUnverified {
		s.log.Warn("refused an unvalidated upload",
			slog.String("upload_id", upload.UploadID),
			slog.String("hint", "no verdict yet; is the validate pool reachable?"))
		writeDetail(w, http.StatusConflict, uploadNotReadyMessage(upload))
		return
	}

	if reference, set := config.OptString("face_reference_id"); set {
		if !s.resolveFaceReference(r.Context(), w, config.Values, reference, user) {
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

	pool := poolByModule[module]
	state := "pending"
	if s.dispatcher != nil && s.dispatchJob(r, jobID, pool, upload, user.ID, config.Values) {
		state = "queued"
	}

	s.log.Info("job enqueued",
		slog.String("job_id", jobID), slog.String("module", module),
		slog.String("pool", pool), slog.String("owner", user.ID),
		slog.String("state", state))

	writeJSON(w, http.StatusOK, processResponse{
		JobID: jobID,
		// The state the row is actually in. Without a dispatcher the job stays
		// pending for the Postgres lease worker to claim; with one it is
		// already with the task queue.
		Status: state,
		// "Processing queued" is what Python says when workers are
		// distributed, which is always true here — this tier never runs a
		// pipeline itself.
		Message:          "Processing queued",
		ExecutionRoute:   decision.SelectedRoute,
		ExecutionReasons: decision.Reasons,
	})
}

// dispatchJob hands the job to the worker platform and moves it to queued,
// reporting whether it got there. A job that did not is left pending for the
// reconciler; the caller tells the client which state it is in.
func (s *Server) dispatchJob(r *http.Request, jobID, pool string, upload uploads.Record, ownerID string, config map[string]any) bool {
	// Detached from the request context on purpose. A client that gives up
	// mid-dispatch must not leave a job that was accepted by the platform but
	// never marked queued — the row would sit pending while a worker was
	// already running it.
	ctx, cancel := context.WithTimeout(context.WithoutCancel(r.Context()), dispatchDeadline)
	defer cancel()

	taskID, err := s.dispatcher.Dispatch(ctx, pool, dispatch.Job{
		JobID:   jobID,
		OwnerID: ownerID,
		VideoID: upload.UploadID,
		// The worker holds no database credentials, so where to read the input
		// from has to travel with the job.
		InputKey: upload.ObjectKey,
		Config:   config,
		Attempt:  0,
	})
	if err != nil {
		s.log.Warn("dispatch failed; the job stays pending for the reconciler",
			slog.String("job_id", jobID), slog.String("pool", pool),
			slog.String("error", err.Error()))
		// Left pending on purpose. The row has no dispatched_at, which is
		// exactly what the reconciler sweeps for, so a platform blip resolves
		// itself on the next pass instead of burning the user's request. The
		// response reports `pending`, which is the state the row is really in.
		//
		// This is only safe because the reconciler exists: before it, an
		// undispatched job was invisible work nothing would ever claim, and
		// failing it outright was the lesser evil.
		return false
	}

	moved, err := s.jobsDispatch.MarkDispatched(ctx, jobID, taskID)
	if err != nil {
		// The task is queued and will run; only the bookkeeping failed. The
		// worker's first callback moves the row on regardless, so this is
		// logged rather than surfaced.
		s.log.Error("could not record the dispatch",
			slog.String("job_id", jobID), slog.String("error", err.Error()))
		return true
	}
	if !moved {
		// A worker was fast enough to report progress before this returned.
		s.log.Info("job had already moved on before dispatch was recorded",
			slog.String("job_id", jobID))
	}
	return true
}

// dispatchDeadline bounds the enqueue plus the state write.
const dispatchDeadline = 20 * time.Second

// resolveFaceReference checks an impersonation reference and writes into the
// config where the worker can find it. Writes the response and returns false
// when the reference cannot be used.
//
// The keys are the point. A worker holds no database credentials, so it cannot
// look up where an upload lives; before this the attacks tried to anyway,
// through a control-plane module, and on a Beam worker that could only ever
// have found nothing — an impersonation job would quietly run untargeted.
func (s *Server) resolveFaceReference(ctx context.Context, w http.ResponseWriter, values map[string]any, referenceID string, user *users.User) bool {
	reference, err := s.uploads.GetOwned(ctx, referenceID, user.ID)
	if errors.Is(err, uploads.ErrNotFound) && user.IsAdmin() {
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
	values["face_reference_image_key"] = reference.ObjectKey

	if s.mediaTasks == nil {
		// No media-task ledger means no embedding was ever produced here. The
		// image still travels, which is what the ensemble path uses.
		return true
	}

	embedding, err := s.mediaTasks.Find(ctx, reference.OwnerID,
		mediatasks.KindReferenceFace+":"+reference.ObjectKey)
	switch {
	case errors.Is(err, mediatasks.ErrNotFound):
		// Nothing has been asked for. Refused rather than run untargeted: the
		// user chose to impersonate a specific face, and silently doing
		// something else is the worst of the three answers.
		writeDetail(w, http.StatusConflict,
			"A referência de rosto ainda não foi processada. Envie-a novamente antes de continuar.")
		return false
	case err != nil:
		s.log.Error("could not read the reference-face task", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not start processing.")
		return false
	}
	if !embedding.Done() {
		writeDetail(w, http.StatusConflict,
			"A referência de rosto ainda está sendo processada. Tente novamente em instantes.")
		return false
	}
	key, _ := embedding.Result["object_key"].(string)
	if key == "" {
		writeDetail(w, http.StatusConflict,
			"Não foi possível usar essa referência de rosto. Envie outra foto.")
		return false
	}
	values["face_reference_embedding_key"] = key
	return true
}

// uploadNotReadyMessage explains the wait, because the two cases mean
// different things to whoever is looking at the screen.
func uploadNotReadyMessage(upload uploads.Record) string {
	if upload.MultipartState == uploads.StateUnverified {
		return "O arquivo ainda está sendo verificado. Tente novamente em instantes."
	}
	return "O arquivo não está disponível para processamento."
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
