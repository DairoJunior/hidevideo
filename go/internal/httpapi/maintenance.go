package httpapi

import (
	"context"
	"net/http"
	"sync"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/db"
)

// maintenanceExempt mirrors backend/persistence/maintenance.py::is_maintenance_exempt.
// The health endpoints must answer even when the database is down — that is
// precisely when an operator needs them — so they bypass the gate.
func maintenanceExempt(path string) bool {
	return path == "/health/live" || path == "/health/ready"
}

// cachedReadiness wraps a ReadinessChecker with a short TTL.
//
// Without this, every request would run a readiness query, which turns a slow
// database into a self-inflicted pile-up. Python caches for 5s
// (MaintenanceController.cache_seconds); matching that keeps the two apps
// behaving the same during an incident.
type cachedReadiness struct {
	inner ReadinessChecker
	ttl   time.Duration
	now   func() time.Time

	mu        sync.Mutex
	cached    db.Readiness
	fetchedAt time.Time
	valid     bool
}

func newCachedReadiness(inner ReadinessChecker, ttl time.Duration) *cachedReadiness {
	return &cachedReadiness{inner: inner, ttl: ttl, now: time.Now}
}

func (c *cachedReadiness) Check(ctx context.Context) db.Readiness {
	c.mu.Lock()
	defer c.mu.Unlock()

	if c.valid && c.now().Sub(c.fetchedAt) < c.ttl {
		return c.cached
	}
	c.cached = c.inner.Check(ctx)
	c.fetchedAt = c.now()
	c.valid = true
	return c.cached
}

// maintenancePayload is what a gated request gets back. The message is
// user-facing, so it is written for a person rather than echoing an internal
// reason code.
type maintenancePayload struct {
	Error   string `json:"error"`
	Message string `json:"message"`
}

// withMaintenanceGate refuses non-exempt requests while the database is not
// ready.
//
// This is the fail-closed half of booting without a database: the process comes
// up and stays observable, but it will not serve API traffic against a schema
// it disagrees with or a database it cannot reach.
func (s *Server) withMaintenanceGate(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if maintenanceExempt(r.URL.Path) {
			next.ServeHTTP(w, r)
			return
		}
		if readiness := s.readiness.Check(r.Context()); !readiness.Ready {
			// Tell caches and clients this is temporary.
			w.Header().Set("Retry-After", "15")
			writeJSON(w, http.StatusServiceUnavailable, maintenancePayload{
				Error:   "service_unavailable",
				Message: "HideVideo is temporarily unavailable. Please try again shortly.",
			})
			return
		}
		next.ServeHTTP(w, r)
	})
}
