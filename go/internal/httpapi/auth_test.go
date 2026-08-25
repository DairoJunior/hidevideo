package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/authcrypto"
	"github.com/DairoJunior/hidevideo/go/internal/config"
	"github.com/DairoJunior/hidevideo/go/internal/db"
	"github.com/DairoJunior/hidevideo/go/internal/progress"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// --- fakes ----------------------------------------------------------------

type fakeUsers struct {
	byID   map[string]users.User
	byName map[string]string // normalized username -> id

	listErr   error
	createErr error
	updateErr error

	created []users.User
	updated []users.User
	deleted []string
}

func newFakeUsers(records ...users.User) *fakeUsers {
	f := &fakeUsers{byID: map[string]users.User{}, byName: map[string]string{}}
	for _, record := range records {
		f.byID[record.ID] = record
		f.byName[users.NormalizeUsername(record.Username)] = record.ID
	}
	return f
}

func (f *fakeUsers) GetByUsername(_ context.Context, username string) (*users.User, error) {
	id, ok := f.byName[users.NormalizeUsername(username)]
	if !ok {
		return nil, users.ErrNotFound
	}
	record := f.byID[id]
	return &record, nil
}

func (f *fakeUsers) GetByID(_ context.Context, id string) (*users.User, error) {
	record, ok := f.byID[id]
	if !ok {
		return nil, users.ErrNotFound
	}
	return &record, nil
}

func (f *fakeUsers) List(context.Context) ([]users.User, error) {
	if f.listErr != nil {
		return nil, f.listErr
	}
	out := make([]users.User, 0, len(f.byID))
	for _, record := range f.byID {
		out = append(out, record)
	}
	return out, nil
}

func (f *fakeUsers) Create(_ context.Context, user users.User) error {
	if f.createErr != nil {
		return f.createErr
	}
	f.created = append(f.created, user)
	return nil
}

func (f *fakeUsers) Update(_ context.Context, user users.User) error {
	if f.updateErr != nil {
		return f.updateErr
	}
	f.updated = append(f.updated, user)
	f.byID[user.ID] = user
	return nil
}

func (f *fakeUsers) SoftDelete(_ context.Context, id string) (bool, error) {
	if _, ok := f.byID[id]; !ok {
		return false, nil
	}
	f.deleted = append(f.deleted, id)
	delete(f.byID, id)
	return true, nil
}

type fakeLogins struct {
	locked    time.Duration
	lockErr   error
	failures  int
	successes int
	// keys records the client address the limiter was asked about, so a test
	// can assert which address a lockout would actually be counted against.
	keys []string
}

func (f *fakeLogins) IsLocked(_ context.Context, _, ip string) (time.Duration, error) {
	f.keys = append(f.keys, ip)
	return f.locked, f.lockErr
}
func (f *fakeLogins) RecordFailure(context.Context, string, string) error {
	f.failures++
	return nil
}
func (f *fakeLogins) RecordSuccess(context.Context, string, string) error {
	f.successes++
	return nil
}

type fakeSessions struct {
	revoked       map[string]bool
	revokeErr     error
	lookupErr     error
	desktopActive bool
	desktopErr    error

	revocations []string
}

func newFakeSessions() *fakeSessions {
	return &fakeSessions{revoked: map[string]bool{}, desktopActive: true}
}

func (f *fakeSessions) Revoke(_ context.Context, tokenID, _ string, _ time.Time) error {
	if f.revokeErr != nil {
		return f.revokeErr
	}
	f.revocations = append(f.revocations, tokenID)
	f.revoked[tokenID] = true
	return nil
}

func (f *fakeSessions) IsRevoked(_ context.Context, tokenID string) (bool, error) {
	return f.revoked[tokenID], f.lookupErr
}

func (f *fakeSessions) DesktopSessionActive(context.Context, string, string, time.Time) (bool, error) {
	return f.desktopActive, f.desktopErr
}

// --- harness --------------------------------------------------------------

const (
	testSecret   = "auth-handler-test-secret"
	adminID      = "83da1ef5-5ff0-4a57-a155-9185633ec722"
	regularID    = "11111111-2222-3333-4444-555555555555"
	testPassword = "correct horse battery staple"
	// Deterministic id source, so a minted token's jti is predictable.
	stubID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
)

type harness struct {
	server   *Server
	handler  http.Handler
	users    *fakeUsers
	logins   *fakeLogins
	sessions *fakeSessions
	jobs     *fakeJobReader
	broker   *progress.Broker
	now      time.Time
}

