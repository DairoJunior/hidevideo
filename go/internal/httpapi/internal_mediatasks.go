package httpapi

import (
	"context"
	"log/slog"
	"net/http"

	"github.com/DairoJunior/hidevideo/go/internal/mediatasks"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

// registerInternalMediaTaskRoutes mounts the callbacks engine/worker_tasks.py's
// media_task handlers post to. Same shared-secret gate as the job and upload
// callbacks, and like them they must never be reachable through the edge.
func (s *Server) registerInternalMediaTaskRoutes(mux *http.ServeMux) {
	if s.mediaTasks == nil {
		return
	}
	mux.Handle("POST /internal/media-tasks/{id}/complete",
		s.requireInternalToken(http.HandlerFunc(s.handleMediaTaskComplete)))
	mux.Handle("POST /internal/media-tasks/{id}/fail",
		s.requireInternalToken(http.HandlerFunc(s.handleMediaTaskFailed)))
}

// mediaCompleteRequest matches MediaTaskCallback.completed. The result is
// whatever the kind produced and is stored as given — the client reads it, and
// this tier has no reason to have an opinion about a saved-percentage.
type mediaCompleteRequest struct {
	WorkerID string         `json:"worker_id"`
	Result   map[string]any `json:"result"`
}

func (s *Server) handleMediaTaskComplete(w http.ResponseWriter, r *http.Request) {
	var body mediaCompleteRequest
	if !decodeBody(w, r, &body) {
		return
	}
	taskID := r.PathValue("id")

	// Read before writing, because what a verdict *means* depends on the kind:
	// a finished compression has to move the upload onto its output, and only
	// the row knows which upload that is.
	record, err := s.mediaTasks.GetAny(r.Context(), taskID)
	if err != nil {
		s.writeMediaVerdict(w, "complete", taskID, body.WorkerID, false, err)
		return
	}

	applied, err := s.mediaTasks.Complete(r.Context(), taskID, body.Result)
	if err != nil {
		s.writeMediaVerdict(w, "complete", taskID, body.WorkerID, false, err)
		return
	}
	if applied && record.Kind == mediatasks.KindCompress {
		// Only on the write that actually applied. A retried callback must not
		// repoint the upload a second time — by then the row's key is the
		// output, and the guard would fail anyway, but doing the work only
		// once is the clearer contract.
		s.adoptCompression(r, record, body.Result)
	}
	s.writeMediaVerdict(w, "complete", taskID, body.WorkerID, applied, nil)
}

type mediaFailRequest struct {
	WorkerID string `json:"worker_id"`
	Reason   string `json:"reason"`
}

func (s *Server) handleMediaTaskFailed(w http.ResponseWriter, r *http.Request) {
	var body mediaFailRequest
	if !decodeBody(w, r, &body) {
		return
	}
	taskID := r.PathValue("id")

	applied, err := s.mediaTasks.Fail(r.Context(), taskID, body.Reason)
	if applied {
		// Worth a line: the user asked for something and did not get it, and
		// the reason is the only record of why.
		s.log.Info("media task failed",
			slog.String("task_id", taskID),
			slog.String("worker_id", body.WorkerID),
			slog.String("reason", body.Reason))
	}
	s.writeMediaVerdict(w, "fail", taskID, body.WorkerID, applied, err)
}

// adoptCompression moves the upload onto the re-encoded object.
//
// Everything here is best-effort and logged rather than surfaced: the worker
// has done its job, the task's own verdict is recorded, and a failure to adopt
// leaves the upload exactly as it was — the original object, the original row.
// The worst case is a compressed object nothing points at, which the client
// will discover as "not compressed" and the operator as a stray key.
func (s *Server) adoptCompression(r *http.Request, record mediatasks.Record, result map[string]any) {
	if s.uploadReplacer == nil {
		s.log.Error("a compression completed but no upload writer is configured",
			slog.String("task_id", record.ID))
		return
	}
	compressed, _ := result["compressed"].(bool)
	if !compressed {
		// The re-encode was not smaller, so the worker kept the original and
		// deleted its own output. Nothing to adopt.
		return
	}

	outputKey, _ := result["object_key"].(string)
	previousKey, _ := record.Params["input_key"].(string)
	if outputKey == "" || previousKey == "" || outputKey == previousKey {
		s.log.Error("a compression reported no usable output key",
			slog.String("task_id", record.ID), slog.String("object_key", outputKey))
		return
	}

	// Detached: the worker's request is what carried us here, and abandoning
	// the adoption because that connection dropped would leave the object
	// orphaned with the task marked complete.
	ctx, cancel := context.WithTimeout(context.WithoutCancel(r.Context()), dispatchDeadline)
	defer cancel()

	facts, _ := result["media_facts"].(map[string]any)
	moved, err := s.uploadReplacer.ReplaceObject(ctx, record.UploadID, previousKey, uploads.Replacement{
		ObjectKey:  outputKey,
		ByteSize:   int64Of(result["byte_size"]),
		Checksum:   stringOf(result["checksum"]),
		MediaFacts: facts,
	})
	switch {
	case err != nil:
		s.log.Error("could not repoint the upload at its compressed object",
			slog.String("task_id", record.ID), slog.String("upload_id", record.UploadID),
			slog.String("error", err.Error()))
		return
	case !moved:
		// The upload moved on while the compression ran — deleted, or already
		// compressed by another task. The output is now an orphan, and
		// deleting it is the right way to notice that.
		s.log.Info("a compression finished for an upload that had moved on",
			slog.String("task_id", record.ID), slog.String("upload_id", record.UploadID))
		s.deleteObject(ctx, outputKey)
		return
	}

	s.log.Info("upload replaced by its compressed object",
		slog.String("task_id", record.ID), slog.String("upload_id", record.UploadID),
		slog.Int64("byte_size", int64Of(result["byte_size"])))

	// Only now: the row has stopped referencing the original, so nothing can
	// read it any more.
	s.deleteObject(ctx, previousKey)
}

// deleteObject removes an object nothing references, logging rather than
// failing — a stray object costs storage, and this is never the caller's
// problem to hear about.
func (s *Server) deleteObject(ctx context.Context, key string) {
	if s.objects == nil || key == "" {
		return
	}
	if _, err := s.objects.Delete(ctx, key); err != nil {
		s.log.Warn("could not delete a superseded object",
			slog.String("key", key), slog.String("error", err.Error()))
	}
}

// writeMediaVerdict answers the worker.
//
// `applied: false` means the task had already reached a terminal state — a
// retried callback, which Beam produces whenever a verdict's post did not
// land. It is a 200 for the same reason the upload verdicts are: the worker's
// job is done either way, and an error would make it retry forever.
func (s *Server) writeMediaVerdict(w http.ResponseWriter, kind, taskID, workerID string, applied bool, err error) {
	if err != nil {
		s.log.Error("could not record a media-task verdict",
			slog.String("verdict", kind), slog.String("task_id", taskID),
			slog.String("worker_id", workerID), slog.String("error", err.Error()))
		writeError(w, http.StatusInternalServerError, "write_failed",
			"Could not record the task verdict.")
		return
	}
	if !applied {
		s.log.Info("media-task verdict ignored for a task that had already finished",
			slog.String("verdict", kind), slog.String("task_id", taskID))
	}
	writeJSON(w, http.StatusOK, verdictResponse{Applied: applied})
}

// int64Of and stringOf read a JSON value that has been through
// map[string]any, where every number is a float64.
func int64Of(value any) int64 {
	if number, ok := value.(float64); ok {
		return int64(number)
	}
	return 0
}

func stringOf(value any) string {
	if text, ok := value.(string); ok {
		return text
	}
	return ""
}
