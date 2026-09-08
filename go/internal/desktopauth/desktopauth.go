// Package desktopauth is the pairing flow that issues a desktop client its
// session: a port of backend/auth/desktop_pairing.py.
//
// The half that *consumes* a desktop session already lives in Go —
// `authstore.Sessions.DesktopSessionActive` and the `client_type=desktop`
// branch of request authentication. This is the half that mints one.
//
// It is the most conservative port in the rebuild, because it is the only
// surface with software in the field that cannot be upgraded first. An
// installed client holds an Ed25519 private key and a refresh token that the
// Python implementation issued; it will present them to whichever stack answers
// the route. Every value it signs over, and every value it compares against,
// therefore has to be byte-identical — which is what the golden vectors in
// authcrypto pin.
//
// The flow, and why each step is there:
//
//  1. The client generates a keypair and a PKCE verifier, starts a loopback
//     listener, and opens /desktop/authorize in the system browser. The browser
//     is where the human is already signed in; the client never sees a password
//     or a 2FA code, which is the point of the whole exercise.
//  2. The person confirms. The server records the client's public key and PKCE
//     challenge against a single-use code and redirects to the loopback with it.
//  3. The client asks for a nonce, signs (code, nonce, callback) with its
//     private key, and exchanges the lot for a session.
//
// Three separate proofs have to line up at that last step: the code (which only
// the loopback listener received), the PKCE verifier (which only the process
// that started the flow holds), and the signature (which only the holder of the
// private key can produce). Any one of them alone is not enough.
package desktopauth