func newAuthHarness(t *testing.T, records ...users.User) *harness {
	t.Helper()
	h := &harness{
		users:    newFakeUsers(records...),
		logins:   &fakeLogins{},
		sessions: newFakeSessions(),
		jobs:     &fakeJobReader{},
		broker:   progress.New(),
		now:      time.Unix(1_700_000_000, 0).UTC(),
	}
	cfg := config.Config{
		AuthSecret: []byte(testSecret),
		CookieName: "adv_session",
		TokenTTL:   12 * time.Hour,
		// The loader always supplies these; a zero ceiling would refuse every
		// upload, so the harness carries the same defaults.
		Uploads: config.UploadConfig{
			PartSizeBytes: 16 << 20,
			URLTTL:        30 * time.Minute,
			MaxVideoBytes: 300 << 20,
			MaxImageBytes: 20 << 20,
		},
	}
	h.server = New(cfg, Deps{
		Readiness: fakeReadiness{db.Readiness{Ready: true, Reason: db.ReasonReady}},
		Jobs:      &fakeJobWriter{},
		JobReader: h.jobs,
		Progress:  h.broker,
		Users:     h.users,
		Logins:    h.logins,
		Sessions:  h.sessions,
		Log:       slog.New(slog.NewTextHandler(io.Discard, nil)),
	})
	h.server.now = func() time.Time { return h.now }
	h.server.newID = func() (string, error) { return stubID, nil }
	h.handler = h.server.Handler()
	return h
}

func testUser(t *testing.T, id, username, role string) users.User {
	t.Helper()
	hash, err := authcrypto.HashPassword(testPassword, []byte("fixed-salt-16byt"))
	if err != nil {
		t.Fatalf("hash: %v", err)
	}
	return users.User{
		ID: id, Username: username, PasswordHash: hash, Role: role,
		Active: true, CreatedAt: time.Unix(1_600_000_000, 0).UTC(),
	}
}

// call sends a request and returns the response plus its decoded body.
func (h *harness) call(t *testing.T, method, path string, body any, opts ...func(*http.Request)) (*http.Response, map[string]any) {
	t.Helper()
	var reader io.Reader
	if body != nil {
		encoded, err := json.Marshal(body)
		if err != nil {
			t.Fatalf("marshal: %v", err)
		}
		reader = strings.NewReader(string(encoded))
	}
	req := httptest.NewRequest(method, path, reader)
	for _, opt := range opts {
		opt(req)
	}
	rec := httptest.NewRecorder()
	h.handler.ServeHTTP(rec, req)
	res := rec.Result()

	decoded := map[string]any{}
	raw, _ := io.ReadAll(res.Body)
	// An unrouted path is answered by net/http's mux in text/plain, which is a
	// legitimate response from this server — so only a body that claims to be
	// JSON is required to parse as JSON.
	if strings.HasPrefix(res.Header.Get("Content-Type"), "application/json") && len(raw) > 0 {
		if err := json.Unmarshal(raw, &decoded); err != nil {
			t.Fatalf("%s %s: body is not JSON: %s", method, path, raw)
		}
	}
	return res, decoded
}

// raw returns the response body verbatim, for the few assertions that are
// about the bytes on the wire rather than the decoded value.
func (h *harness) raw(t *testing.T, method, path string, body any, opts ...func(*http.Request)) string {
	t.Helper()
	var reader io.Reader
	if body != nil {
		encoded, err := json.Marshal(body)
		if err != nil {
			t.Fatalf("marshal: %v", err)
		}
		reader = strings.NewReader(string(encoded))
	}
	req := httptest.NewRequest(method, path, reader)
	for _, opt := range opts {
		opt(req)
	}
	rec := httptest.NewRecorder()
	h.handler.ServeHTTP(rec, req)
	return rec.Body.String()
}

// token mints a session the way the server would, for authenticating requests.
func (h *harness) token(t *testing.T, user users.User, mutate func(*authcrypto.Claims)) string {
	t.Helper()
	claims := authcrypto.Claims{
		Subject: user.ID, Username: user.Username, Role: user.Role,
		IssuedAt:   h.now.Unix(),
		ExpiresAt:  h.now.Add(time.Hour).Unix(),
		ClientType: "web",
		TokenID:    "0123456789abcdef0123456789abcdef",
	}
	if mutate != nil {
		mutate(&claims)
	}
	token, err := authcrypto.EncodeToken(claims, []byte(testSecret))
	if err != nil {
		t.Fatalf("encode: %v", err)
	}
	return token
}

func withCookie(name, value string) func(*http.Request) {
	return func(r *http.Request) { r.AddCookie(&http.Cookie{Name: name, Value: value}) }
}

func withBearer(token string) func(*http.Request) {
	return func(r *http.Request) { r.Header.Set("Authorization", "Bearer "+token) }
}

func sessionCookie(t *testing.T, res *http.Response, name string) *http.Cookie {
	t.Helper()
	for _, cookie := range res.Cookies() {
		if cookie.Name == name {
			return cookie
		}
	}
	return nil
}

// --- login ----------------------------------------------------------------

