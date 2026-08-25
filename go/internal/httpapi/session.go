package httpapi

import (
	"context"
	"errors"
	"log/slog"
	"net"
	"net/http"
	"strings"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/authcrypto"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// UserStore is the account surface the auth routes need. An interface so the
// handlers can be exercised without a database — the failure paths (locked out,
// disabled account, revoked session) are the ones worth testing and the most
// awkward to stage against a real one.
type UserStore interface {
	GetByUsername(ctx context.Context, username string) (*users.User, error)
	GetByID(ctx context.Context, id string) (*users.User, error)
	List(ctx context.Context) ([]users.User, error)
	Create(ctx context.Context, user users.User) error
	Update(ctx context.Context, user users.User) error
	SoftDelete(ctx context.Context, id string) (bool, error)
}

// LoginGuard is the brute-force limiter.
type LoginGuard interface {
	IsLocked(ctx context.Context, username, ip string) (time.Duration, error)
	RecordFailure(ctx context.Context, username, ip string) error
	RecordSuccess(ctx context.Context, username, ip string) error
}

// SessionStore is what makes a stateless token revocable.
type SessionStore interface {
	Revoke(ctx context.Context, tokenID, userID string, expiresAt time.Time) error
	IsRevoked(ctx context.Context, tokenID string) (bool, error)
	DesktopSessionActive(ctx context.Context, sessionID, userID string, now time.Time) (bool, error)
}

// contextKey is unexported so nothing outside this package can plant a user in
// the request context and bypass authentication.
type contextKey struct{}

// A second key needs a second *type*. Two vars of one empty-struct type compare
// equal, so the later WithValue silently shadows the earlier one — which showed
// up as every authenticated handler panicking, not as anything about claims.
type claimsKey struct{}

var userContextKey contextKey

// claimsContextKey carries the decoded token alongside the account. The desktop
// logout route needs the session id the token belongs to, and re-decoding it in
// a handler would be a second place that has to agree about what a token means.
var claimsContextKey claimsKey

// currentUser returns the authenticated user. Only ever called from a handler
// mounted behind requireUser, so a missing value is a wiring bug rather than an
// unauthenticated request; it panics loudly instead of failing open.
// currentClaims is the decoded token behind the request, or nil.
func currentClaims(r *http.Request) *authcrypto.Claims {
	claims, _ := r.Context().Value(claimsContextKey).(*authcrypto.Claims)
	return claims
}

func currentUser(r *http.Request) *users.User {
	user, ok := r.Context().Value(userContextKey).(*users.User)
	if !ok {
		panic("httpapi: handler requires authentication but was not wrapped in requireUser")
	}
	return user
}

// authError carries the status and the user-facing message for a rejected
// session, so authenticate can report Python's exact 401 strings.
type authError struct {
	status  int
	message string
}

func (e *authError) Error() string { return e.message }

// Messages mirror backend/auth/dependencies.py exactly. They are what the
// legacy frontend renders, so they are part of the contract, not debug text.
var (
	errNotAuthenticated  = &authError{http.StatusUnauthorized, "Not authenticated"}
	errInvalidSession    = &authError{http.StatusUnauthorized, "Invalid or expired session"}
	errAccountGone       = &authError{http.StatusUnauthorized, "Account not available"}
	errDesktopSessionOff = &authError{http.StatusUnauthorized, "Desktop session is no longer active"}
)

// extractToken prefers the httpOnly cookie and falls back to a bearer header.
//
// The cookie is what the browser sends; the header is what the desktop client
// and operational tooling use. Same order as Python, which matters because a
// client holding both must be judged on the same one by either stack.
func (s *Server) extractToken(r *http.Request) string {
	if cookie, err := r.Cookie(s.cfg.CookieName); err == nil && cookie.Value != "" {
		return cookie.Value
	}
	if header := r.Header.Get("Authorization"); strings.HasPrefix(header, "Bearer ") {
		return strings.TrimSpace(strings.TrimPrefix(header, "Bearer "))
	}
	return ""
}

// authenticate resolves the caller, or explains why it could not.
//
// Four checks, all of which Python performs and none of which is optional:
// the signature and expiry (authcrypto), the revocation list (logout has to
// mean something), the account still existing and being active, and — for a
// desktop token — its session row still being live.
func (s *Server) authenticate(r *http.Request) (*users.User, *authcrypto.Claims, error) {
	token := s.extractToken(r)
	if token == "" {
		return nil, nil, errNotAuthenticated
	}

	claims, err := authcrypto.DecodeToken(token, s.cfg.AuthSecret, s.now())
	if err != nil {
		return nil, nil, errInvalidSession
	}

	revoked, err := s.sessions.IsRevoked(r.Context(), claims.TokenID)
	if err != nil {
		// Fail closed. If the revocation list cannot be read we do not know
		// whether this session was logged out, and guessing "no" is how a
		// stolen cookie survives a logout.
		s.log.Error("revocation lookup failed", slog.String("error", err.Error()))
		return nil, nil, errInvalidSession
	}
	if revoked {
		return nil, nil, errInvalidSession
	}

	user, err := s.users.GetByID(r.Context(), claims.Subject)
	if errors.Is(err, users.ErrNotFound) {
		return nil, nil, errAccountGone
	}
	if err != nil {
		s.log.Error("user lookup failed", slog.String("error", err.Error()))
		return nil, nil, errAccountGone
	}
	if !user.Active {
		return nil, nil, errAccountGone
	}

	if claims.ClientType == "desktop" {
		active, err := s.sessions.DesktopSessionActive(r.Context(),
			claims.DesktopSessionID, user.ID, s.now())
		if err != nil {
			s.log.Error("desktop session lookup failed", slog.String("error", err.Error()))
			return nil, nil, errDesktopSessionOff
		}
		if !active {
			return nil, nil, errDesktopSessionOff
		}
	}
	return user, &claims, nil
}

// requireUser rejects unauthenticated requests and puts the caller in context.
func (s *Server) requireUser(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		user, claims, err := s.authenticate(r)
		if err != nil {
			var authErr *authError
			if errors.As(err, &authErr) {
				writeDetail(w, authErr.status, authErr.message)
				return
			}
			writeDetail(w, http.StatusUnauthorized, errNotAuthenticated.message)
			return
		}
		ctx := context.WithValue(r.Context(), userContextKey, user)
		ctx = context.WithValue(ctx, claimsContextKey, &claims)
		next.ServeHTTP(w, r.WithContext(ctx))
	})
}

// requireAdmin layers the role check on top of authentication.
func (s *Server) requireAdmin(next http.Handler) http.Handler {
	return s.requireUser(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !currentUser(r).IsAdmin() {
			writeDetail(w, http.StatusForbidden, "Admin privileges required")
			return
		}
		next.ServeHTTP(w, r)
	}))
}

// clientIP is the address the rate limiter keys on.
//
// Deliberately the direct peer, not a forwarded header: this app terminates
// behind Cloudflare and Fly, and trusting a client-settable X-Forwarded-For
// would let an attacker rotate their own lockout key on every attempt. Python
// uses request.client.host, which is the same thing. When a trusted forwarded
// header is introduced it belongs here, validated against the proxy's ranges.
func clientIP(r *http.Request) string {
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		return r.RemoteAddr
	}
	return host
}
