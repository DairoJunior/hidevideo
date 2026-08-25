package httpapi

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"net/url"
	"strings"

	"github.com/DairoJunior/hidevideo/go/internal/admin"
)

// AdminStore is the operator surface's read and write access.
type AdminStore interface {
	QueueStatus(ctx context.Context) (admin.QueueStatus, error)
	ModelStatus(ctx context.Context) (admin.ModelStatus, error)
	Promote(ctx context.Context, releaseID, actorID, eventType string) error
}

// The admin surface is guarded in layers, and each one stops something the
// others do not:
//
//  1. `requireUser` — there is a valid session at all.
//  2. `requireAdmin` — that session belongs to an admin. Role is read from the
//     account on every request, not from the token, so revoking an admin takes
//     effect immediately rather than when their session expires.
//  3. `requireStepUp` — for *mutations*, the acting admin has a second factor
//     enrolled. Promoting a model release changes what every worker runs; a
//     stolen session cookie should not be enough to do it. This is Python's
//     rule (routes_admin_models.py::_validate_action) and is kept identical.
//  4. `requireSameOrigin` — for mutations, the request came from this site.
//     The session cookie is SameSite=Strict, which already stops a
//     cross-site form post from carrying it, but this is cheap and is the
//     control that does not depend on a browser honouring the attribute.
//  5. A typed confirmation string in the body, so a mis-click is not a
//     promotion.
//
// On top of that, every payload is an allowlist rather than a row, and every
// mutation writes an attributable audit event in the same transaction.
func (s *Server) registerAdminRoutes(mux *http.ServeMux) {
	if s.admin == nil {
		return
	}
	mux.Handle("GET /api/admin/workers",
		s.requireAdmin(http.HandlerFunc(s.handleAdminWorkers)))
	mux.Handle("GET /api/admin/models",
		s.requireAdmin(http.HandlerFunc(s.handleAdminModels)))
	mux.Handle("POST /api/admin/models/promote",
		s.requireAdminAction(http.HandlerFunc(s.handlePromoteRelease)))
	mux.Handle("POST /api/admin/models/rollback",
		s.requireAdminAction(http.HandlerFunc(s.handleRollbackRelease)))
}

// requireAdminAction is requireAdmin plus the two guards that only apply to
// something that changes state.
func (s *Server) requireAdminAction(next http.Handler) http.Handler {
	return s.requireAdmin(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !s.sameOrigin(r) {
			// Logged, because a same-origin failure on an admin mutation is
			// either a misconfigured edge or somebody trying something.
			s.log.Warn("admin action rejected: cross-origin request",
				slog.String("path", r.URL.Path),
				slog.String("origin", r.Header.Get("Origin")))
			writeDetail(w, http.StatusForbidden, "Origem inválida")
			return
		}
		if !currentUser(r).TOTPEnabled {
			writeDetail(w, http.StatusForbidden, "Ative o 2FA antes de alterar modelos")
			return
		}
		next.ServeHTTP(w, r)
	}))
}

// sameOrigin ports require_same_origin from routes_admin_models.py.
//
// The comparison is against the host the request arrived on, because the app
// is served from one origin and reached through an edge that rewrites nothing
// about it. A request with no Origin header is refused rather than allowed:
// browsers send it on every cross-origin request and on every POST, so its
// absence means the request did not come from a page on this site.
func (s *Server) sameOrigin(r *http.Request) bool {
	origin := strings.TrimRight(r.Header.Get("Origin"), "/")
	if origin == "" {
		return false
	}
	parsed, err := url.Parse(origin)
	if err != nil || parsed.Host == "" {
		return false
	}
	return parsed.Host == r.Host
}

func (s *Server) handleAdminWorkers(w http.ResponseWriter, r *http.Request) {
	status, err := s.admin.QueueStatus(r.Context())
	if err != nil {
		s.log.Error("could not read the queue status", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not read the queue.")
		return
	}
	writeJSON(w, http.StatusOK, status)
}

func (s *Server) handleAdminModels(w http.ResponseWriter, r *http.Request) {
	status, err := s.admin.ModelStatus(r.Context())
	if err != nil {
		s.log.Error("could not read the model status", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not read the model releases.")
		return
	}
	writeJSON(w, http.StatusOK, status)
}

// releaseAction matches ReleaseAction in routes_admin_models.py.
type releaseAction struct {
	ReleaseID    string `json:"release_id"`
	Confirmation string `json:"confirmation"`
}

// The words an operator has to type. Not a yes/no dialog: these change what
// every worker runs, and the point is that the hand has to agree with the eye.
const (
	confirmPromote  = "PROMOVER"
	confirmRollback = "REVERTER"
)

func (s *Server) handlePromoteRelease(w http.ResponseWriter, r *http.Request) {
	s.applyRelease(w, r, confirmPromote, "release_promoted")
}

func (s *Server) handleRollbackRelease(w http.ResponseWriter, r *http.Request) {
	// The same write. A rollback is a promotion of an older release, and only
	// the audit trail distinguishes them — which is the distinction that
	// matters afterwards.
	s.applyRelease(w, r, confirmRollback, "release_rollback")
}

func (s *Server) applyRelease(w http.ResponseWriter, r *http.Request, expected, eventType string) {
	var body releaseAction
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	// Bounded like the pydantic model, so a huge string is refused before it
	// is compared.
	if len(body.Confirmation) > 16 || body.Confirmation != expected {
		writeDetail(w, http.StatusBadRequest, "Confirmação inválida")
		return
	}
	if !isUUID(body.ReleaseID) {
		writeDetail(w, http.StatusBadRequest, "Release inválida")
		return
	}

	actor := currentUser(r)
	err := s.admin.Promote(r.Context(), body.ReleaseID, actor.ID, eventType)
	switch {
	case errors.Is(err, admin.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "Release inválida")
		return
	case err != nil:
		s.log.Error("could not apply the release change",
			slog.String("event", eventType),
			slog.String("release_id", body.ReleaseID),
			slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not change the active release.")
		return
	}

	// Logged as well as recorded in model_update_events: the database row is
	// the audit trail, and this is what an on-call operator reads first.
	s.log.Info("model release changed",
		slog.String("event", eventType),
		slog.String("release_id", body.ReleaseID),
		slog.String("actor", actor.ID))

	writeJSON(w, http.StatusOK, okResponse{OK: true})
}

// isUUID is the shape check Python gets from UUID(payload.release_id) raising.
func isUUID(value string) bool {
	if len(value) != 36 {
		return false
	}
	for i, c := range value {
		switch i {
		case 8, 13, 18, 23:
			if c != '-' {
				return false
			}
		default:
			isHex := (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')
			if !isHex {
				return false
			}
		}
	}
	return true
}

// adminOnly is documentation as much as code: it lists the routes that must
// never be reachable without the admin role, and the test alongside walks it.
var adminOnly = []struct{ method, path string }{
	{http.MethodGet, "/api/admin/workers"},
	{http.MethodGet, "/api/admin/models"},
	{http.MethodPost, "/api/admin/models/promote"},
	{http.MethodPost, "/api/admin/models/rollback"},
	{http.MethodGet, "/api/auth/users"},
	{http.MethodPost, "/api/auth/users"},
}

// mutatingAdminOnly additionally require a second factor and a same-origin
// request.
var mutatingAdminOnly = []struct{ method, path string }{
	{http.MethodPost, "/api/admin/models/promote"},
	{http.MethodPost, "/api/admin/models/rollback"},
}
