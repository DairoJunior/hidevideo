package httpapi

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"unicode/utf8"

	"github.com/DairoJunior/hidevideo/go/internal/admin"
)

// WorkerModelInventory is the readiness surface a model-backed worker reports
// to.
//
// Narrow, and separate from AdminStore even though one store satisfies both:
// that one is a session-gated read of the operator panel, this is a
// shared-secret write from a container that has no session and no database
// credentials. Wiring them as one interface would mean a deployment that
// mounts the panel silently mounts a write path, and the other way round.
type WorkerModelInventory interface {
	RecordWorkerModels(ctx context.Context, workerID, release string, reports []admin.WorkerModelReport) (admin.WorkerModelOutcome, error)
}

// The clamps PostgresModelRepository.record_worker_state applies, which are
// the column widths migration 0008 gave worker_model_inventory. Reproduced
// here rather than re-derived because the operator panel reads these rows
// without knowing which stack produced them: a row written by a Postgres-lease
// worker and a row written by a Beam container have to be the same row, or the
// panel is comparing two vocabularies.
const (
	maxWorkerIDRunes      = 128
	maxModelKeyRunes      = 96
	maxModelVersionRunes  = 64
	maxWorkerMessageRunes = 500
	// The release string is looked up, not stored, so it is refused rather
	// than clamped: model_releases.release is 64 wide, so anything longer
	// cannot name a release that exists — and a truncated name could name a
	// different one.
	maxReleaseRunes = 64
	// A full release is 16 artifacts (packaging/model_manifest.json), and a
	// pool syncs a subset. The ceiling leaves room for a release that grows
	// while keeping one report from writing rows nothing will ever clear:
	// every distinct model_key a worker invents is a row that outlives it.
	maxWorkerReports = 64
)

// registerInternalWorkerRoutes mounts the readiness report that
// engine/models/readiness_reporter.py posts on a container's way up. Same
// shared-secret gate as the job, upload and media-task callbacks, and like
// them it must never be reachable through the edge — it writes what the
// operator panel believes about every worker in the fleet.
func (s *Server) registerInternalWorkerRoutes(mux *http.ServeMux) {
	if s.workerModels == nil {
		return
	}
	// `{id}` rather than `{worker_id}`: every other callback in this family
	// spells its subject that way (`/internal/jobs/{id}/…`,
	// `/internal/uploads/{id}/…`, `/internal/media-tasks/{id}/…`), and the
	// wildcard's name is what a handler reads it back by — one spelling means
	// a reader of any of them already knows how to read this one.
	mux.Handle("POST /internal/workers/{id}/models",
		s.requireInternalToken(http.HandlerFunc(s.handleWorkerModels)))
}

// workerModelsRequest matches HttpModelRepository.record_worker_state.
//
// The release arrives by name because that is all a worker has: its manifest
// was built for a release string, and a container holding no database
// credentials has never seen a release's uuid.
type workerModelsRequest struct {
	Release   string                `json:"release"`
	Artifacts []workerModelArtifact `json:"artifacts"`
}

// workerModelArtifact is one line of the report. `verified` rather than a
// timestamp: the worker knows whether it got as far as checking the bytes, and
// the clock that goes in the row is this tier's — Python's record_worker_state
// is also called with the clock of whatever process does the write.
type workerModelArtifact struct {
	ModelKey       string `json:"model_key"`
	Version        string `json:"version"`
	State          string `json:"state"`
	Message        string `json:"message"`
	ObservedSHA256 string `json:"observed_sha256"`
	Verified       bool   `json:"verified"`
}

// workerModelsResponse tells the container what its report meant.
//
// `release_active` is the half it acts on: the report is recorded either way,
// but a container that has synced a release this control plane has retired is
// running weights nobody asked for, and only it can decline to claim tasks
// over them. Refusing the write instead would leave the panel unable to tell
// that container from one that never reported at all — which is the whole
// reason this route exists.
type workerModelsResponse struct {
	Recorded      int  `json:"recorded"`
	ReleaseActive bool `json:"release_active"`
}

