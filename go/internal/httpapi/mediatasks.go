package httpapi

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"path"
	"regexp"
	"strconv"
	"strings"

	"github.com/DairoJunior/hidevideo/go/internal/dispatch"
	"github.com/DairoJunior/hidevideo/go/internal/mediatasks"
	"github.com/DairoJunior/hidevideo/go/internal/objectstore"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

// MediaTaskStore is the task ledger the routes read and write.
type MediaTaskStore interface {
	Open(ctx context.Context, request mediatasks.Request) (mediatasks.Record, bool, error)
	Find(ctx context.Context, ownerID, dedupeKey string) (mediatasks.Record, error)
	GetOwned(ctx context.Context, taskID, ownerID string) (mediatasks.Record, error)
	GetAny(ctx context.Context, taskID string) (mediatasks.Record, error)
	MarkDispatched(ctx context.Context, taskID, externalID string) (bool, error)
	Complete(ctx context.Context, taskID string, result map[string]any) (bool, error)
	Fail(ctx context.Context, taskID, reason string) (bool, error)
}

// UploadReplacer repoints an upload at a re-encoded object. Only the compress
// verdict uses it, which is why it is its own narrow surface rather than more
// methods on UploadReader.
type UploadReplacer interface {
	ReplaceObject(ctx context.Context, uploadID, previousKey string, replacement uploads.Replacement) (bool, error)
}

// ObjectDeleter removes an object the database no longer references.
//
// Deletion stays on this side rather than on the worker: the row is the record
// of what exists, so nothing may be deleted until the row has stopped pointing
// at it, and only the control plane knows when that happened.
type ObjectDeleter interface {
	Delete(ctx context.Context, key string) (bool, error)
}

func (s *Server) registerMediaTaskRoutes(mux *http.ServeMux) {
	// Not gated on a dispatcher. These three surfaces belong to the SPA, and
	// the SPA reads a task id and polls; leaving them unregistered where there
	// is no Beam client means the edge's /api/ rule finds no route and the
	// button answers 404 — which is what the local stack did for as long as
	// this guard named s.mediaDispatch. A task with nowhere to be pushed is
	// admitted and left pending, the same answer POST /api/process gives.
	if s.mediaTasks == nil || s.uploads == nil {
		return
	}
	mux.Handle("POST /api/compress/{video_id}", s.requireUser(http.HandlerFunc(s.handleCompress)))
	mux.Handle("POST /api/reference-face", s.requireUser(http.HandlerFunc(s.handleReferenceFace)))
	mux.Handle("GET /api/media-tasks/{task_id}", s.requireUser(http.HandlerFunc(s.handleMediaTask)))
	if s.jobReader != nil {
		mux.Handle("POST /api/export/{job_id}/rescale",
			s.requireUser(http.HandlerFunc(s.handleRescale)))
	}
}

// maxMediaTaskBody bounds a request whose largest field is "1280x720".
const maxMediaTaskBody = 4 << 10

// mediaTaskResponse is what every one of these routes answers with, so a
// client has one shape to handle and one place to poll.
type mediaTaskResponse struct {
	TaskID string `json:"task_id"`
	Kind   string `json:"kind"`
	State  string `json:"state"`
	// Result is the worker's verdict, present once the task has completed.
	Result map[string]any `json:"result,omitempty"`
	Error  string         `json:"error,omitempty"`
	// PollAfterMs is a hint, not a contract: it exists so every client does
	// not invent its own interval.
	PollAfterMs int `json:"poll_after_ms,omitempty"`
}

// pollInterval is the hint handed to a waiting client. These tasks are seconds
// of ffmpeg plus a cold start, so a second is often enough and rarely wasteful.
const mediaPollIntervalMs = 1000

