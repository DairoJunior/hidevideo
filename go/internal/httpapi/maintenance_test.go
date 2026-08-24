package httpapi

import (
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/db"
)

type countingReadiness struct {
	calls  atomic.Int64
	result db.Readiness
}

func (c *countingReadiness) Check(context.Context) db.Readiness {
	c.calls.Add(1)
	return c.result
}

// Booting without a database is only safe if traffic is actually withheld. The
// health endpoints stay reachable because that is when an operator needs them
// most.
func TestMaintenanceGateWithholdsTrafficButNotHealth(t *testing.T) {
	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	ready := &countingReadiness{result: db.Readiness{Reason: db.ReasonUnreachable}}
	cfg := config.Config{InternalToken: "t", ObjectStorageBackend: "r2"}
	handler := New(cfg, Deps{Readiness: ready, Jobs: &fakeJobWriter{}, Log: log}).Handler()

	// A worker callback must be refused while the database is unusable —
	// otherwise it would fail deeper in, after the worker believed it reported.
	rec := post(t, handler, "/internal/jobs/j/progress", "t", `{"worker_id":"w","percent":1,"stage":"s"}`)
	if rec.Code != http.StatusServiceUnavailable {
		t.Errorf("callback during maintenance: got %d, want 503", rec.Code)
	}
	if rec.Header().Get("Retry-After") == "" {
		t.Error("a 503 should tell the caller when to come back")
	}

	// Health must answer regardless.
	for _, path := range []string{"/health/live", "/health/ready"} {
		req := httptest.NewRequest(http.MethodGet, path, nil)
		rr := httptest.NewRecorder()
		handler.ServeHTTP(rr, req)
		if path == "/health/live" && rr.Code != http.StatusOK {
			t.Errorf("%s: got %d, want 200 even during maintenance", path, rr.Code)
		}
		if path == "/health/ready" && rr.Code != http.StatusServiceUnavailable {
			t.Errorf("%s: got %d, want 503", path, rr.Code)
		}
	}
}

func TestMaintenanceGateLetsTrafficThroughWhenReady(t *testing.T) {
	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	ready := &countingReadiness{result: db.Readiness{Ready: true, Reason: db.ReasonReady, Revision: "0008"}}
	cfg := config.Config{InternalToken: "t", ObjectStorageBackend: "r2"}
	writer := &fakeJobWriter{outcome: jobsOutcomeApplied()}
	handler := New(cfg, Deps{Readiness: ready, Jobs: writer, Log: log}).Handler()

	rec := post(t, handler, "/internal/jobs/j/progress", "t", `{"worker_id":"w","percent":1,"stage":"s"}`)
	if rec.Code != http.StatusOK {
		t.Errorf("got %d, want 200 when ready", rec.Code)
	}
}

// Without caching, a slow database would be queried once per request and turn
// an incident into a pile-up. Python caches for 5s; match it.
func TestReadinessIsCached(t *testing.T) {
	inner := &countingReadiness{result: db.Readiness{Ready: true, Reason: db.ReasonReady}}
	cached := newCachedReadiness(inner, 5*time.Second)

	now := time.Unix(1_700_000_000, 0)
	cached.now = func() time.Time { return now }

	for range 20 {
		cached.Check(context.Background())
	}
	if got := inner.calls.Load(); got != 1 {
		t.Errorf("checks within the TTL: got %d database queries, want 1", got)
	}

	// Past the TTL it must refresh, or a recovered database would never be
	// noticed.
	now = now.Add(6 * time.Second)
	cached.Check(context.Background())
	if got := inner.calls.Load(); got != 2 {
		t.Errorf("after the TTL: got %d queries, want 2", got)
	}
}
