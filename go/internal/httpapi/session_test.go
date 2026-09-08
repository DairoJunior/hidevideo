package httpapi

import (
	"net/http"
	"net/http/httptest"
	"net/netip"
	"testing"

	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// clientIPServer is the smallest thing that can answer the question: the
// decision reads nothing but the configured ranges and the request itself.
func clientIPServer(t *testing.T, ranges ...string) *Server {
	t.Helper()
	trusted := make([]netip.Prefix, 0, len(ranges))
	for _, entry := range ranges {
		prefix, err := netip.ParsePrefix(entry)
		if err != nil {
			t.Fatalf("test range %q: %v", entry, err)
		}
		trusted = append(trusted, prefix.Masked())
	}
	return &Server{cfg: config.Config{TrustedProxies: trusted}}
}

// The login lockout is keyed on (username, client address), so this one
// function decides both of the ways that key can fail: a caller who can choose
// their own address gets a fresh bucket per attempt and is never locked out, and
// a deployment where every caller shares the edge's address has one bucket for
// the whole internet. Each case below is named for whichever of those it stops.
func TestClientIPBelievesAForwardedHeaderOnlyFromAConfiguredProxy(t *testing.T) {
	cases := []struct {
		name    string
		trusted []string
		peer    string
		headers [][2]string
		want    string
	}{
		{
			name: "with nothing configured a spoofed header cannot rotate the attacker's own lockout key",
			peer: "203.0.113.9:53124",
			// The default has to be the old behaviour, or shipping this setting
			// would move an existing deployment's keys under it.
			headers: [][2]string{{"X-Forwarded-For", "1.2.3.4"}},
			want:    "203.0.113.9",
		},
		{
			name:    "a peer outside the configured ranges is not believed however it dresses the request",
			trusted: []string{"10.0.0.0/8"},
			peer:    "203.0.113.9:53124",
			headers: [][2]string{
				{"X-Forwarded-For", "1.2.3.4"},
				{"CF-Connecting-IP", "5.6.7.8"},
			},
			want: "203.0.113.9",
		},
		{
			name:    "the edge's own header wins, so nobody reasons about a chain the client wrote the front of",
			trusted: []string{"10.0.0.0/8"},
			peer:    "10.0.0.5:443",
			headers: [][2]string{
				{"CF-Connecting-IP", "203.0.113.9"},
				{"X-Forwarded-For", "1.2.3.4, 10.0.0.5"},
			},
			want: "203.0.113.9",
		},
		{
			name:    "the rightmost untrusted hop is the caller; the leftmost is whatever the client typed",
			trusted: []string{"10.0.0.0/8"},
			peer:    "10.0.0.5:443",
			headers: [][2]string{{"X-Forwarded-For", "9.9.9.9, 203.0.113.9, 10.0.0.5"}},
			want:    "203.0.113.9",
		},
		{
			name:    "a client's own header field is appended to rather than replaced, so its entries sit on the left",
			trusted: []string{"10.0.0.0/8"},
			peer:    "10.0.0.5:443",
			headers: [][2]string{
				{"X-Forwarded-For", "1.2.3.4"},
				{"X-Forwarded-For", "203.0.113.9, 10.0.0.5"},
			},
			want: "203.0.113.9",
		},
		{
			name:    "a chain naming another trusted proxy is stepped over, not taken as the caller",
			trusted: []string{"10.0.0.0/8", "192.0.2.0/24"},
			peer:    "10.0.0.5:443",
			headers: [][2]string{{"X-Forwarded-For", "203.0.113.9, 192.0.2.7, 10.0.0.5"}},
			want:    "203.0.113.9",
		},
		{
			name:    "a chain of nothing but our own proxies falls back to the peer rather than to no key at all",
			trusted: []string{"10.0.0.0/8"},
			peer:    "10.0.0.5:443",
			headers: [][2]string{{"X-Forwarded-For", "10.0.0.6, 10.0.0.5"}},
			want:    "10.0.0.5",
		},
		{
			name:    "a trusted peer that forwards nothing keeps the only address there is",
			trusted: []string{"10.0.0.0/8"},
			peer:    "10.0.0.5:443",
			want:    "10.0.0.5",
		},
		{
			name:    "a chain whose last hop is unreadable is dropped whole, because everything left of it is the client's",
			trusted: []string{"10.0.0.0/8"},
			peer:    "10.0.0.5:443",
			headers: [][2]string{{"X-Forwarded-For", "203.0.113.9, not-an-address"}},
			want:    "10.0.0.5",
		},
		{
			name:    "a malformed edge header does not fall through to the one a client can write",
			trusted: []string{"10.0.0.0/8"},
			peer:    "10.0.0.5:443",
			headers: [][2]string{
				{"CF-Connecting-IP", "not-an-address"},
				{"X-Forwarded-For", "203.0.113.9"},
			},
			want: "10.0.0.5",
		},
		{
			name:    "an IPv6 caller behind an IPv6 edge is keyed on itself instead of on the whole edge",
			trusted: []string{"2400:cb00::/32"},
			peer:    "[2400:cb00::1]:443",
			headers: [][2]string{{"X-Forwarded-For", "2001:db8::1, 2400:cb00::1"}},
			want:    "2001:db8::1",
		},
		{
			name:    "a hop carrying the source port is read, not discarded onto the edge's address",
			trusted: []string{"10.0.0.0/8"},
			peer:    "10.0.0.5:443",
			headers: [][2]string{{"X-Forwarded-For", "[2001:db8::1]:44321, 203.0.113.9:44322, 10.0.0.5"}},
			want:    "203.0.113.9",
		},
		{
			name:    "one address spelled several ways is one lockout bucket, not one per spelling",
			trusted: []string{"10.0.0.0/8"},
			peer:    "10.0.0.5:443",
			headers: [][2]string{{"X-Forwarded-For", "2001:0DB8:0000:0000:0000:0000:0000:0001"}},
			want:    "2001:db8::1",
		},
		{
			name:    "a trusted IPv4 proxy seen through a dual-stack listener is still trusted",
			trusted: []string{"10.0.0.0/8"},
			peer:    "[::ffff:10.0.0.5]:443",
			headers: [][2]string{{"X-Forwarded-For", "203.0.113.9"}},
			want:    "203.0.113.9",
		},
		{
			name:    "a peer address that does not parse is never traded for a header that cannot be checked",
			trusted: []string{"10.0.0.0/8"},
			peer:    "@unix-socket",
			headers: [][2]string{{"X-Forwarded-For", "203.0.113.9"}},
			want:    "@unix-socket",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			server := clientIPServer(t, tc.trusted...)
			req := httptest.NewRequest(http.MethodPost, "/api/auth/login", nil)
			req.RemoteAddr = tc.peer
			for _, header := range tc.headers {
				req.Header.Add(header[0], header[1])
			}
			if got := server.clientIP(req); got != tc.want {
				t.Errorf("clientIP: got %q, want %q", got, tc.want)
			}
		})
	}
}