func mediaTaskPayload(record mediatasks.Record) mediaTaskResponse {
	payload := mediaTaskResponse{
		TaskID: record.ID,
		Kind:   record.Kind,
		State:  record.State,
		Result: record.Result,
		Error:  record.Error,
	}
	if !record.Done() {
		payload.PollAfterMs = mediaPollIntervalMs
		// An unfinished task has nothing to report yet, and an empty object
		// reads as "no result" more clearly than a stale one.
		payload.Result = nil
	}
	return payload
}

// handleCompress asks for an upload to be re-encoded smaller.
//
// Python did the ffmpeg run inside this request and answered with the sizes.
// It cannot work that way here: the control plane has neither the file nor a
// reason to hold a request open for a minute, so the answer is a task and the
// sizes arrive with its verdict.
func (s *Server) handleCompress(w http.ResponseWriter, r *http.Request) {
	user := currentUser(r)
	videoID := r.PathValue("video_id")

	upload, ok := s.readableUpload(w, r, videoID)
	if !ok {
		return
	}
	if upload.Kind != "video" {
		writeDetail(w, http.StatusBadRequest, "Somente vídeos podem ser compactados.")
		return
	}

	// One compression per upload at a time, and none while a job is reading
	// it: the re-encode repoints the row, and a pipeline that downloaded the
	// old key would be working from bytes the row no longer describes.
	s.openAndDispatch(w, r, mediatasks.Request{
		OwnerID:   user.ID,
		Kind:      mediatasks.KindCompress,
		Pool:      "cpu",
		UploadID:  upload.UploadID,
		DedupeKey: mediatasks.KindCompress + ":" + upload.UploadID + ":" + upload.ObjectKey,
		Params: map[string]any{
			"input_key":  upload.ObjectKey,
			"output_key": mediaObjectKey(user.ID, upload.UploadID, "compressed", ".mp4"),
		},
	})
}

// handleReferenceFace turns an already-uploaded photo into a face embedding.
//
// Python took the file in this request, ran the detector and the network in
// process, and wrote the embedding next to the image. The upload half of that
// is now the ordinary direct-to-bucket path, so what is left is the compute,
// and the compute needs a GPU image.
func (s *Server) handleReferenceFace(w http.ResponseWriter, r *http.Request) {
	var body struct {
		UploadID string `json:"upload_id"`
	}
	if !decodeJSONInto(w, r, &body, maxMediaTaskBody) {
		return
	}
	user := currentUser(r)

	upload, ok := s.readableUpload(w, r, body.UploadID)
	if !ok {
		return
	}
	if upload.Kind != "image" && upload.Kind != "face_reference" {
		writeDetail(w, http.StatusBadRequest,
			"A referência de rosto precisa ser uma imagem.")
		return
	}

	s.openAndDispatch(w, r, mediatasks.Request{
		OwnerID:  user.ID,
		Kind:     mediatasks.KindReferenceFace,
		Pool:     "cuda",
		UploadID: upload.UploadID,
		// The embedding is a pure function of the image, so the key is the
		// image: asking twice for the same photo is the same request.
		DedupeKey: mediatasks.KindReferenceFace + ":" + upload.ObjectKey,
		Params: map[string]any{
			"input_key":  upload.ObjectKey,
			"output_key": mediaObjectKey(user.ID, upload.UploadID, "embedding", ".pt"),
		},
	})
}

// resolutionPattern is the WxH form the export route accepted. Bounded at four
// digits each: this becomes an ffmpeg scale filter, and the only thing between
// a user and an arbitrary allocation on a worker is this pattern.
var resolutionPattern = regexp.MustCompile(`^([1-9][0-9]{1,3})x([1-9][0-9]{1,3})$`)