import (
	"context"
	"crypto/hmac"
	"errors"
	"fmt"
	"net/url"
	"regexp"
	"strconv"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/authcrypto"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// How the flow is bounded. Every one of these mirrors a constant in
// backend/auth/desktop_pairing.py.
const (
	// AuthorizationTTL is deliberately short: the code is in a URL that has
	// just travelled through a browser's address bar and a loopback listener.
	AuthorizationTTL = 60 * time.Second

	// AccessTokenTTL is far shorter than a browser session's, because a desktop
	// client can refresh unattended and a browser cannot.
	AccessTokenTTL = 15 * time.Minute

	RefreshTTL = 30 * 24 * time.Hour

	// Caps per user. Pending authorizations are cheap to create from a signed-in
	// browser, and active sessions are what a lost laptop leaves behind.
	MaxPendingAuthorizations = 5
	MaxActiveSessions        = 5

	// A refresh chain this long is a client stuck in a loop, not a client in
	// use: at fifteen minutes an access token that is 64 days of refreshing.
	MaxRefreshGenerations = 256
)

// Reason is a machine-readable cause. Every one of them reaches the client as
// the same opaque message — the routes collapse them deliberately, because
// telling a caller which of three proofs failed tells an attacker the same
// thing — but they are distinct in logs and in tests.
type Reason struct{ Code string }

func (r *Reason) Error() string { return "desktopauth: " + r.Code }

func reason(code string) error { return &Reason{Code: code} }

// ReasonOf reports the cause when there is one.
func ReasonOf(err error) string {
	var r *Reason
	if errors.As(err, &r) {
		return r.Code
	}
	return ""
}

// ErrUnavailable is the infrastructure failure Python raises as RuntimeError:
// the request was well-formed and could not be served. It becomes a 503, not a
// 400, so a client retries rather than discarding its keypair.
var ErrUnavailable = errors.New("desktopauth: unavailable")

var hex64 = regexp.MustCompile(`^[a-f0-9]{64}$`)

// --- rows -----------------------------------------------------------------

// Authorization is a pending pairing, between the browser confirming it and the
// client exchanging it.
type Authorization struct {
	ID            string
	UserID        string
	CodeHash      string
	PKCEChallenge string
	PublicKey     string
	StateHash     string
	CallbackURI   string
	ClientName    string
	State         string
	CreatedAt     time.Time
	ExpiresAt     time.Time
}

// Session is a paired client.
type Session struct {
	ID               string
	FamilyID         string
	UserID           string
	PublicKey        string
	ClientName       string
	RefreshTokenHash string
	RefreshCount     int
	State            string
	RevokedAt        *time.Time
	RevokedReason    string
	CreatedAt        time.Time
	LastUsedAt       *time.Time
	ExpiresAt        time.Time
}

// Repository is the persistence this package needs. One method per Python
// repository method, with the same semantics — in particular a miss is a nil
// row rather than an error, because "no such pending authorization" and "the
// database is down" must not reach the client as the same status.
type Repository interface {
	CreateAuthorization(ctx context.Context, row Authorization, maxPending int) (*Authorization, error)
	GetAuthorization(ctx context.Context, codeHash string, now time.Time) (*Authorization, error)
	ConsumeAuthorization(ctx context.Context, codeHash string, now time.Time) (*Authorization, error)
	CreateSession(ctx context.Context, row Session, maxActive int) (*Session, error)
	FindRefresh(ctx context.Context, tokenHash string) (*Session, error)
	RotateRefresh(ctx context.Context, sessionID, currentHash, replacementHash string, expiresAt, now time.Time) (*Session, error)
	RevokeRefreshFamily(ctx context.Context, familyID, reason string, now time.Time) error
	RevokeSession(ctx context.Context, sessionID, userID, reason string, now time.Time) (*Session, error)
	ListUserSessions(ctx context.Context, userID string, now time.Time) ([]Session, error)
}

// UserLoader is Python's user_loader: the account behind a paired session.
type UserLoader func(ctx context.Context, userID string) (*users.User, error)

// Minter issues the access token for a paired session. Injected rather than
// built here so the claims stay in one place — the same function that mints a
// browser session mints this one, with a different client type and lifetime.
type Minter func(user users.User, sessionID string, ttl time.Duration) (string, error)

// Service is the pairing flow.
type Service struct {
	repo   Repository
	users  UserLoader
	mint   Minter
	secret []byte

	// Injected so the tests are deterministic; production gets the real clock
	// and crypto/rand.
	now      func() time.Time
	newID    func() (string, error)
	newToken func() (string, error)
}

func New(repo Repository, loader UserLoader, mint Minter, secret []byte) *Service {
	return &Service{
		repo: repo, users: loader, mint: mint, secret: secret,
		now:      func() time.Time { return time.Now().UTC() },
		newID:    idsNew,
		newToken: authcrypto.TokenURLSafe32,
	}
}

// --- step 1: the browser confirms -----------------------------------------

// AuthorizeInput is what the browser posts back, having received it in the
// query string the desktop client opened.
type AuthorizeInput struct {
	PKCEChallenge string
	PublicKey     string
	StateHash     string
	CallbackURI   string
	ClientName    string
}

// Authorize records a pending pairing and returns the single-use code.
//
// The validation order matches Python's exactly. It is observable: each check
// raises before the next runs, so a request failing two of them fails on the
// first — and a client that has learned to expect one reason would see another.
func (s *Service) Authorize(ctx context.Context, user users.User, in AuthorizeInput) (string, error) {
	if !IsExactLoopbackCallback(in.CallbackURI) {
		return "", reason("loopback_callback_required")
	}
	// Length before decode, because 43 characters is what S256 produces and a
	// different length means a different challenge method rather than a
	// corrupt value.
	if len(in.PKCEChallenge) != 43 {
		return "", reason("pkce_s256_required")
	}
	if _, err := authcrypto.B64URLDecode(in.PKCEChallenge, 32); err != nil {
		return "", reason(decodeReason(err))
	}
	if _, err := authcrypto.B64URLDecode(in.PublicKey, 32); err != nil {
		return "", reason(decodeReason(err))
	}
	if !hex64.MatchString(in.StateHash) {
		return "", reason("invalid_state_hash")
	}
	// Collapsed before it is bounded, because the collapsed form is what gets
	// stored and later shown in the session list.
	name := authcrypto.CollapseWhitespace(in.ClientName)
	if len(name) < 1 || len(name) > 128 {
		return "", reason("invalid_client_name")
	}

	code, err := s.newToken()
	if err != nil {
		return "", fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	id, err := s.newID()
	if err != nil {
		return "", fmt.Errorf("%w: %v", ErrUnavailable, err)
	}

	now := s.now()
	row, err := s.repo.CreateAuthorization(ctx, Authorization{
		ID:            id,
		UserID:        user.ID,
		CodeHash:      authcrypto.Hash(code),
		PKCEChallenge: in.PKCEChallenge,
		PublicKey:     in.PublicKey,
		StateHash:     in.StateHash,
		CallbackURI:   in.CallbackURI,
		ClientName:    name,
		State:         "pending",
		CreatedAt:     now,
		ExpiresAt:     now.Add(AuthorizationTTL),
	}, MaxPendingAuthorizations)
	if err != nil {
		return "", err
	}
	if row == nil {
		// The cap was hit. Python raises ValueError here, so this is a 400 and
		// not a 503 — the request was refused, not lost.
		return "", reason("too_many_pending_authorizations")
	}
	return code, nil
}

// --- step 2: the client asks for something to sign ------------------------

// Challenge returns the nonce for a code.
//
// Unauthenticated by design: possession of the code is the credential, and the
// code only ever reached the loopback listener of the process that started the
// flow. It is idempotent and consumes nothing — single use is enforced when the
// authorization is consumed, not here, so a client that retries a dropped
// response is not locked out of its own pairing.
func (s *Service) Challenge(ctx context.Context, code string) (string, error) {
	row, err := s.authorization(ctx, code)
	if err != nil {
		return "", err
	}
	return authcrypto.DesktopNonce(s.secret, row.ID, row.CodeHash), nil
}

func (s *Service) authorization(ctx context.Context, code string) (*Authorization, error) {
	// Length-checked before the database is touched: the code is 43 characters
	// and anything shorter cannot be one.
	if len(code) < 40 {
		return nil, reason("invalid_or_expired_code")
	}
	row, err := s.repo.GetAuthorization(ctx, authcrypto.Hash(code), s.now())
	if err != nil {
		return nil, err
	}
	if row == nil {
		return nil, reason("invalid_or_expired_code")
	}
	return row, nil
}

// --- step 3: the client proves itself and gets a session ------------------

// Credentials is what a paired client receives.
type Credentials struct {
	AccessToken  string
	RefreshToken string
	SessionID    string
	ExpiresIn    int
}

// ExchangeInput is the proof bundle.
type ExchangeInput struct {
	Code        string
	Verifier    string
	State       string
	CallbackURI string
	Signature   string
}

// Exchange turns a confirmed authorization into a session.
//
// Every check runs before the code is consumed, so a client that fails one can
// correct it and retry within the authorization's minute. Consumption is the
// last step and is atomic: the update is conditional on the row still being
// pending, so two simultaneous exchanges cannot both succeed.
func (s *Service) Exchange(ctx context.Context, in ExchangeInput) (*Credentials, error) {
	row, err := s.authorization(ctx, in.Code)
	if err != nil {
		return nil, err
	}

	// Constant-time throughout: these compare a client-supplied value against a
	// stored one, and the timing of a byte-by-byte comparison is a way to learn
	// the stored value one byte at a time.
	if !hmac.Equal([]byte(row.CallbackURI), []byte(in.CallbackURI)) {
		return nil, reason("callback_mismatch")
	}
	if !hmac.Equal([]byte(row.StateHash), []byte(authcrypto.Hash(in.State))) {
		return nil, reason("state_mismatch")
	}
	challenge, err := authcrypto.PKCEChallenge(in.Verifier)
	if err != nil {
		return nil, reason("pkce_verification_failed")
	}
	if !hmac.Equal([]byte(row.PKCEChallenge), []byte(challenge)) {
		return nil, reason("pkce_verification_failed")
	}

	nonce := authcrypto.DesktopNonce(s.secret, row.ID, row.CodeHash)
	message := authcrypto.ExchangeMessage(in.Code, nonce, in.CallbackURI)
	if err := authcrypto.VerifyEd25519(row.PublicKey, in.Signature, message); err != nil {
		return nil, reason("invalid_proof")
	}

	consumed, err := s.repo.ConsumeAuthorization(ctx, row.CodeHash, s.now())
	if err != nil {
		return nil, err
	}
	if consumed == nil {
		// Lost the race, or it expired between the checks and here.
		return nil, reason("invalid_or_expired_code")
	}
	return s.issue(ctx, *consumed)
}

// issue mints the session for a consumed authorization.
func (s *Service) issue(ctx context.Context, from Authorization) (*Credentials, error) {
	user, err := s.users(ctx, from.UserID)
	if err != nil {
		return nil, err
	}
	// A deactivated account must not be able to pair, even though the browser
	// half of the flow was authorised at the time.
	if user == nil || !user.Active {
		return nil, reason("inactive_user")
	}

	sessionID, err := s.newID()
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	familyID, err := s.newID()
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	refresh, err := s.newToken()
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrUnavailable, err)
	}

	now := s.now()
	row, err := s.repo.CreateSession(ctx, Session{
		ID:               sessionID,
		FamilyID:         familyID,
		UserID:           from.UserID,
		PublicKey:        from.PublicKey,
		ClientName:       from.ClientName,
		RefreshTokenHash: authcrypto.Hash(refresh),
		State:            "active",
		CreatedAt:        now,
		ExpiresAt:        now.Add(RefreshTTL),
	}, MaxActiveSessions)
	if err != nil {
		return nil, err
	}
	if row == nil {
		return nil, reason("too_many_active_desktop_sessions")
	}

	access, err := s.mint(*user, row.ID, AccessTokenTTL)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	return &Credentials{
		AccessToken:  access,
		RefreshToken: refresh,
		SessionID:    row.ID,
		ExpiresIn:    int(AccessTokenTTL.Seconds()),
	}, nil
}