func TestLoginIssuesASession(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	res, body := h.call(t, http.MethodPost, "/api/auth/login",
		map[string]string{"username": " Admin ", "password": testPassword})

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	user, ok := body["user"].(map[string]any)
	if !ok {
		t.Fatalf("body: got %v, want a user object", body)
	}
	if user["username"] != "admin" || user["role"] != "admin" {
		t.Errorf("user: got %v", user)
	}
	// An admin's grants are derived, not stored, so login must already report
	// the full set — the frontend renders its module list straight from this.
	if modules, _ := user["allowed_modules"].([]any); len(modules) != len(users.AllModules) {
		t.Errorf("allowed_modules: got %v, want all %d", user["allowed_modules"], len(users.AllModules))
	}
	if h.logins.successes != 1 {
		t.Errorf("a successful login must clear the failure counters")
	}

	cookie := sessionCookie(t, res, "adv_session")
	if cookie == nil {
		t.Fatal("no session cookie was set")
	}
	if !cookie.HttpOnly {
		t.Error("the session cookie must be httpOnly: script access is account takeover after any XSS")
	}
	if cookie.SameSite != http.SameSiteStrictMode {
		t.Error("the session cookie must be SameSite=Strict")
	}
	if cookie.MaxAge != int((12 * time.Hour).Seconds()) {
		t.Errorf("cookie lifetime: got %d, want the token TTL", cookie.MaxAge)
	}

	// The cookie must be a token this server itself accepts.
	claims, err := authcrypto.DecodeToken(cookie.Value, []byte(testSecret), h.now)
	if err != nil {
		t.Fatalf("the issued cookie does not decode: %v", err)
	}
	if claims.Subject != adminID || claims.ClientType != "web" {
		t.Errorf("claims: got %+v", claims)
	}
	// uuid4().hex — 32 hex characters, no separators — because the revocation
	// key is sha256 over this exact string on both stacks.
	if len(claims.TokenID) != 32 || strings.Contains(claims.TokenID, "-") {
		t.Errorf("jti: got %q, want 32 hex characters", claims.TokenID)
	}
}

func TestLoginSecureCookieFollowsConfig(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	h.server.cfg.CookieSecure = true
	h.handler = h.server.Handler()

	res, _ := h.call(t, http.MethodPost, "/api/auth/login",
		map[string]string{"username": "admin", "password": testPassword})

	if cookie := sessionCookie(t, res, "adv_session"); cookie == nil || !cookie.Secure {
		t.Error("AUTH_COOKIE_SECURE=1 must mark the session cookie Secure")
	}
}

func TestLoginRejections(t *testing.T) {
	cases := []struct {
		name       string
		body       map[string]any
		setup      func(*harness)
		status     int
		detail     string
		wantFailed int
	}{
		{
			name:       "wrong password",
			body:       map[string]any{"username": "admin", "password": "nope-nope-nope"},
			status:     http.StatusUnauthorized,
			detail:     "Invalid credentials",
			wantFailed: 1,
		},
		{
			// Same status and same message as a wrong password: anything else
			// is a username oracle.
			name:       "unknown username",
			body:       map[string]any{"username": "nobody", "password": testPassword},
			status:     http.StatusUnauthorized,
			detail:     "Invalid credentials",
			wantFailed: 1,
		},
		{
			name: "disabled account",
			body: map[string]any{"username": "admin", "password": testPassword},
			setup: func(h *harness) {
				record := h.users.byID[adminID]
				record.Active = false
				h.users.byID[adminID] = record
			},
			status: http.StatusForbidden,
			detail: "Account disabled",
			// Correct credentials: counting this would let an operator's own
			// disabled account accumulate a lockout.
			wantFailed: 0,
		},
		{
			name:   "locked out",
			body:   map[string]any{"username": "admin", "password": testPassword},
			setup:  func(h *harness) { h.logins.locked = 90 * time.Second },
			status: http.StatusTooManyRequests,
			detail: "Too many attempts. Try again in 90s.",
		},
		{
			name:   "empty username",
			body:   map[string]any{"username": "", "password": testPassword},
			status: http.StatusUnprocessableEntity,
		},
		{
			name:   "oversized password",
			body:   map[string]any{"username": "admin", "password": strings.Repeat("x", 257)},
			status: http.StatusUnprocessableEntity,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			h := newAuthHarness(t, testUser(t, adminID, "admin", users.RoleAdmin))
			if tc.setup != nil {
				tc.setup(h)
			}
			res, body := h.call(t, http.MethodPost, "/api/auth/login", tc.body)

			if res.StatusCode != tc.status {
				t.Fatalf("status: got %d, want %d (%v)", res.StatusCode, tc.status, body)
			}
			if tc.detail != "" && body["detail"] != tc.detail {
				t.Errorf("detail: got %v, want %q", body["detail"], tc.detail)
			}
			if _, leaked := body["user"]; leaked {
				t.Error("a rejected login must not return an account")
			}
			if sessionCookie(t, res, "adv_session") != nil {
				t.Error("a rejected login must not set a session cookie")
			}
			if tc.wantFailed != 0 && h.logins.failures != tc.wantFailed {
				t.Errorf("failures recorded: got %d, want %d", h.logins.failures, tc.wantFailed)
			}
		})
	}
}

// An unknown username must still cost a key derivation, or the response time
// alone enumerates accounts.
func TestLoginDoesNotShortCircuitOnUnknownUser(t *testing.T) {
	h := newAuthHarness(t)

	start := time.Now()
	h.call(t, http.MethodPost, "/api/auth/login",
		map[string]string{"username": "nobody", "password": testPassword})
	elapsed := time.Since(start)

	// 200k PBKDF2 iterations are not free anywhere; a short-circuit would come
	// back in microseconds.
	if elapsed < 5*time.Millisecond {
		t.Errorf("unknown-username login returned in %v — the dummy hash was skipped", elapsed)
	}
}

