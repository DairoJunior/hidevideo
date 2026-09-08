package httpapi

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"

	qrcode "github.com/skip2/go-qrcode"

	"github.com/DairoJunior/hidevideo/go/internal/authcrypto"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// maxAuthBody bounds an auth request. These payloads are a handful of short
// strings; anything larger is a mistake or an attempt to make the server read
// an unbounded body.
const maxAuthBody = 8 << 10 // 8 KiB

// dummyHash equalises login timing when the username does not exist.
//
// Without it, a missing account returns before any key derivation runs and a
// present one pays 200k PBKDF2 iterations — a timing gap wide enough to
// enumerate usernames over the network. Copied verbatim from
// backend/api/routes_auth.py so both stacks burn the same work.
const dummyHash = "pbkdf2$200000$AAAAAAAAAAAAAAAAAAAAAA==$" +
	"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="

// registerAuthRoutes mounts the surface described as Phase 1 of the cutover in
// docs/plans/rebuild-spa-go-beam.md.
//
// Sessions are interchangeable with the Python app's for as long as both run:
// same AUTH_SECRET_KEY, same token format, same sessions table. That is what
// lets the edge move these paths over without logging anybody out.
func (s *Server) registerAuthRoutes(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/auth/login", s.handleLogin)
	mux.HandleFunc("POST /api/auth/logout", s.handleLogout)
	mux.Handle("GET /api/auth/me", s.requireUser(http.HandlerFunc(s.handleMe)))

	// Self-service enrolment: authenticated, but not admin-only.
	mux.Handle("POST /api/auth/2fa/setup", s.requireUser(http.HandlerFunc(s.handleTOTPSetup)))
	mux.Handle("POST /api/auth/2fa/verify", s.requireUser(http.HandlerFunc(s.handleTOTPVerify)))
	mux.Handle("POST /api/auth/2fa/disable", s.requireUser(http.HandlerFunc(s.handleTOTPDisable)))

	mux.Handle("GET /api/auth/users", s.requireAdmin(http.HandlerFunc(s.handleListUsers)))
	mux.Handle("POST /api/auth/users", s.requireAdmin(http.HandlerFunc(s.handleCreateUser)))
	mux.Handle("PATCH /api/auth/users/{user_id}/modules", s.requireAdmin(http.HandlerFunc(s.handleUpdateModules)))
	mux.Handle("DELETE /api/auth/users/{user_id}", s.requireAdmin(http.HandlerFunc(s.handleDeleteUser)))
}

// --- login / logout -------------------------------------------------------

type loginRequest struct {
	Username string `json:"username"`
	Password string `json:"password"`
	TOTPCode string `json:"totp_code"`
}

// validate reproduces the pydantic constraints on LoginRequest. Lengths are
// counted in runes, as pydantic counts them, so a multi-byte password is not
// rejected for being "too long" in bytes.
func (b loginRequest) validate() string {
	if n := utf8.RuneCountInString(b.Username); n < 1 || n > 64 {
		return "username must be between 1 and 64 characters"
	}
	if n := utf8.RuneCountInString(b.Password); n < 1 || n > 256 {
		return "password must be between 1 and 256 characters"
	}
	if utf8.RuneCountInString(b.TOTPCode) > 8 {
		return "totp_code must be at most 8 characters"
	}
	return ""
}

type loginResponse struct {
	User users.Public `json:"user"`
}

// twoFactorResponse is the "we know who you are, now prove it" answer. It is a
// 200 with no session cookie: the client prompts for a code and posts again.
type twoFactorResponse struct {
	TwoFactorRequired bool `json:"twofa_required"`
}