// --- refresh --------------------------------------------------------------

// Refresh rotates a session's refresh token.
//
// The rotation is what makes a stolen refresh token detectable: each one is
// good exactly once, and presenting a spent one means two parties hold the
// chain. That cannot be told apart from the legitimate client having been
// cloned, so the whole family is revoked — the honest client is logged out
// too, which is the correct trade when the alternative is leaving an attacker
// with a valid session.
func (s *Service) Refresh(ctx context.Context, refreshToken, sessionID, signature string) (*Credentials, error) {
	if len(refreshToken) < 40 {
		return nil, reason("invalid_refresh")
	}
	row, err := s.repo.FindRefresh(ctx, authcrypto.Hash(refreshToken))
	if err != nil {
		return nil, err
	}
	if row == nil || row.ID != sessionID {
		return nil, reason("invalid_refresh")
	}

	now := s.now()
	if row.RevokedAt != nil || !row.ExpiresAt.After(now) {
		return nil, reason("invalid_refresh")
	}

	// Reuse detection: the presented token is in the history rather than being
	// the current one.
	if !hmac.Equal([]byte(row.RefreshTokenHash), []byte(authcrypto.Hash(refreshToken))) {
		if err := s.repo.RevokeRefreshFamily(ctx, row.FamilyID, "refresh_reuse", now); err != nil {
			return nil, err
		}
		return nil, reason("refresh_reuse")
	}
	if row.RefreshCount >= MaxRefreshGenerations {
		if err := s.repo.RevokeRefreshFamily(ctx, row.FamilyID, "refresh_limit", now); err != nil {
			return nil, err
		}
		return nil, reason("refresh_limit")
	}

	// The signature proves the caller still holds the private key registered at
	// pairing time, so a leaked refresh token alone is not enough.
	message := authcrypto.RefreshMessage(refreshToken, row.ID)
	if err := authcrypto.VerifyEd25519(row.PublicKey, signature, message); err != nil {
		return nil, reason("invalid_proof")
	}

	replacement, err := s.newToken()
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	rotated, err := s.repo.RotateRefresh(ctx, row.ID,
		row.RefreshTokenHash, authcrypto.Hash(replacement), now.Add(RefreshTTL), now)
	if err != nil {
		return nil, err
	}
	if rotated == nil {
		// Something else rotated it between the read and the write.
		return nil, reason("invalid_refresh")
	}

	user, err := s.users(ctx, rotated.UserID)
	if err != nil {
		return nil, err
	}
	if user == nil || !user.Active {
		return nil, reason("inactive_user")
	}
	access, err := s.mint(*user, rotated.ID, AccessTokenTTL)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	return &Credentials{
		AccessToken:  access,
		RefreshToken: replacement,
		SessionID:    rotated.ID,
		ExpiresIn:    int(AccessTokenTTL.Seconds()),
	}, nil
}