// --- 2FA at login ---------------------------------------------------------

const totpSecret = "JBSWY3DPEHPK3PXP"

func enrolled(t *testing.T, id, username, role string) users.User {
	t.Helper()
	user := testUser(t, id, username, role)
	user.TOTPSecret = totpSecret
	user.TOTPEnabled = true
	return user
}

func TestLoginPromptsForSecondFactor(t *testing.T) {
	h := newAuthHarness(t, enrolled(t, adminID, "admin", users.RoleAdmin))

	res, body := h.call(t, http.MethodPost, "/api/auth/login",
		map[string]string{"username": "admin", "password": testPassword})

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	if body["twofa_required"] != true {
		t.Errorf("body: got %v, want twofa_required=true", body)
	}
	// The whole point: correct password, no session until the code lands.
	if sessionCookie(t, res, "adv_session") != nil {
		t.Error("a session was issued before the second factor was checked")
	}
	if _, leaked := body["user"]; leaked {
		t.Error("the account was disclosed before the second factor was checked")
	}
}

func TestLoginAcceptsAValidSecondFactor(t *testing.T) {
	h := newAuthHarness(t, enrolled(t, adminID, "admin", users.RoleAdmin))

	code, err := authcrypto.HOTP(totpSecret, uint64(h.now.Unix()/30))
	if err != nil {
		t.Fatalf("hotp: %v", err)
	}
	res, body := h.call(t, http.MethodPost, "/api/auth/login", map[string]string{
		"username": "admin", "password": testPassword, "totp_code": code,
	})

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	if sessionCookie(t, res, "adv_session") == nil {
		t.Error("no session cookie after a valid 2FA code")
	}
}

func TestLoginRejectsABadSecondFactor(t *testing.T) {
	h := newAuthHarness(t, enrolled(t, adminID, "admin", users.RoleAdmin))

	res, body := h.call(t, http.MethodPost, "/api/auth/login", map[string]string{
		"username": "admin", "password": testPassword, "totp_code": "000000",
	})

	if res.StatusCode != http.StatusUnauthorized {
		t.Fatalf("status: got %d, want 401 (%v)", res.StatusCode, body)
	}
	if body["detail"] != "Invalid 2FA code" {
		t.Errorf("detail: got %v", body["detail"])
	}
	// A wrong code has to count towards the lockout, or 2FA is brute-forceable
	// once the password is known.
	if h.logins.failures != 1 {
		t.Error("a wrong 2FA code was not counted as a failed attempt")
	}
}

// A secret stored while enrolment was never confirmed must not gate the login:
// totp_enabled is the switch, and reading it wrongly would strand the user.
func TestLoginIgnoresAnUnconfirmedSecret(t *testing.T) {
	user := testUser(t, adminID, "admin", users.RoleAdmin)
	user.TOTPSecret = totpSecret
	user.TOTPEnabled = false
	h := newAuthHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/auth/login",
		map[string]string{"username": "admin", "password": testPassword})

	if res.StatusCode != http.StatusOK || body["twofa_required"] != nil {
		t.Errorf("got %d %v, want a normal login", res.StatusCode, body)
	}
}

// --- session validation ---------------------------------------------------

