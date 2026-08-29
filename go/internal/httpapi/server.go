// Package httpapi holds the control plane's HTTP surface.
package httpapi

import (
	"context"
	"encoding/json"
	"log/slog"
	"net/http"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/db"
	"github.com/DairoJunior/hidevideo/go/internal/desktopauth"
	"github.com/DairoJunior/hidevideo/go/internal/dispatch"
	"github.com/DairoJunior/hidevideo/go/internal/ids"
)

// ReadinessChecker reports whether the database is reachable and on the schema
// this build expects. Narrowed to an interface so the handlers can be tested
// without a live database — the 503 paths are the ones most worth covering and
// the hardest to reproduce against a healthy one.
type ReadinessChecker interface {
	Check(ctx context.Context) db.Readiness
}

// Deps are the collaborators the routes need. Grouped into a struct rather
// than a growing parameter list so adding a surface in a later phase does not
// churn every call site, and so each one is named where it is supplied.
type Deps struct {
	Readiness ReadinessChecker
	Jobs      JobWriter
	JobReader JobReader
	Progress  ProgressBroker
	Multipart MultipartService
	Validator UploadValidator
	// MediaTasks is the ledger for the short compute that is not a pipeline
	// run — compress, rescale, reference-face. Optional: without it those
	// routes are not registered and the edge keeps sending them to Python.
	MediaTasks    MediaTaskStore
	MediaDispatch dispatch.MediaDispatcher
	// UploadReplacer and Objects exist for one verdict: a finished
	// compression repoints its upload and then the object it replaced is
	// deleted.
	UploadReplacer UploadReplacer
	Objects        ObjectDeleter
	Enqueue        JobEnqueuer
	Uploads        UploadReader
	Presigner      Presigner
	// Dispatcher is optional: without one an admitted job stays pending for
	// the Postgres lease worker, which is how the route behaved before the
	// task queue existed.
	Dispatcher   dispatch.Dispatcher
	JobsDispatch JobDispatcher
	// Admin is the operator surface. Optional: without a database-backed store
	// the routes are not registered at all, which is a stronger default than
	// registering them and having them fail.
	Admin AdminStore
	// WorkerModels is where a model-backed worker reports its readiness. Same
	// store as Admin in production, and a separate field because it is the
	// opposite kind of access: a shared-secret write from a container, not a
	// session-gated read from an operator.
	WorkerModels WorkerModelInventory
	// Billing is the Hubla webhook's store. Optional, and gated twice: the
	// route is registered only when config.HublaConfig is complete, and what it
	// then does is decided by HIDEVIDEO_BILLING_SHADOW — which defaults to
	// deriving rather than writing, because billing is the last surface of the
	// cutover and the one whose mistakes cannot be re-run.
	Billing BillingWebhook
	// DesktopRepo is the pairing persistence. The service itself is built
	// here rather than passed in, because it needs a token minter and the
	// server is the only thing that can mint one — a caller constructing it
	// would need a second implementation of the claim shape.
	// Optional, mirroring the Python feature flag.
	DesktopRepo desktopauth.Repository
	Users       UserStore
	Logins      LoginGuard
	Sessions    SessionStore
	Log         *slog.Logger
}

// Server wires the routes. Kept small and explicit rather than pulling in a
// framework: the surface is plain REST plus one streaming endpoint, and
// net/http covers that.
type Server struct {
	cfg       config.Config
	readiness ReadinessChecker
	jobs      JobWriter
	jobReader JobReader
	progress  ProgressBroker
	multipart MultipartService
	validator UploadValidator

	mediaTasks     MediaTaskStore
	mediaDispatch  dispatch.MediaDispatcher
	uploadReplacer UploadReplacer
	objects        ObjectDeleter
	enqueue        JobEnqueuer
	uploads        UploadReader
	presigner      Presigner

	dispatcher   dispatch.Dispatcher
	jobsDispatch JobDispatcher
	admin        AdminStore
	workerModels WorkerModelInventory
	billing      BillingWebhook
	desktop      DesktopPairing
	users        UserStore
	logins       LoginGuard
	sessions     SessionStore
	log          *slog.Logger

	// Injected so token minting and lockout arithmetic are deterministic under
	// test; production always gets the real clock and crypto/rand.
	now   func() time.Time
	newID func() (string, error)
}