func (s *Server) handleWorkerModels(w http.ResponseWriter, r *http.Request) {
	var body workerModelsRequest
	if !decodeBody(w, r, &body) {
		return
	}
	// Clamped, not refused, and clamped the way Python clamps it: two
	// containers whose ids differ only past the 128th character would collide
	// on one row in either stack, and that is a naming problem for whoever
	// sets HIDEVIDEO_WORKER_ID, not something this route can fix by rejecting
	// a report it could otherwise record.
	workerID := clampRunes(r.PathValue("id"), maxWorkerIDRunes)
	if workerID == "" {
		writeError(w, http.StatusBadRequest, "invalid_worker", "A report must name the worker it is about.")
		return
	}
	if body.Release == "" || utf8.RuneCountInString(body.Release) > maxReleaseRunes {
		writeError(w, http.StatusBadRequest, "invalid_release", "A report must name the release it is about.")
		return
	}
	// An empty report is refused rather than answered with `recorded: 0`,
	// because the two are indistinguishable to the worker and one of them is a
	// caller that lost its artifacts on the way here. A pool whose modules
	// need no weights at all does not call this route.
	if len(body.Artifacts) == 0 || len(body.Artifacts) > maxWorkerReports {
		writeError(w, http.StatusBadRequest, "invalid_report",
			"A report must carry between one and 64 artifacts.")
		return
	}

	reports := make([]admin.WorkerModelReport, 0, len(body.Artifacts))
	seen := make(map[string]bool, len(body.Artifacts))
	for _, artifact := range body.Artifacts {
		key := clampRunes(artifact.ModelKey, maxModelKeyRunes)
		if key == "" {
			writeError(w, http.StatusBadRequest, "invalid_report", "Every artifact needs a model key.")
			return
		}
		// The upsert is one statement over the whole report, and Postgres
		// refuses to let a single ON CONFLICT DO UPDATE touch the same row
		// twice. Catching it here turns an opaque write failure into an answer
		// that names the mistake — and a report listing one artifact twice has
		// two states for it, so there is no honest way to pick one.
		if seen[key] {
			writeError(w, http.StatusBadRequest, "duplicate_artifact",
				"An artifact may appear only once in a report.")
			return
		}
		seen[key] = true
		if !admin.IsWorkerState(artifact.State) {
			writeError(w, http.StatusBadRequest, "invalid_state",
				"That is not a state a worker may report.")
			return
		}
		// Not clamped: a digest is 64 hex characters or it is not a digest,
		// and truncating one would store something that looks like a checksum
		// and would never match the artifact it claims to describe. Empty is
		// allowed — Python's observed_sha256 is nullable, and a worker that
		// has not verified the bytes yet has nothing to put there.
		if !isSHA256(artifact.ObservedSHA256) {
			writeError(w, http.StatusBadRequest, "invalid_checksum",
				"observed_sha256 must be 64 hex characters or empty.")
			return
		}
		reports = append(reports, admin.WorkerModelReport{
			ModelKey:       key,
			Version:        clampRunes(artifact.Version, maxModelVersionRunes),
			State:          artifact.State,
			Message:        clampRunes(artifact.Message, maxWorkerMessageRunes),
			ObservedSHA256: artifact.ObservedSHA256,
			Verified:       artifact.Verified,
		})
	}

	outcome, err := s.workerModels.RecordWorkerModels(r.Context(), workerID, body.Release, reports)
	switch {
	case errors.Is(err, admin.ErrNotFound):
		// Nothing can be recorded against a release this control plane has
		// never seeded, and there is no row to hang the report on. The worker
		// treats this as a refusal and stays out of the queue.
		s.log.Warn("a worker reported models for an unknown release",
			slog.String("worker_id", workerID), slog.String("release", body.Release))
		writeError(w, http.StatusNotFound, "unknown_release", "No such model release.")
		return
	case err != nil:
		s.log.Error("could not record a worker model report",
			slog.String("worker_id", workerID),
			slog.String("release", body.Release),
			slog.String("error", err.Error()))
		writeError(w, http.StatusInternalServerError, "write_failed",
			"Could not record the worker's model report.")
		return
	}

	if !outcome.ReleaseActive {
		// Worth a line at Warn: a container that synced a retired release will
		// refuse to claim tasks, so this is the first evidence of capacity
		// quietly going missing after a promotion.
		s.log.Warn("a worker reported models for a release that is not active",
			slog.String("worker_id", workerID),
			slog.String("release", body.Release),
			slog.Int("artifacts", outcome.Recorded))
	}
	writeJSON(w, http.StatusOK, workerModelsResponse{
		Recorded:      outcome.Recorded,
		ReleaseActive: outcome.ReleaseActive,
	})
}

// clampRunes truncates to a number of code points, not of bytes.
//
// Python's `message[:500]` counts characters and the column is 500 characters
// wide, so counting bytes here would disagree with the other stack on any
// non-ASCII text — and could cut a multi-byte sequence in half, which Postgres
// refuses outright rather than storing. A worker's message is an exception
// string, which is exactly where accented text turns up.
// Counted with utf8.RuneCountInString rather than by building a []rune, which
// is how the rest of the package measures a bounded field (see the username and
// filename checks in auth.go and multipart.go) and which allocates nothing at
// all for the overwhelmingly common case of a value that is already short
// enough.
func clampRunes(value string, limit int) string {
	if utf8.RuneCountInString(value) <= limit {
		return value
	}
	return string([]rune(value)[:limit])
}

// isSHA256 accepts the lowercase 64-hex form the manifest validates
// (engine/models/artifact_manifest.py), or nothing at all.
func isSHA256(value string) bool {
	if value == "" {
		return true
	}
	if len(value) != 64 {
		return false
	}
	for _, c := range value {
		if !((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')) {
			return false
		}
	}
	return true
}