func (s *Server) handleLogin(w http.ResponseWriter, r *http.Request) {
	var body loginRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	if problem := body.validate(); problem != "" {
		writeDetail(w, http.StatusUnprocessableEntity, problem)
		return
	}

	ctx := r.Context()
	ip := s.clientIP(r)
	username := strings.TrimSpace(body.Username)

	remaining, err := s.logins.IsLocked(ctx, username, ip)
	if err != nil {
		s.log.Error("lockout lookup failed", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Login is temporarily unavailable.")
		return
	}
	if remaining > 0 {
		// Truncated to whole seconds, as Python's int() does, so the two
		// stacks quote the same wait to the same client.
		writeDetail(w, http.StatusTooManyRequests,
			fmt.Sprintf("Too many attempts. Try again in %ds.", int(remaining.Seconds())))
		return
	}

	user, err := s.users.GetByUsername(ctx, username)
	if err != nil && !errors.Is(err, users.ErrNotFound) {
		s.log.Error("user lookup failed", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Login is temporarily unavailable.")
		return
	}

	// Always run a derivation, even for an unknown username — see dummyHash.
	stored := dummyHash
	if user != nil {
		stored = user.PasswordHash
	}
	passwordOK := authcrypto.VerifyPassword(body.Password, stored)

	if user == nil || !passwordOK {
		s.recordLoginFailure(ctx, username, ip)
		writeDetail(w, http.StatusUnauthorized, "Invalid credentials")
		return
	}
	if !user.Active {
		// Not counted as a failure: the credentials were right, the account is
		// simply switched off, and locking it out would confuse the operator
		// who switched it off.
		writeDetail(w, http.StatusForbidden, "Account disabled")
		return
	}

	if user.TOTPEnabled && user.TOTPSecret != "" {
		if body.TOTPCode == "" {
			writeJSON(w, http.StatusOK, twoFactorResponse{TwoFactorRequired: true})
			return
		}
		if !authcrypto.VerifyTOTP(user.TOTPSecret, body.TOTPCode, s.now().Unix()) {
			s.recordLoginFailure(ctx, username, ip)
			writeDetail(w, http.StatusUnauthorized, "Invalid 2FA code")
			return
		}
	}

	if err := s.logins.RecordSuccess(ctx, username, ip); err != nil {
		// Not fatal: the user authenticated. Leaving the counters behind only
		// risks a premature lockout later, which is far better than refusing a
		// valid login.
		s.log.Warn("could not clear login attempts", slog.String("error", err.Error()))
	}

	token, err := s.mintSession(*user)
	if err != nil {
		s.log.Error("could not mint session token", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Login is temporarily unavailable.")
		return
	}
	s.setSessionCookie(w, token)
	s.log.Info("user logged in",
		slog.String("username", user.Username),
		slog.String("role", user.Role),
		slog.Bool("totp", user.TOTPEnabled))
	writeJSON(w, http.StatusOK, loginResponse{User: user.Public()})
}

// recordLoginFailure counts a bad attempt. A failure to record is logged and
// swallowed: the request is already being rejected, and turning a limiter
// hiccup into a 500 would tell an attacker they had found one.
func (s *Server) recordLoginFailure(ctx context.Context, username, ip string) {
	if err := s.logins.RecordFailure(ctx, username, ip); err != nil {
		s.log.Error("could not record login failure", slog.String("error", err.Error()))
	}
}

type okResponse struct {
	OK bool `json:"ok"`
}

func (s *Server) handleLogout(w http.ResponseWriter, r *http.Request) {
	// Deliberately unauthenticated: a client with an expired or already-revoked
	// cookie still wants it cleared, and refusing would leave it in the browser.
	if token := s.extractToken(r); token != "" {
		if claims, err := authcrypto.DecodeToken(token, s.cfg.AuthSecret, s.now()); err == nil {
			// Revoke server-side so the token cannot be replayed before its
			// natural expiry — the whole point of keeping a denylist for
			// stateless tokens.
			if err := s.sessions.Revoke(r.Context(), claims.TokenID, claims.Subject,
				time.Unix(claims.ExpiresAt, 0).UTC()); err != nil {
				s.log.Error("could not revoke session", slog.String("error", err.Error()))
			}
		}
	}
	s.clearSessionCookie(w)
	writeJSON(w, http.StatusOK, okResponse{OK: true})
}

func (s *Server) handleMe(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, loginResponse{User: currentUser(r).Public()})
}

// --- 2FA enrolment --------------------------------------------------------

type totpSetupResponse struct {
	Secret      string `json:"secret"`
	OTPAuthURI  string `json:"otpauth_uri"`
	QRCodeImage string `json:"qr_data_uri"`
}

func (s *Server) handleTOTPSetup(w http.ResponseWriter, r *http.Request) {
	user := currentUser(r)
	if user.TOTPEnabled {
		writeDetail(w, http.StatusBadRequest, "2FA already enabled")
		return
	}

	secret, err := authcrypto.GenerateTOTPSecret()
	if err != nil {
		s.log.Error("could not generate a TOTP secret", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not start 2FA setup.")
		return
	}

	// Stored but not yet active: 2FA only turns on once the user proves they
	// can produce a code, so a failed enrolment cannot lock them out.
	updated := *user
	updated.TOTPSecret = secret
	updated.TOTPEnabled = false
	if !s.saveUser(w, r, updated, "Could not start 2FA setup.") {
		return
	}

	uri := authcrypto.ProvisioningURI(secret, user.Username)
	png, err := qrcode.Encode(uri, qrcode.Medium, -10)
	if err != nil {
		s.log.Error("could not render the 2FA QR code", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not start 2FA setup.")
		return
	}

	writeJSON(w, http.StatusOK, totpSetupResponse{
		Secret:      secret,
		OTPAuthURI:  uri,
		QRCodeImage: "data:image/png;base64," + base64.StdEncoding.EncodeToString(png),
	})
}

type totpCodeRequest struct {
	Code string `json:"code"`
}

func (b totpCodeRequest) validate() string {
	if n := utf8.RuneCountInString(b.Code); n < 6 || n > 8 {
		return "code must be between 6 and 8 characters"
	}
	return ""
}

type totpStateResponse struct {
	OK          bool `json:"ok"`
	TOTPEnabled bool `json:"totp_enabled"`
}

func (s *Server) handleTOTPVerify(w http.ResponseWriter, r *http.Request) {
	var body totpCodeRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	if problem := body.validate(); problem != "" {
		writeDetail(w, http.StatusUnprocessableEntity, problem)
		return
	}

	user := currentUser(r)
	switch {
	case user.TOTPEnabled:
		writeDetail(w, http.StatusBadRequest, "2FA already enabled")
		return
	case user.TOTPSecret == "":
		writeDetail(w, http.StatusBadRequest, "Start 2FA setup first")
		return
	case !authcrypto.VerifyTOTP(user.TOTPSecret, body.Code, s.now().Unix()):
		writeDetail(w, http.StatusBadRequest, "Invalid code")
		return
	}

	updated := *user
	updated.TOTPEnabled = true
	if !s.saveUser(w, r, updated, "Could not enable 2FA.") {
		return
	}
	s.log.Info("user enabled 2FA", slog.String("username", user.Username))
	writeJSON(w, http.StatusOK, totpStateResponse{OK: true, TOTPEnabled: true})
}

func (s *Server) handleTOTPDisable(w http.ResponseWriter, r *http.Request) {
	var body totpCodeRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	if problem := body.validate(); problem != "" {
		writeDetail(w, http.StatusUnprocessableEntity, problem)
		return
	}

	user := currentUser(r)
	// A current code is required: otherwise a stolen session would be enough to
	// strip the second factor off an account.
	switch {
	case !user.TOTPEnabled || user.TOTPSecret == "":
		writeDetail(w, http.StatusBadRequest, "2FA is not enabled")
		return
	case !authcrypto.VerifyTOTP(user.TOTPSecret, body.Code, s.now().Unix()):
		writeDetail(w, http.StatusBadRequest, "Invalid code")
		return
	}

	updated := *user
	updated.TOTPEnabled = false
	updated.TOTPSecret = ""
	if !s.saveUser(w, r, updated, "Could not disable 2FA.") {
		return
	}
	s.log.Info("user disabled 2FA", slog.String("username", user.Username))
	writeJSON(w, http.StatusOK, totpStateResponse{OK: true, TOTPEnabled: false})
}

// --- admin: user management ----------------------------------------------

type listUsersResponse struct {
	Users []users.Public `json:"users"`
}

func (s *Server) handleListUsers(w http.ResponseWriter, r *http.Request) {
	records, err := s.users.List(r.Context())
	if err != nil {
		s.log.Error("could not list users", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not load users.")
		return
	}
	public := make([]users.Public, 0, len(records))
	for _, record := range records {
		public = append(public, record.Public())
	}
	writeJSON(w, http.StatusOK, listUsersResponse{Users: public})
}

type createUserRequest struct {
	Username       string   `json:"username"`
	Password       string   `json:"password"`
	Role           string   `json:"role"`
	AllowedModules []string `json:"allowed_modules"`
}

func (b createUserRequest) validate() string {
	if n := utf8.RuneCountInString(b.Username); n < 3 || n > 64 {
		return "username must be between 3 and 64 characters"
	}
	if n := utf8.RuneCountInString(b.Password); n < 8 || n > 256 {
		return "password must be between 8 and 256 characters"
	}
	return ""
}

type userResponse struct {
	User users.Public `json:"user"`
}

func (s *Server) handleCreateUser(w http.ResponseWriter, r *http.Request) {
	// Pydantic's default for role is "user"; an omitted key must not become an
	// empty, invalid role.
	body := createUserRequest{Role: users.RoleUser}
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	if problem := body.validate(); problem != "" {
		writeDetail(w, http.StatusUnprocessableEntity, problem)
		return
	}

	role := strings.ToLower(strings.TrimSpace(body.Role))
	if !users.ValidRole(role) {
		writeDetail(w, http.StatusUnprocessableEntity, fmt.Sprintf("Invalid role '%s'", role))
		return
	}
	modules, problem := cleanModules(body.AllowedModules)
	if problem != "" {
		writeDetail(w, http.StatusUnprocessableEntity, problem)
		return
	}

	hash, err := authcrypto.HashNewPassword(body.Password)
	if err != nil {
		s.log.Error("could not hash a new password", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not create the user.")
		return
	}
	id, err := s.newID()
	if err != nil {
		s.log.Error("could not mint a user id", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not create the user.")
		return
	}

	record := users.User{
		ID:             id,
		Username:       strings.TrimSpace(body.Username),
		PasswordHash:   hash,
		Role:           role,
		CreatedAt:      s.now(),
		Active:         true,
		AllowedModules: modules,
	}
	switch err := s.users.Create(r.Context(), record); {
	case errors.Is(err, users.ErrUsernameTaken):
		writeDetail(w, http.StatusConflict,
			fmt.Sprintf("Username '%s' already exists", record.Username))
		return
	case err != nil:
		s.log.Error("could not create user", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not create the user.")
		return
	}

	s.log.Info("admin created a user",
		slog.String("username", record.Username), slog.String("role", record.Role))
	writeJSON(w, http.StatusCreated, userResponse{User: record.Public()})
}

type updateModulesRequest struct {
	AllowedModules []string `json:"allowed_modules"`
}

func (s *Server) handleUpdateModules(w http.ResponseWriter, r *http.Request) {
	var body updateModulesRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	modules, problem := cleanModules(body.AllowedModules)
	if problem != "" {
		writeDetail(w, http.StatusUnprocessableEntity, problem)
		return
	}

	target, err := s.users.GetByID(r.Context(), r.PathValue("user_id"))
	if errors.Is(err, users.ErrNotFound) {
		writeDetail(w, http.StatusNotFound, "User not found")
		return
	}
	if err != nil {
		s.log.Error("could not load the target user", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not update the user.")
		return
	}

	// Stored for admins too, even though they are granted everything at read
	// time, so the row stays consistent if the account is later demoted.
	updated := *target
	updated.AllowedModules = modules
	if !s.saveUser(w, r, updated, "Could not update the user.") {
		return
	}
	s.log.Info("admin updated module grants",
		slog.String("username", target.Username),
		slog.String("modules", strings.Join(modules, ",")))
	writeJSON(w, http.StatusOK, userResponse{User: updated.Public()})
}

func (s *Server) handleDeleteUser(w http.ResponseWriter, r *http.Request) {
	admin := currentUser(r)
	userID := r.PathValue("user_id")
	if userID == admin.ID {
		// Guards against an administrator locking the whole organisation out of
		// its own admin surface.
		writeDetail(w, http.StatusBadRequest, "You cannot delete your own account")
		return
	}

	deleted, err := s.users.SoftDelete(r.Context(), userID)
	if err != nil {
		s.log.Error("could not delete user", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, "Could not delete the user.")
		return
	}
	if !deleted {
		writeDetail(w, http.StatusNotFound, "User not found")
		return
	}
	writeJSON(w, http.StatusOK, okResponse{OK: true})
}

// --- helpers --------------------------------------------------------------

// cleanModules validates and canonicalises a requested grant list, returning a
// 422 message when anything is unknown. Rejecting rather than ignoring an
// unknown id means a typo in an admin's request is visible instead of silently
// granting less than intended.
func cleanModules(requested []string) ([]string, string) {
	var unknown []string
	wanted := make(map[string]bool, len(requested))
	for _, module := range requested {
		if !users.KnownModule(module) {
			unknown = append(unknown, module)
			continue
		}
		wanted[module] = true
	}
	if len(unknown) > 0 {
		return nil, "Unknown module(s): " + strings.Join(unknown, ", ")
	}

	cleaned := make([]string, 0, len(wanted))
	for _, module := range users.AllModules {
		if wanted[module] {
			cleaned = append(cleaned, module)
		}
	}
	return cleaned, ""
}

// mintSession builds the session token. The clock and the token id come from
// the server so the whole thing stays testable, and the claims are exactly
// what backend/auth/security.py::create_token emits for a web login.
func (s *Server) mintSession(user users.User) (string, error) {
	return s.mintToken(user, "web", "", s.cfg.TokenTTL)
}

// mintToken is the one place a session token is built.
//
// Generalised rather than copied for the desktop flow: the claim field order is
// what makes EncodeToken byte-identical to Python's, and the token id's
// formatting is what the revocation key hashes. A second implementation of
// either would diverge silently.
//
// `desktopSessionID` is empty for a browser session, and the claim is
// omitempty, so a web token is unchanged.
func (s *Server) mintToken(user users.User, clientType, desktopSessionID string, ttl time.Duration) (string, error) {
	tokenID, err := s.newID()
	if err != nil {
		return "", err
	}
	now := s.now()
	return authcrypto.EncodeToken(authcrypto.Claims{
		Subject:          user.ID,
		Username:         user.Username,
		Role:             user.Role,
		IssuedAt:         now.Unix(),
		ExpiresAt:        now.Add(ttl).Unix(),
		ClientType:       clientType,
		DesktopSessionID: desktopSessionID,
		// Python uses uuid4().hex — 32 hex characters, no separators. The
		// revocation key is sha256 of this exact string, so the formatting is
		// load-bearing across the two stacks.
		TokenID: strings.ReplaceAll(tokenID, "-", ""),
	}, s.cfg.AuthSecret)
}

func (s *Server) setSessionCookie(w http.ResponseWriter, token string) {
	http.SetCookie(w, &http.Cookie{
		Name:  s.cfg.CookieName,
		Value: token,
		Path:  "/",
		// Matched to the token's own lifetime so the browser drops the cookie
		// at the moment it stops being accepted.
		MaxAge: int(s.cfg.TokenTTL.Seconds()),
		// JavaScript must not be able to read the session — this is the main
		// thing standing between an XSS bug and account takeover.
		HttpOnly: true,
		Secure:   s.cfg.CookieSecure,
		// Strict, not Lax: nothing in this API is a top-level navigation that
		// needs the cookie, so there is no reason to send it cross-site.
		SameSite: http.SameSiteStrictMode,
	})
}

func (s *Server) clearSessionCookie(w http.ResponseWriter) {
	// Browsers match a removal on name/path/domain only, but the remaining
	// attributes are kept identical to the set above so the two Set-Cookie
	// headers read the same in a log or a proxy trace.
	http.SetCookie(w, &http.Cookie{
		Name:     s.cfg.CookieName,
		Value:    "",
		Path:     "/",
		MaxAge:   -1,
		HttpOnly: true,
		Secure:   s.cfg.CookieSecure,
		SameSite: http.SameSiteStrictMode,
	})
}

// saveUser persists an edited account and reports whether the handler may
// continue. Centralised because every 2FA and permission handler makes the
// same call and has to translate the same two failures.
func (s *Server) saveUser(w http.ResponseWriter, r *http.Request, user users.User, failure string) bool {
	switch err := s.users.Update(r.Context(), user); {
	case errors.Is(err, users.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "User not found")
		return false
	case err != nil:
		s.log.Error("could not save user", slog.String("error", err.Error()))
		writeDetail(w, http.StatusInternalServerError, failure)
		return false
	}
	return true
}

// decodeAuthBody reads a JSON body.
//
// Unknown fields are accepted rather than rejected, unlike the worker callbacks:
// these endpoints face browsers and the desktop client, where a newer client
// sending a field this build does not know yet must not fail the request.
func (s *Server) decodeAuthBody(w http.ResponseWriter, r *http.Request, target any) bool {
	return decodeJSONInto(w, r, target, maxAuthBody)
}

// decodeJSONInto reads a bounded JSON body, answering 422 for anything that
// does not parse — which is what FastAPI does for a body it cannot validate.
func decodeJSONInto(w http.ResponseWriter, r *http.Request, target any, limit int64) bool {
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, limit)).Decode(target); err != nil {
		writeDetail(w, http.StatusUnprocessableEntity, "Request body is not valid JSON.")
		return false
	}
	return true
}

// detailResponse is FastAPI's error envelope. The legacy frontend reads
// `data.detail` on every failed call, so matching the shape is what lets these
// routes be swapped in behind the existing UI.
type detailResponse struct {
	Detail string `json:"detail"`
}

func writeDetail(w http.ResponseWriter, status int, detail string) {
	writeJSON(w, status, detailResponse{Detail: detail})
}
