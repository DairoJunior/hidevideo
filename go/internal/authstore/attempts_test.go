package authstore

import "testing"

// The counters are keyed on (normalized username, client address) and both
// halves matter: the username so "Admin" and " admin " share a lockout, and the
// address so one attacker cannot lock a known account out for everyone else.
func TestIdentity(t *testing.T) {
	cases := []struct {
		username, ip     string
		wantName, wantIP string
	}{
		{" Admin ", "203.0.113.7", "admin", "203.0.113.7"},
		{"ADMIN@HIDEVIDEO.PRO", "", "admin@hidevideo.pro", ""},
		{"", "::1", "", "::1"},
	}
	for _, tc := range cases {
		name, ip := identity(tc.username, tc.ip)
		if name != tc.wantName || ip != tc.wantIP {
			t.Errorf("identity(%q, %q) = (%q, %q), want (%q, %q)",
				tc.username, tc.ip, name, ip, tc.wantName, tc.wantIP)
		}
	}
}

// client_key is a varchar(128); an oversized forwarded address must be
// truncated rather than failing the insert and quietly disabling the limiter.
func TestIdentityTruncatesTheClientKey(t *testing.T) {
	long := ""
	for range 200 {
		long += "a"
	}
	_, ip := identity("someone", long)
	if len(ip) != clientKeyLimit {
		t.Errorf("client key length: got %d, want %d", len(ip), clientKeyLimit)
	}
}