func TestMeRequiresAValidSession(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)

	cases := []struct {
		name   string
		setup  func(*harness) []func(*http.Request)
		detail string
	}{
		{
			name:   "no credentials",
			setup:  func(*harness) []func(*http.Request) { return nil },
			detail: "Not authenticated",
		},
		{
			name: "garbage token",
			setup: func(*harness) []func(*http.Request) {
				return []func(*http.Request){withCookie("adv_session", "not.a.token")}
			},
			detail: "Invalid or expired session",
		},
		{
			name: "signed with the wrong secret",
			setup: func(h *harness) []func(*http.Request) {
				forged, err := authcrypto.EncodeToken(authcrypto.Claims{
					Subject: adminID, Role: users.RoleAdmin,
					ExpiresAt: h.now.Add(time.Hour).Unix(), TokenID: "forged",
				}, []byte("a-different-secret"))
				if err != nil {
					t.Fatalf("encode: %v", err)
				}
				return []func(*http.Request){withCookie("adv_session", forged)}
			},
			detail: "Invalid or expired session",
		},
		{
			name: "expired token",
			setup: func(h *harness) []func(*http.Request) {
				return []func(*http.Request){withCookie("adv_session",
					h.token(t, admin, func(c *authcrypto.Claims) {
						c.ExpiresAt = h.now.Add(-time.Second).Unix()
					}))}
			},
			detail: "Invalid or expired session",
		},
		{
			// Logout has to mean something for a stateless token.
			name: "revoked token",
			setup: func(h *harness) []func(*http.Request) {
				token := h.token(t, admin, nil)
				h.sessions.revoked["0123456789abcdef0123456789abcdef"] = true
				return []func(*http.Request){withCookie("adv_session", token)}
			},
			detail: "Invalid or expired session",
		},
		{
			// Fail closed: not knowing whether a session was revoked is not a
			// reason to accept it.
			name: "revocation list unreadable",
			setup: func(h *harness) []func(*http.Request) {
				h.sessions.lookupErr = errors.New("database is down")
				return []func(*http.Request){withCookie("adv_session", h.token(t, admin, nil))}
			},
			detail: "Invalid or expired session",
		},
		{
			name: "account deleted since the token was issued",
			setup: func(h *harness) []func(*http.Request) {
				token := h.token(t, admin, nil)
				delete(h.users.byID, adminID)
				return []func(*http.Request){withCookie("adv_session", token)}
			},
			detail: "Account not available",
		},
		{
			name: "account deactivated since the token was issued",
			setup: func(h *harness) []func(*http.Request) {
				token := h.token(t, admin, nil)
				record := h.users.byID[adminID]
				record.Active = false
				h.users.byID[adminID] = record
				return []func(*http.Request){withCookie("adv_session", token)}
			},
			detail: "Account not available",
		},
		{
			// Desktop tokens live on machines in the field; revoking the
			// session row is the only way to cut one off.
			name: "revoked desktop session",
			setup: func(h *harness) []func(*http.Request) {
				h.sessions.desktopActive = false
				return []func(*http.Request){withBearer(h.token(t, admin, func(c *authcrypto.Claims) {
					c.ClientType = "desktop"
					c.DesktopSessionID = "11111111-2222-3333-4444-555555555555"
				}))}
			},
			detail: "Desktop session is no longer active",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			h := newAuthHarness(t, admin)
			opts := tc.setup(h)
			res, body := h.call(t, http.MethodGet, "/api/auth/me", nil, opts...)

			if res.StatusCode != http.StatusUnauthorized {
				t.Fatalf("status: got %d, want 401 (%v)", res.StatusCode, body)
			}
			if body["detail"] != tc.detail {
				t.Errorf("detail: got %v, want %q", body["detail"], tc.detail)
			}
		})
	}
}

func TestMeAcceptsCookieAndBearer(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	token := h.token(t, admin, nil)

	for name, opt := range map[string]func(*http.Request){
		"cookie": withCookie("adv_session", token),
		"bearer": withBearer(token),
	} {
		t.Run(name, func(t *testing.T) {
			res, body := h.call(t, http.MethodGet, "/api/auth/me", nil, opt)
			if res.StatusCode != http.StatusOK {
				t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
			}
			user, _ := body["user"].(map[string]any)
			if user["id"] != adminID {
				t.Errorf("user: got %v", body["user"])
			}
		})
	}
}

// A desktop token with an active session row still works — the check must gate
// on revocation, not simply reject every desktop client.
func TestMeAcceptsALiveDesktopSession(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	res, body := h.call(t, http.MethodGet, "/api/auth/me", nil,
		withBearer(h.token(t, admin, func(c *authcrypto.Claims) {
			c.ClientType = "desktop"
			c.DesktopSessionID = "11111111-2222-3333-4444-555555555555"
		})))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
}

// --- logout ---------------------------------------------------------------

func TestLogoutRevokesAndClears(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)
	token := h.token(t, admin, nil)

	res, body := h.call(t, http.MethodPost, "/api/auth/logout", nil,
		withCookie("adv_session", token))

	if res.StatusCode != http.StatusOK || body["ok"] != true {
		t.Fatalf("got %d %v, want 200 {ok:true}", res.StatusCode, body)
	}
	if len(h.sessions.revocations) != 1 || h.sessions.revocations[0] != "0123456789abcdef0123456789abcdef" {
		t.Errorf("revocations: got %v", h.sessions.revocations)
	}
	cookie := sessionCookie(t, res, "adv_session")
	if cookie == nil || cookie.MaxAge >= 0 || cookie.Value != "" {
		t.Errorf("logout must expire the cookie, got %+v", cookie)
	}

	// The token must stop working immediately, not at its natural expiry.
	res, _ = h.call(t, http.MethodGet, "/api/auth/me", nil, withCookie("adv_session", token))
	if res.StatusCode != http.StatusUnauthorized {
		t.Errorf("a revoked token still authenticates: got %d", res.StatusCode)
	}
}

// A client whose cookie is already invalid still needs it cleared, so logout
// answers rather than demanding a valid session first.
func TestLogoutWithoutASessionStillClears(t *testing.T) {
	h := newAuthHarness(t)

	res, body := h.call(t, http.MethodPost, "/api/auth/logout", nil)

	if res.StatusCode != http.StatusOK || body["ok"] != true {
		t.Fatalf("got %d %v, want 200 {ok:true}", res.StatusCode, body)
	}
	if sessionCookie(t, res, "adv_session") == nil {
		t.Error("logout must clear the cookie even with no session")
	}
	if len(h.sessions.revocations) != 0 {
		t.Error("nothing should have been revoked")
	}
}

// --- 2FA enrolment --------------------------------------------------------