// New builds the server. Readiness is wrapped in a short-lived cache so the
// maintenance gate cannot turn a slow database into a per-request pile-up.
func New(cfg config.Config, deps Deps) *Server {
	server := &Server{
		cfg:       cfg,
		readiness: newCachedReadiness(deps.Readiness, 5*time.Second),
		jobs:      deps.Jobs,
		jobReader: deps.JobReader,
		progress:  deps.Progress,
		multipart: deps.Multipart,
		validator: deps.Validator,

		mediaTasks:     deps.MediaTasks,
		mediaDispatch:  deps.MediaDispatch,
		uploadReplacer: deps.UploadReplacer,
		objects:        deps.Objects,

		enqueue:   deps.Enqueue,
		uploads:   deps.Uploads,
		presigner: deps.Presigner,

		dispatcher:   deps.Dispatcher,
		jobsDispatch: deps.JobsDispatch,
		users:        deps.Users,
		admin:        deps.Admin,
		workerModels: deps.WorkerModels,
		billing:      deps.Billing,
		logins:       deps.Logins,
		sessions:     deps.Sessions,
		log:          deps.Log,
		now:          func() time.Time { return time.Now().UTC() },
		newID:        ids.New,
	}

	// The pairing service is built here rather than passed in: it needs a token
	// minter, and the server is the only thing that can mint one. Handing that
	// job to a caller would mean a second implementation of the claim shape,
	// which is exactly the sort of duplication that drifts.
	if deps.DesktopRepo != nil && deps.Users != nil {
		server.desktop = desktopauth.New(
			deps.DesktopRepo,
			deps.Users.GetByID,
			server.mintDesktopAccess,
			cfg.AuthSecret,
		)
	}
	return server
}

// Handler builds the router.
//
// Routes are added here as they are cut over from FastAPI; anything not listed
// stays with the Python app, which the edge continues to route to. See
// docs/plans/rebuild-spa-go-beam.md for the intended order.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health/live", s.handleLive)
	mux.HandleFunc("GET /health/ready", s.handleReady)
	s.registerAuthRoutes(mux)
	s.registerJobReadRoutes(mux)
	s.registerMultipartRoutes(mux)
	s.registerProcessRoutes(mux)
	s.registerExportRoutes(mux)
	s.registerMediaTaskRoutes(mux)
	s.registerRuntimeRoutes(mux)
	s.registerConfigSchemaRoutes(mux)
	s.registerAdminRoutes(mux)
	s.registerBillingRoutes(mux)
	s.registerDesktopRoutes(mux)
	s.registerProgressRoutes(mux)
	s.registerInternalRoutes(mux)
	s.registerInternalUploadRoutes(mux)
	s.registerInternalMediaTaskRoutes(mux)
	s.registerInternalWorkerRoutes(mux)

	// Order matters. The edge check runs first of the three, because a request
	// that did not come through the edge should not reach the maintenance gate's
	// database state or any handler. The maintenance gate runs next so no route
	// touches the database while it is unusable. The security headers wrap
	// everything, including both refusals.
	return s.withSecurityHeaders(s.withEdgeAuth(s.withMaintenanceGate(mux)))
}

// livePayload matches the Python response byte-for-byte in shape, because
// existing probes and the compose healthcheck read it.
type livePayload struct {
	Status string `json:"status"`
}

func (s *Server) handleLive(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, livePayload{Status: "alive"})
}

// readyPayload mirrors backend/api/routes_health.py::ready. Revision is a
// pointer so an unreachable database serialises as `null`, which is what the
// Python version emits (its dataclass default is None).
type readyPayload struct {
	Ready          bool    `json:"ready"`
	Reason         string  `json:"reason"`
	Revision       *string `json:"revision"`
	DirectR2Upload bool    `json:"direct_r2_upload"`
	DesktopPairing bool    `json:"desktop_pairing"`
}

func (s *Server) handleReady(w http.ResponseWriter, r *http.Request) {
	// Bound the check so a hung database cannot pile up probe requests.
	ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
	defer cancel()

	readiness := s.readiness.Check(ctx)

	var revision *string
	if readiness.Revision != "" {
		revision = &readiness.Revision
	}

	status := http.StatusOK
	if !readiness.Ready {
		// Fail closed: a rollout must not take traffic on a schema it does not
		// agree with.
		status = http.StatusServiceUnavailable
		s.log.Warn("readiness check failed",
			slog.String("reason", readiness.Reason),
			slog.String("revision", readiness.Revision),
			slog.String("expected", config.ExpectedRevision))
	}

	writeJSON(w, status, readyPayload{
		Ready:    readiness.Ready,
		Reason:   readiness.Reason,
		Revision: revision,
		// These report this process's own feature state, matching
		// routes_health.py: each tracks whether the surface is actually mounted
		// here, not merely whether the variable is set.
		DirectR2Upload: s.multipart != nil,
		DesktopPairing: s.desktop != nil,
	})
}

// withSecurityHeaders applies the headers the Python app sets in
// backend/main.py. They belong on every response, including errors, so this
// wraps the whole mux rather than individual handlers.
func (s *Server) withSecurityHeaders(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("X-Frame-Options", "DENY")
		h.Set("Referrer-Policy", "no-referrer")
		// Health and API responses are per-request state; caching them at the
		// edge would report a stale rollout as healthy.
		h.Set("Cache-Control", "no-store")
		if s.cfg.CookieSecure {
			// Only meaningful over HTTPS, and asserting it on plain HTTP in a
			// local environment would be a lie.
			h.Set("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
		}
		next.ServeHTTP(w, r)
	})
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if err := json.NewEncoder(w).Encode(payload); err != nil {
		// The status line is already written, so there is nothing to salvage
		// for the client; the connection will simply be short.
		return
	}
}