// withRemoteAddr stages the direct peer, which is otherwise whatever
// httptest.NewRequest invents.
func withRemoteAddr(addr string) func(*http.Request) {
	return func(r *http.Request) { r.RemoteAddr = addr }
}

// What the limiter is actually asked about is the point of all of the above: a
// deployment behind an edge must count failures per caller, not per edge, or
// the first attacker to trip the threshold locks every other user out of login.
func TestTheLoginLockoutKeysOnTheForwardedCallerBehindATrustedProxy(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.server.cfg.TrustedProxies = []netip.Prefix{netip.MustParsePrefix("192.0.2.0/24")}

	h.call(t, http.MethodPost, "/api/auth/login",
		map[string]string{"username": "admin", "password": "wrong"},
		withRemoteAddr("192.0.2.10:443"),
		withHeader("X-Forwarded-For", "203.0.113.9, 192.0.2.10"))

	if len(h.logins.keys) != 1 || h.logins.keys[0] != "203.0.113.9" {
		t.Errorf("lockout key: got %v, want [203.0.113.9]", h.logins.keys)
	}
}

// And the same request with nothing configured must key on the peer, which is
// the behaviour every deployment has today. If this changed, an upgrade would
// silently reset every lockout in flight and diverge from the Python app, which
// reads the same rows and derives the key from its own socket.
func TestWithNoTrustedProxiesTheLockoutKeyIsStillTheDirectPeer(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	h.call(t, http.MethodPost, "/api/auth/login",
		map[string]string{"username": "admin", "password": "wrong"},
		withRemoteAddr("192.0.2.10:443"),
		withHeader("X-Forwarded-For", "203.0.113.9"))

	if len(h.logins.keys) != 1 || h.logins.keys[0] != "192.0.2.10" {
		t.Errorf("lockout key: got %v, want [192.0.2.10]", h.logins.keys)
	}
}
