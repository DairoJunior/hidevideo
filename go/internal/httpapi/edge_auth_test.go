package httpapi

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/db"
)

const testEdgeToken = "edge-secret-value"

func edgeRequest(t *testing.T, handler http.Handler, path, header string) int {
	t.Helper()
	req := httptest.NewRequest(http.MethodGet, path, nil)
	if header != "" {
		req.Header.Set(EdgeAuthHeader, header)
	}
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	return rec.Result().StatusCode
}

func edgeServer(t *testing.T, token string) http.Handler {
	t.Helper()
	return newServer(t, db.Readiness{Ready: true, Reason: db.ReasonReady, Revision: config.ExpectedRevision},
		config.Config{EdgeAuthToken: token})
}

// The default, and every deployment that existed before this check: no token
// configured, nothing refused. A local stack has no Worker in front of it, so a
// check that demanded the header unconditionally would refuse every request.
func TestEdgeAuthIsDisabledWithoutAToken(t *testing.T) {
	handler := edgeServer(t, "")
	if status := edgeRequest(t, handler, "/api/config-schema", ""); status == http.StatusForbidden {
		t.Errorf("no token configured: got 403, want the request to pass through")
	}
}

func TestEdgeAuthRefusesTheApiSurfaceWithoutTheHeader(t *testing.T) {
	handler := edgeServer(t, testEdgeToken)

	for _, path := range []string{"/api/config-schema", "/ws/progress/some-id"} {
		t.Run(path, func(t *testing.T) {
			if status := edgeRequest(t, handler, path, ""); status != http.StatusForbidden {
				t.Errorf("missing header: got %d, want 403", status)
			}
			if status := edgeRequest(t, handler, path, "wrong-value"); status != http.StatusForbidden {
				t.Errorf("wrong header: got %d, want 403", status)
			}
			if status := edgeRequest(t, handler, path, testEdgeToken); status == http.StatusForbidden {
				t.Errorf("correct header: got 403, want the request to pass through")
			}
		})
	}
}

// The two exemptions, and the reason this middleware is not simply "every
// route". Beam reaches the callbacks at the Fly hostname without passing through
// Cloudflare, and Fly's health checks reach the machine directly — so requiring
// an edge header on either would break the thing it is meant to protect.
func TestEdgeAuthExemptsWhatTheEdgeDoesNotPublish(t *testing.T) {
	handler := edgeServer(t, testEdgeToken)

	for _, path := range []string{
		"/health/live",
		"/health/ready",
		"/internal/jobs/some-id/progress",
	} {
		t.Run(path, func(t *testing.T) {
			if status := edgeRequest(t, handler, path, ""); status == http.StatusForbidden {
				t.Errorf("%s: got 403, want the edge check to exempt it", path)
			}
		})
	}
}
