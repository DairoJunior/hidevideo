package httpapi

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/db"
)

type fakeReadiness struct{ result db.Readiness }

func (f fakeReadiness) Check(context.Context) db.Readiness { return f.result }

func newServer(t *testing.T, readiness db.Readiness, cfg config.Config) http.Handler {
	t.Helper()
	// Discard logs: the 503 paths log a warning by design and that is not what
	// these tests are asserting.
	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	return New(cfg, Deps{Readiness: fakeReadiness{readiness}, Jobs: &fakeJobWriter{}, Log: log}).Handler()
}

func get(t *testing.T, handler http.Handler, path string) (*http.Response, map[string]any) {
	t.Helper()
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
	res := rec.Result()

	var body map[string]any
	if err := json.NewDecoder(res.Body).Decode(&body); err != nil {
		t.Fatalf("decode %s: %v", path, err)
	}
	return res, body
}

func TestLiveIsAlwaysAlive(t *testing.T) {
	handler := newServer(t, db.Readiness{}, config.Config{})
	res, body := get(t, handler, "/health/live")

	if res.StatusCode != http.StatusOK {
		t.Errorf("status: got %d, want 200", res.StatusCode)
	}
	// Liveness must not depend on the database: a 503 here would make an
	// orchestrator restart a process that is running perfectly well.
	if body["status"] != "alive" {
		t.Errorf("body: got %v, want status=alive", body)
	}
}

// The exact payload the Python app returns, so the two are interchangeable
// behind the edge router.
func TestReadyMatchesPythonPayload(t *testing.T) {
	handler := newServer(t, db.Readiness{
		Ready: true, Reason: db.ReasonReady, Revision: "0008",
	}, config.Config{})
	res, body := get(t, handler, "/health/ready")

	if res.StatusCode != http.StatusOK {
		t.Errorf("status: got %d, want 200", res.StatusCode)
	}
	want := map[string]any{
		"ready": true, "reason": "ready", "revision": "0008",
		"direct_r2_upload": false, "desktop_pairing": false,
	}
	for k, v := range want {
		if body[k] != v {
			t.Errorf("%s: got %v, want %v", k, body[k], v)
		}
	}
	if len(body) != len(want) {
		t.Errorf("unexpected keys: got %v, want exactly %v", keys(body), keys(want))
	}
}

// The gate has to fail closed. A rollout that serves traffic against a schema
// it disagrees with is the failure this endpoint exists to prevent.
func TestReadyIs503WhenNotReady(t *testing.T) {
	cases := []struct {
		name     string
		state    db.Readiness
		revision any
	}{
		{
			name:     "schema behind or ahead of this build",
			state:    db.Readiness{Reason: db.ReasonMigrationPending, Revision: "0007"},
			revision: "0007",
		},
		{
			// Python's dataclass leaves revision at None here, so the JSON
			// must carry null rather than an empty string.
			name:     "database unreachable",
			state:    db.Readiness{Reason: db.ReasonUnreachable},
			revision: nil,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			handler := newServer(t, tc.state, config.Config{})
			res, body := get(t, handler, "/health/ready")

			if res.StatusCode != http.StatusServiceUnavailable {
				t.Errorf("status: got %d, want 503", res.StatusCode)
			}
			if body["ready"] != false {
				t.Errorf("ready: got %v, want false", body["ready"])
			}
			if body["reason"] != tc.state.Reason {
				t.Errorf("reason: got %v, want %q", body["reason"], tc.state.Reason)
			}
			if body["revision"] != tc.revision {
				t.Errorf("revision: got %#v, want %#v", body["revision"], tc.revision)
			}
		})
	}
}

func TestSecurityHeadersOnEveryResponse(t *testing.T) {
	// Applied even on a 503, which is when a proxy is most likely to be
	// handling the response.
	handler := newServer(t, db.Readiness{Reason: db.ReasonUnreachable}, config.Config{})
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/health/ready", nil))

	want := map[string]string{
		"X-Content-Type-Options": "nosniff",
		"X-Frame-Options":        "DENY",
		"Referrer-Policy":        "no-referrer",
		"Cache-Control":          "no-store",
	}
	for header, value := range want {
		if got := rec.Header().Get(header); got != value {
			t.Errorf("%s: got %q, want %q", header, got, value)
		}
	}
	// Claiming HSTS over plain HTTP would be a lie, and pinning it from a
	// local run could poison a developer's browser for the real domain.
	if got := rec.Header().Get("Strict-Transport-Security"); got != "" {
		t.Errorf("HSTS should be absent when cookies are not secure, got %q", got)
	}
}

func TestHSTSOnlyWhenCookiesAreSecure(t *testing.T) {
	handler := newServer(t, db.Readiness{Ready: true, Reason: db.ReasonReady},
		config.Config{CookieSecure: true})
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/health/live", nil))

	if got := rec.Header().Get("Strict-Transport-Security"); got == "" {
		t.Error("HSTS should be set when serving over HTTPS")
	}
}

// Routes that have not been cut over must 404 here rather than answer, so the
// edge router's path split is the only thing deciding who serves what.
func TestUnmigratedRoutesAreNotServed(t *testing.T) {
	handler := newServer(t, db.Readiness{Ready: true}, config.Config{})
	// The list shrinks as the cutover proceeds; everything Go serves is
	// covered by its own tests. What is left are the surfaces Phase 3 and
	// Phase 4 still owe: the legacy chunked upload, the admin API, desktop
	// pairing, billing, and the pages.
	//
	// /api/upload-reference-face stays here on purpose. Its replacement is
	// POST /api/reference-face, which takes an upload id rather than a file —
	// the old path is the legacy page's, and it takes the multipart form this
	// tier has no reason to grow.
	for _, path := range []string{
		"/api/uploads/start", "/api/upload-reference-face",
		"/api/admin/workers", "/api/auth/desktop/authorize", "/", "/admin",
	} {
		rec := httptest.NewRecorder()
		handler.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
		if rec.Code != http.StatusNotFound {
			t.Errorf("%s: got %d, want 404 (still served by FastAPI)", path, rec.Code)
		}
	}
}

func keys(m map[string]any) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	return out
}
