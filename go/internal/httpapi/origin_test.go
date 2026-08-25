package httpapi

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/config"
)

func requestWithOrigin(host, origin string) *http.Request {
	r := httptest.NewRequest(http.MethodPost, "/api/admin/models/promote", nil)
	r.Host = host
	if origin != "" {
		r.Header.Set("Origin", origin)
	} else {
		r.Header.Del("Origin")
	}
	return r
}

// The configured values arrive already normalised — that is the config layer's
// job, and config_test.go covers it — so these build the Config directly.
func serverWithOrigins(origins ...string) *Server {
	return &Server{cfg: config.Config{AllowedOrigins: origins}}
}

// With the setting in place the answer no longer depends on what the edge did to
// Host, which is the whole point of it existing.
func TestConfiguredOriginIsIndependentOfHost(t *testing.T) {
	s := serverWithOrigins("https://hidevideo.pro")

	// The shape that used to fail: an edge fetching the origin server by its own
	// name, so Host is the Fly hostname while Origin is still the public one.
	if !s.sameOrigin(requestWithOrigin("hidevideo-api.fly.dev", "https://hidevideo.pro")) {
		t.Error("a configured origin should be accepted whatever Host says")
	}
	// And the converse: arriving on the right Host does not launder a wrong
	// Origin, which host-to-host comparison would have allowed.
	if s.sameOrigin(requestWithOrigin("evil.example", "https://evil.example")) {
		t.Error("an unconfigured origin was accepted because it matched Host")
	}
}

func TestTheIncomingOriginHeaderIsNormalised(t *testing.T) {
	s := serverWithOrigins("https://hidevideo.pro")

	for _, origin := range []string{
		"https://hidevideo.pro",
		"https://HIDEVIDEO.PRO",
		"https://hidevideo.pro:443",
		"https://hidevideo.pro/",
	} {
		if !s.sameOrigin(requestWithOrigin("hidevideo.pro", origin)) {
			t.Errorf("%q is the configured origin written differently", origin)
		}
	}
	// A non-default port is part of the origin and must not be folded away.
	if s.sameOrigin(requestWithOrigin("hidevideo.pro", "https://hidevideo.pro:8443")) {
		t.Error("a different port is a different origin")
	}
	// Scheme is part of it too — the fallback form cannot see this, which is one
	// reason the setting is the better answer.
	if s.sameOrigin(requestWithOrigin("hidevideo.pro", "http://hidevideo.pro")) {
		t.Error("http and https are different origins")
	}
}

func TestMultipleOriginsAreAccepted(t *testing.T) {
	s := serverWithOrigins("https://hidevideo.pro", "https://www.hidevideo.pro")

	for _, origin := range []string{"https://hidevideo.pro", "https://www.hidevideo.pro"} {
		if !s.sameOrigin(requestWithOrigin("hidevideo.pro", origin)) {
			t.Errorf("%q is configured and should be accepted", origin)
		}
	}
	if s.sameOrigin(requestWithOrigin("hidevideo.pro", "https://other.hidevideo.pro")) {
		t.Error("an origin outside the list was accepted")
	}
}

// Unset, both checks behave exactly as they did before the setting existed, so
// adding it is a hardening step rather than a flag day.
func TestWithoutTheSettingTheHostIsStillTheComparison(t *testing.T) {
	s := serverWithOrigins()
	if len(s.cfg.AllowedOrigins) != 0 {
		t.Fatalf("expected no configured origins, got %v", s.cfg.AllowedOrigins)
	}

	if !s.sameOrigin(requestWithOrigin("hidevideo.pro", "https://hidevideo.pro")) {
		t.Error("an origin matching Host should be accepted")
	}
	if s.sameOrigin(requestWithOrigin("hidevideo.pro", "https://evil.example")) {
		t.Error("an origin not matching Host should be refused")
	}
}

// The one point the two call sites disagree on, and both are right: only a
// browser can be made to send a request it did not intend, and a browser always
// sends Origin.
func TestAMissingOriginSplitsTheTwoChecks(t *testing.T) {
	for _, s := range []*Server{serverWithOrigins(), serverWithOrigins("https://hidevideo.pro")} {
		if s.sameOrigin(requestWithOrigin("hidevideo.pro", "")) {
			t.Error("an admin mutation with no Origin should be refused")
		}
		if !s.checkWebSocketOrigin(requestWithOrigin("hidevideo.pro", "")) {
			t.Error("a websocket handshake with no Origin should be allowed, as gorilla's default does")
		}
	}
}

// The websocket check is otherwise the same decision, so a configured list
// tightens both or neither.
func TestTheWebSocketCheckHonoursTheConfiguredList(t *testing.T) {
	s := serverWithOrigins("https://hidevideo.pro")

	if !s.checkWebSocketOrigin(requestWithOrigin("hidevideo-api.fly.dev", "https://hidevideo.pro")) {
		t.Error("a configured origin should upgrade whatever Host says")
	}
	if s.checkWebSocketOrigin(requestWithOrigin("hidevideo.pro", "https://evil.example")) {
		t.Error("an unconfigured origin should not upgrade")
	}
}