// handleRescale asks for a finished result at a different resolution.
//
// A POST rather than the `?resolution=` GET the Python route carried. The GET
// stays what it always was — a redirect to bytes that exist — because a GET
// that starts a container is one a prefetch, a link preview or a retry can
// bill the account for.
func (s *Server) handleRescale(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Resolution string `json:"resolution"`
	}
	if !decodeJSONInto(w, r, &body, maxMediaTaskBody) {
		return
	}

	match := resolutionPattern.FindStringSubmatch(strings.TrimSpace(body.Resolution))
	if match == nil {
		writeDetail(w, http.StatusUnprocessableEntity,
			"Resolução inválida. Use o formato LARGURAxALTURA, por exemplo 1280x720.")
		return
	}
	width, _ := strconv.Atoi(match[1])
	height, _ := strconv.Atoi(match[2])

	snapshot, upload, ok := s.finishedJob(w, r)
	if !ok {
		return
	}
	if isImageResult(snapshot) {
		writeDetail(w, http.StatusBadRequest,
			"Redimensionamento está disponível apenas para vídeos.")
		return
	}
	user := currentUser(r)
	resolution := match[1] + "x" + match[2]

	s.openAndDispatch(w, r, mediatasks.Request{
		OwnerID:   user.ID,
		Kind:      mediatasks.KindRescale,
		Pool:      "cpu",
		JobID:     snapshot.ID,
		DedupeKey: rescaleKey(snapshot.ID, resolution),
		Params: map[string]any{
			"input_key":  snapshot.ResultObjectKey,
			"output_key": mediaObjectKey(user.ID, snapshot.ID, "scaled-"+resolution, ".mp4"),
			"width":      width,
			"height":     height,
			// Carried so the download can be named the way the full-size one
			// is, without the worker's verdict having to be joined back to an
			// upload row.
			"filename": rescaleFilename(upload, resolution),
		},
	})
}

// rescaleKey identifies one rescale request. Built in one place because the
// export redirect has to ask for exactly what the POST opened.
func rescaleKey(jobID, resolution string) string {
	return mediatasks.KindRescale + ":" + jobID + ":" + resolution
}