// Revoke ends one session. Scoped to the owner so one account cannot end
// another's, and idempotent so a client retrying a logout is not an error.
func (s *Service) Revoke(ctx context.Context, sessionID, userID, why string) error {
	row, err := s.repo.RevokeSession(ctx, sessionID, userID, why, s.now())
	if err != nil {
		return err
	}
	if row == nil {
		return reason("session_not_found")
	}
	return nil
}

// List reports a user's paired clients, so a person can see what is connected
// and end anything they do not recognise.
func (s *Service) List(ctx context.Context, userID string) ([]Session, error) {
	return s.repo.ListUserSessions(ctx, userID, s.now())
}

// --- helpers --------------------------------------------------------------

// CollapsedName is the client name as it is stored: whitespace collapsed, so a
// log line and the session list agree with each other.
func CollapsedName(raw string) string { return authcrypto.CollapseWhitespace(raw) }

// IsExactLoopbackCallback is the guard that keeps this from being an open
// redirect.
//
// The authorization code travels in the query string of this URL, so anything
// that widens it hands the code to whoever owns the wider target. `localhost`
// is deliberately not accepted even though it usually resolves to 127.0.0.1:
// it is a name, and a name can be made to resolve elsewhere.
func IsExactLoopbackCallback(raw string) bool {
	parsed, err := url.Parse(raw)
	if err != nil {
		return false
	}
	if parsed.Scheme != "http" || parsed.Opaque != "" || parsed.User != nil {
		return false
	}
	host := parsed.Hostname()
	if host != "127.0.0.1" && host != "::1" {
		return false
	}
	port, err := strconv.Atoi(parsed.Port())
	if err != nil || port < 1 || port > 65535 {
		return false
	}
	if parsed.Path != "/callback" || parsed.RawQuery != "" || parsed.Fragment != "" {
		return false
	}
	// A percent-encoded path that normalises to /callback is not /callback.
	if parsed.RawPath != "" && parsed.RawPath != "/callback" {
		return false
	}
	return true
}

func decodeReason(err error) string {
	if errors.Is(err, authcrypto.ErrInvalidLength) {
		return "invalid_length"
	}
	return "invalid_base64url"
}