func TestTOTPSetupStoresAnUnconfirmedSecret(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	res, body := h.call(t, http.MethodPost, "/api/auth/2fa/setup", nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	secret, _ := body["secret"].(string)
	if len(secret) != 32 {
		t.Errorf("secret: got %q", secret)
	}
	uri, _ := body["otpauth_uri"].(string)
	if !strings.HasPrefix(uri, "otpauth://totp/AdvVideoTool%3Aadmin?") || !strings.Contains(uri, secret) {
		t.Errorf("otpauth_uri: got %q", uri)
	}
	// The legacy admin page assigns this straight to an <img> src.
	if qr, _ := body["qr_data_uri"].(string); !strings.HasPrefix(qr, "data:image/png;base64,iVBOR") {
		t.Errorf("qr_data_uri is not a PNG data URI: %.40q", body["qr_data_uri"])
	}

	if len(h.users.updated) != 1 {
		t.Fatalf("expected the secret to be persisted, got %d writes", len(h.users.updated))
	}
	// Stored but inactive: a user who never finishes enrolment must still be
	// able to log in.
	if saved := h.users.updated[0]; saved.TOTPSecret != secret || saved.TOTPEnabled {
		t.Errorf("saved: secret=%q enabled=%v", saved.TOTPSecret, saved.TOTPEnabled)
	}
}

func TestTOTPSetupRefusedWhenAlreadyEnabled(t *testing.T) {
	user := enrolled(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/auth/2fa/setup", nil,
		withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusBadRequest || body["detail"] != "2FA already enabled" {
		t.Errorf("got %d %v", res.StatusCode, body)
	}
	if len(h.users.updated) != 0 {
		t.Error("the existing secret must not be overwritten")
	}
}

func TestTOTPVerifyTurnsItOn(t *testing.T) {
	user := testUser(t, adminID, "admin", users.RoleAdmin)
	user.TOTPSecret = totpSecret
	h := newAuthHarness(t, user)

	code, err := authcrypto.HOTP(totpSecret, uint64(h.now.Unix()/30))
	if err != nil {
		t.Fatalf("hotp: %v", err)
	}
	res, body := h.call(t, http.MethodPost, "/api/auth/2fa/verify",
		map[string]string{"code": code}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK || body["totp_enabled"] != true {
		t.Fatalf("got %d %v", res.StatusCode, body)
	}
	if len(h.users.updated) != 1 || !h.users.updated[0].TOTPEnabled {
		t.Error("2FA was not enabled on the stored record")
	}
}

func TestTOTPVerifyRejections(t *testing.T) {
	cases := []struct {
		name   string
		user   func(*testing.T) users.User
		code   string
		status int
		detail string
	}{
		{
			name:   "no setup started",
			user:   func(t *testing.T) users.User { return testUser(t, adminID, "admin", users.RoleAdmin) },
			code:   "123456",
			status: http.StatusBadRequest,
			detail: "Start 2FA setup first",
		},
		{
			name: "wrong code",
			user: func(t *testing.T) users.User {
				u := testUser(t, adminID, "admin", users.RoleAdmin)
				u.TOTPSecret = totpSecret
				return u
			},
			code:   "000000",
			status: http.StatusBadRequest,
			detail: "Invalid code",
		},
		{
			name:   "already enabled",
			user:   func(t *testing.T) users.User { return enrolled(t, adminID, "admin", users.RoleAdmin) },
			code:   "123456",
			status: http.StatusBadRequest,
			detail: "2FA already enabled",
		},
		{
			name: "code too short to be a TOTP",
			user: func(t *testing.T) users.User {
				u := testUser(t, adminID, "admin", users.RoleAdmin)
				u.TOTPSecret = totpSecret
				return u
			},
			code:   "123",
			status: http.StatusUnprocessableEntity,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			user := tc.user(t)
			h := newAuthHarness(t, user)
			res, body := h.call(t, http.MethodPost, "/api/auth/2fa/verify",
				map[string]string{"code": tc.code}, withCookie("adv_session", h.token(t, user, nil)))

			if res.StatusCode != tc.status {
				t.Fatalf("status: got %d, want %d (%v)", res.StatusCode, tc.status, body)
			}
			if tc.detail != "" && body["detail"] != tc.detail {
				t.Errorf("detail: got %v, want %q", body["detail"], tc.detail)
			}
			if len(h.users.updated) != 0 {
				t.Error("a rejected verification must not write")
			}
		})
	}
}

// Disabling 2FA takes a current code: a stolen session must not be enough to
// strip the second factor off an account.
func TestTOTPDisableRequiresACurrentCode(t *testing.T) {
	user := enrolled(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, user)

	res, body := h.call(t, http.MethodPost, "/api/auth/2fa/disable",
		map[string]string{"code": "000000"}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusBadRequest || body["detail"] != "Invalid code" {
		t.Fatalf("got %d %v", res.StatusCode, body)
	}
	if len(h.users.updated) != 0 {
		t.Error("2FA was disabled without a valid code")
	}
}

func TestTOTPDisableClearsTheSecret(t *testing.T) {
	user := enrolled(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, user)

	code, err := authcrypto.HOTP(totpSecret, uint64(h.now.Unix()/30))
	if err != nil {
		t.Fatalf("hotp: %v", err)
	}
	res, body := h.call(t, http.MethodPost, "/api/auth/2fa/disable",
		map[string]string{"code": code}, withCookie("adv_session", h.token(t, user, nil)))

	if res.StatusCode != http.StatusOK || body["totp_enabled"] != false {
		t.Fatalf("got %d %v", res.StatusCode, body)
	}
	saved := h.users.updated[0]
	// The secret goes too: leaving it behind would silently re-enable the old
	// authenticator entry if 2FA were switched back on.
	if saved.TOTPEnabled || saved.TOTPSecret != "" {
		t.Errorf("saved: enabled=%v secret=%q", saved.TOTPEnabled, saved.TOTPSecret)
	}
}

// --- admin surface --------------------------------------------------------

func TestAdminRoutesRejectRegularUsers(t *testing.T) {
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, regular)
	token := h.token(t, regular, nil)

	for _, tc := range []struct {
		method, path string
		body         any
	}{
		{http.MethodGet, "/api/auth/users", nil},
		{http.MethodPost, "/api/auth/users", map[string]any{"username": "new", "password": "password123"}},
		{http.MethodPatch, "/api/auth/users/" + adminID + "/modules", map[string]any{"allowed_modules": []string{}}},
		{http.MethodDelete, "/api/auth/users/" + adminID, nil},
	} {
		t.Run(tc.method+" "+tc.path, func(t *testing.T) {
			res, body := h.call(t, tc.method, tc.path, tc.body, withCookie("adv_session", token))
			if res.StatusCode != http.StatusForbidden {
				t.Fatalf("status: got %d, want 403 (%v)", res.StatusCode, body)
			}
			if body["detail"] != "Admin privileges required" {
				t.Errorf("detail: got %v", body["detail"])
			}
		})
	}
	if len(h.users.created)+len(h.users.updated)+len(h.users.deleted) != 0 {
		t.Error("a rejected admin request must not write")
	}
}

// Unauthenticated is 401, not 403: the role check only runs once we know who
// is asking.
func TestAdminRoutesRejectAnonymous(t *testing.T) {
	h := newAuthHarness(t)
	res, body := h.call(t, http.MethodGet, "/api/auth/users", nil)
	if res.StatusCode != http.StatusUnauthorized || body["detail"] != "Not authenticated" {
		t.Errorf("got %d %v", res.StatusCode, body)
	}
}

func TestCreateUser(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	res, body := h.call(t, http.MethodPost, "/api/auth/users", map[string]any{
		"username": " NewPerson ", "password": "a-long-enough-password",
		"role": "USER ", "allowed_modules": []string{"hide_image_1", "hide_video_2", "hide_video_2"},
	}, withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusCreated {
		t.Fatalf("status: got %d, want 201 (%v)", res.StatusCode, body)
	}
	if len(h.users.created) != 1 {
		t.Fatalf("created %d users", len(h.users.created))
	}
	created := h.users.created[0]
	if created.Username != "NewPerson" {
		t.Errorf("username: got %q, want the trimmed form", created.Username)
	}
	if created.Role != users.RoleUser {
		t.Errorf("role: got %q, want it normalised to %q", created.Role, users.RoleUser)
	}
	// Deduplicated and put back into canonical order.
	if got := strings.Join(created.AllowedModules, ","); got != "hide_video_2,hide_image_1" {
		t.Errorf("modules: got %q", got)
	}
	if created.PasswordHash == "" || strings.Contains(created.PasswordHash, "a-long-enough-password") {
		t.Errorf("password must be stored as a hash, got %q", created.PasswordHash)
	}
	if !authcrypto.VerifyPassword("a-long-enough-password", created.PasswordHash) {
		t.Error("the stored hash does not verify the password it was made from")
	}
	if !created.Active {
		t.Error("a new account should be active")
	}
	if raw, _ := json.Marshal(body); strings.Contains(string(raw), "password") {
		t.Errorf("the response echoed password material: %s", raw)
	}
}

func TestCreateUserRejections(t *testing.T) {
	cases := []struct {
		name   string
		body   map[string]any
		setup  func(*harness)
		status int
		detail string
	}{
		{
			name:   "username too short",
			body:   map[string]any{"username": "ab", "password": "a-long-enough-password"},
			status: http.StatusUnprocessableEntity,
		},
		{
			name:   "password too short",
			body:   map[string]any{"username": "someone", "password": "short"},
			status: http.StatusUnprocessableEntity,
		},
		{
			name:   "unknown role",
			body:   map[string]any{"username": "someone", "password": "a-long-enough-password", "role": "superuser"},
			status: http.StatusUnprocessableEntity,
			detail: "Invalid role 'superuser'",
		},
		{
			// Rejected rather than ignored: a typo must not silently grant less
			// than the admin intended.
			name: "unknown module",
			body: map[string]any{"username": "someone", "password": "a-long-enough-password",
				"allowed_modules": []string{"hide_video_9", "hide_video_1"}},
			status: http.StatusUnprocessableEntity,
			detail: "Unknown module(s): hide_video_9",
		},
		{
			name:   "duplicate username",
			body:   map[string]any{"username": "taken", "password": "a-long-enough-password"},
			setup:  func(h *harness) { h.users.createErr = users.ErrUsernameTaken },
			status: http.StatusConflict,
			detail: "Username 'taken' already exists",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			admin := testUser(t, adminID, "admin", users.RoleAdmin)
			h := newAuthHarness(t, admin)
			if tc.setup != nil {
				tc.setup(h)
			}
			res, body := h.call(t, http.MethodPost, "/api/auth/users", tc.body,
				withCookie("adv_session", h.token(t, admin, nil)))

			if res.StatusCode != tc.status {
				t.Fatalf("status: got %d, want %d (%v)", res.StatusCode, tc.status, body)
			}
			if tc.detail != "" && body["detail"] != tc.detail {
				t.Errorf("detail: got %v, want %q", body["detail"], tc.detail)
			}
		})
	}
}

func TestUpdateModules(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	regular := testUser(t, regularID, "regular", users.RoleUser)
	regular.AllowedModules = []string{"hide_video_1"}
	h := newAuthHarness(t, admin, regular)

	res, body := h.call(t, http.MethodPatch, "/api/auth/users/"+regularID+"/modules",
		map[string]any{"allowed_modules": []string{"hide_image_2", "hide_video_3"}},
		withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	// Replace, not merge: the previous grant has to disappear.
	saved := h.users.updated[0]
	if got := strings.Join(saved.AllowedModules, ","); got != "hide_video_3,hide_image_2" {
		t.Errorf("stored modules: got %q", got)
	}
	user, _ := body["user"].(map[string]any)
	modules, _ := user["allowed_modules"].([]any)
	if len(modules) != 2 || modules[0] != "hide_video_3" {
		t.Errorf("response modules: got %v", user["allowed_modules"])
	}
}

func TestUpdateModulesUnknownUser(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	res, body := h.call(t, http.MethodPatch, "/api/auth/users/"+regularID+"/modules",
		map[string]any{"allowed_modules": []string{}},
		withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusNotFound || body["detail"] != "User not found" {
		t.Errorf("got %d %v", res.StatusCode, body)
	}
}

func TestDeleteUser(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	regular := testUser(t, regularID, "regular", users.RoleUser)
	h := newAuthHarness(t, admin, regular)

	res, body := h.call(t, http.MethodDelete, "/api/auth/users/"+regularID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusOK || body["ok"] != true {
		t.Fatalf("got %d %v", res.StatusCode, body)
	}
	if len(h.users.deleted) != 1 || h.users.deleted[0] != regularID {
		t.Errorf("deleted: got %v", h.users.deleted)
	}
}

// Guards against an administrator locking the organisation out of its own
// admin surface.
func TestDeleteUserRefusesSelf(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	res, body := h.call(t, http.MethodDelete, "/api/auth/users/"+adminID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusBadRequest ||
		body["detail"] != "You cannot delete your own account" {
		t.Fatalf("got %d %v", res.StatusCode, body)
	}
	if len(h.users.deleted) != 0 {
		t.Error("the admin deleted themselves anyway")
	}
}

func TestDeleteUnknownUser(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	h := newAuthHarness(t, admin)

	res, body := h.call(t, http.MethodDelete, "/api/auth/users/"+regularID, nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusNotFound || body["detail"] != "User not found" {
		t.Errorf("got %d %v", res.StatusCode, body)
	}
}

func TestListUsersReturnsPublicProjections(t *testing.T) {
	admin := testUser(t, adminID, "admin", users.RoleAdmin)
	regular := testUser(t, regularID, "regular", users.RoleUser)
	regular.TOTPSecret = totpSecret
	h := newAuthHarness(t, admin, regular)

	res, body := h.call(t, http.MethodGet, "/api/auth/users", nil,
		withCookie("adv_session", h.token(t, admin, nil)))

	if res.StatusCode != http.StatusOK {
		t.Fatalf("status: got %d, want 200 (%v)", res.StatusCode, body)
	}
	list, _ := body["users"].([]any)
	if len(list) != 2 {
		t.Fatalf("users: got %v", body["users"])
	}
	raw, _ := json.Marshal(body)
	for _, secret := range []string{"pbkdf2", totpSecret} {
		if strings.Contains(string(raw), secret) {
			t.Errorf("the user list leaked %q", secret)
		}
	}
}

// The auth surface must be gated too: it reaches the same database as
// everything else, and answering while the schema is wrong is the failure the
// gate exists to prevent.
func TestAuthRoutesAreBehindTheMaintenanceGate(t *testing.T) {
	h := newAuthHarness(t)
	h.server.readiness = newCachedReadiness(
		fakeReadiness{db.Readiness{Ready: false, Reason: db.ReasonMigrationPending}}, time.Second)
	h.handler = h.server.Handler()

	res, body := h.call(t, http.MethodPost, "/api/auth/login",
		map[string]string{"username": "admin", "password": testPassword})

	if res.StatusCode != http.StatusServiceUnavailable {
		t.Fatalf("status: got %d, want 503 (%v)", res.StatusCode, body)
	}
	if res.Header.Get("Retry-After") == "" {
		t.Error("a maintenance response should tell the client when to come back")
	}
}