// handleMediaTask is the one place a client waits.
func (s *Server) handleMediaTask(w http.ResponseWriter, r *http.Request) {
	user := currentUser(r)
	taskID := r.PathValue("task_id")

	record, err := s.mediaTasks.GetOwned(r.Context(), taskID, user.ID)
	if errors.Is(err, mediatasks.ErrNotFound) && user.IsAdmin() {
		record, err = s.mediaTasks.GetAny(r.Context(), taskID)
	}
	switch {
	case errors.Is(err, mediatasks.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "Task "+taskID+" not found")
		return
	case err != nil:
		s.log.Error("could not read the media task",
			slog.String("task_id", taskID), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not read the task.")
		return
	}
	writeJSON(w, http.StatusOK, mediaTaskPayload(record))
}

// openAndDispatch opens the task, hands it to its pool and answers.
//
// A task that already exists is returned as it stands: the answer to "compress
// this again" while a compression is running is the compression that is
// running, and the answer to one that finished is its verdict.
func (s *Server) openAndDispatch(w http.ResponseWriter, r *http.Request, request mediatasks.Request) {
	record, created, err := s.mediaTasks.Open(r.Context(), request)
	if err != nil {
		s.log.Error("could not open a media task",
			slog.String("kind", request.Kind), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not start the task.")
		return
	}
	if !created {
		// 200, not 202: nothing was accepted here, an existing task is being
		// reported.
		writeJSON(w, http.StatusOK, mediaTaskPayload(record))
		return
	}

	if s.mediaDispatch == nil {
		// No worker platform. The row is `pending`, which is the truth and is
		// what a lease worker claims — locally, scripts/local_worker.py. 202
		// because the task was accepted; the client polls either way.
		writeJSON(w, http.StatusAccepted, mediaTaskPayload(record))
		return
	}

	// Detached from the request context for the same reason POST /api/process
	// detaches: a client that gives up mid-dispatch must not leave a task the
	// platform accepted but nothing recorded.
	ctx, cancel := context.WithTimeout(context.WithoutCancel(r.Context()), dispatchDeadline)
	defer cancel()

	externalID, err := s.mediaDispatch.DispatchMedia(ctx, record.Pool, dispatch.MediaTask{
		TaskID: record.ID,
		Kind:   record.Kind,
		Params: record.Params,
	})
	if err != nil {
		// Left pending, which is what the sweep looks for. Reported as
		// pending too, because that is the state the row is really in.
		s.log.Warn("media dispatch failed; the task stays pending for the reconciler",
			slog.String("task_id", record.ID), slog.String("kind", record.Kind),
			slog.String("error", err.Error()))
		writeJSON(w, http.StatusAccepted, mediaTaskPayload(record))
		return
	}

	if moved, err := s.mediaTasks.MarkDispatched(ctx, record.ID, externalID); err != nil {
		// The task is queued and will run; only the bookkeeping failed, and
		// the verdict moves the row on regardless.
		s.log.Error("could not record a media dispatch",
			slog.String("task_id", record.ID), slog.String("error", err.Error()))
	} else if moved {
		record.State = mediatasks.StateQueued
	}

	s.log.Info("media task dispatched",
		slog.String("task_id", record.ID), slog.String("kind", record.Kind),
		slog.String("pool", record.Pool), slog.String("owner", record.OwnerID))

	writeJSON(w, http.StatusAccepted, mediaTaskPayload(record))
}

// readableUpload resolves an upload the caller may act on, writing the refusal
// itself when they may not.
//
// The same admin fallback POST /api/process performs, and the same refusal for
// media nothing has validated: dispatching a task for a rejected object pays
// for a container to open bytes that are not there.
func (s *Server) readableUpload(w http.ResponseWriter, r *http.Request, uploadID string) (uploads.Record, bool) {
	user := currentUser(r)

	upload, err := s.uploads.GetOwned(r.Context(), uploadID, user.ID)
	if errors.Is(err, uploads.ErrNotFound) && user.IsAdmin() {
		upload, err = s.uploads.GetAny(r.Context(), uploadID)
	}
	switch {
	case errors.Is(err, uploads.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "Video "+uploadID+" not found")
		return uploads.Record{}, false
	case err != nil:
		s.log.Error("could not read the upload",
			slog.String("upload_id", uploadID), slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not read the upload.")
		return uploads.Record{}, false
	}
	// The verdict is required here regardless of RequireUploadValidation, which
	// is not an inconsistency with POST /api/process: every media task needs a
	// worker anyway, so demanding one costs a no-worker deployment nothing it
	// had. Compress in particular writes back through ReplaceObject, which
	// requires multipart_state 'available' — dispatched early it would burn a
	// container and then fail to adopt the result.
	if upload.State != uploads.StateAvailable || upload.ObjectKey == "" ||
		upload.MultipartState == uploads.StateUnverified {
		writeDetail(w, http.StatusConflict, uploadNotReadyMessage(upload))
		return uploads.Record{}, false
	}
	return upload, true
}

// mediaObjectKey is where a task's output goes.
//
// Derived from the subject rather than the task id, so a re-dispatched task
// overwrites its own output instead of leaving one orphan per attempt. The
// name is fixed by this function and never by anything a user supplied — the
// filename that reaches a download header is a different value entirely.
func mediaObjectKey(ownerID, subjectID, name, extension string) string {
	key := fmt.Sprintf("media/%s/%s/%s%s", ownerID, subjectID, name, extension)
	if err := objectstore.ValidateKey(key); err != nil {
		// Every component is an id or a literal from this file, so this can
		// only be a programming error.
		panic("httpapi: built an invalid media object key: " + err.Error())
	}
	return key
}

// rescaleFilename names the download, matching exportNaming's shape with the
// resolution appended so two exports of one job do not collide in a downloads
// folder.
func rescaleFilename(upload uploads.Record, resolution string) string {
	stem := "video"
	if upload.Filename != "" {
		stem = strings.TrimSuffix(path.Base(upload.Filename), path.Ext(upload.Filename))
	}
	if stem == "" {
		stem = "video"
	}
	return "approved_" + stem + "_" + resolution + ".mp4"
}
