package httpapi

import (
	"context"
	"errors"
	"log/slog"
	"net"
	"net/http"
	"net/netip"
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

// clientIP is the address the login limiter keys on.
//
// Three-way, because both of the simple answers fail in production. Reading
// RemoteAddr unconditionally is right only while nothing trustworthy sits in
// front: behind Cloudflare and Fly every caller shares the edge's address, so
// the per-IP half of the lockout key collapses onto one bucket and a single
// attacker either locks out the whole internet or nobody. Trusting a forwarded
// header unconditionally is worse, because the header is client-settable and an
// attacker would rotate their own lockout key on every attempt. So a forwarded
// header counts only when the direct peer is inside config.TrustedProxies, and
// is ignored entirely otherwise.
//
// With no ranges configured this is exactly the previous behaviour — the direct
// peer, the same thing Python's request.client.host gives — so shipping the
// setting does not move an existing deployment's lockout keys under it.
//
// X-Real-IP is deliberately not read even from a trusted peer. It names only
// the hop that proxy accepted the connection from, which is what
// X-Forwarded-For's rightmost entry already says, and a third spelling of the
// same fact is a third thing that has to keep agreeing with the other two.
func (s *Server) clientIP(r *http.Request) string {
	peer := peerAddress(r)
	if len(s.cfg.TrustedProxies) == 0 {
		return peer
	}
	parsed, err := netip.ParseAddr(peer)
	if err != nil || !isTrustedProxy(s.cfg.TrustedProxies, parsed) {
		return peer
	}
	if forwarded, ok := forwardedClient(r, s.cfg.TrustedProxies); ok {
		return forwarded
	}
	// A trusted peer that forwarded nothing readable is still a caller, and
	// keying on its own address is the behaviour this deployment had before the
	// header was consulted at all — never the empty string, which every caller
	// on earth would share.
	return peer
}

// peerAddress is the direct peer: the answer whenever no header may be believed.
//
// RemoteAddr is returned verbatim when it does not split into host and port,
// because an address this cannot parse is still a better key than the empty
// string. It is also passed through uncanonicalised, unlike a forwarded entry:
// Python derives the same key from the same socket for as long as both stacks
// answer logins, and normalising only one side would give one user two lockout
// rows.
func peerAddress(r *http.Request) string {
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		return r.RemoteAddr
	}
	return host
}

// forwardedClient picks the caller out of a trusted proxy's headers, reporting
// false when nothing there can be believed.
func forwardedClient(r *http.Request, trusted []netip.Prefix) (string, bool) {
	// Cloudflare's own header wins when both are present. Cloudflare *sets*
	// CF-Connecting-IP to the address it accepted the connection from, while it
	// only *appends* to X-Forwarded-For — so that one arrives still carrying
	// whatever chain the client invented, and reading it means reasoning about a
	// list an attacker wrote the front of. When the header the edge owns is
	// there, there is no list and nothing to reason about.
	if header := strings.TrimSpace(r.Header.Get("CF-Connecting-IP")); header != "" {
		// Present but unreadable ends the decision here rather than falling
		// through to the header a client can write: whatever produced garbage in
		// the edge's own header is not evidence about the caller.
		addr, ok := parseForwardedAddr(header)
		if !ok {
			return "", false
		}
		return addr.String(), true
	}

	// Rightmost, not leftmost. Each hop appends the address it accepted the
	// connection from, so the last entry was written by our own trusted peer and
	// the first was written by the client. Walking in from the right and
	// stepping over the proxies we already know lands on the address the
	// innermost trusted hop actually saw; everything further left is the
	// client's to invent, and taking the leftmost is how "X-Forwarded-For:
	// 1.2.3.4" becomes a fresh lockout key on every attempt.
	entries := strings.Split(strings.Join(r.Header.Values("X-Forwarded-For"), ","), ",")
	for i := len(entries) - 1; i >= 0; i-- {
		entry := strings.TrimSpace(entries[i])
		if entry == "" {
			continue
		}
		addr, ok := parseForwardedAddr(entry)
		if !ok {
			// The chain ends at the first hop that cannot be read: everything to
			// its left was written by whoever wrote the unreadable part, so stop
			// rather than keep walking into entries a client controls.
			return "", false
		}
		if isTrustedProxy(trusted, addr) {
			continue
		}
		return addr.String(), true
	}
	// A chain naming nothing but trusted proxies says only that the request came
	// through our own edge, which the peer already said.
	return "", false
}

// parseForwardedAddr reads one hop out of a forwarded header.
//
// The value goes through netip rather than being passed along as written:
// "2001:db8::1" and "2001:0db8:0000:0000:0000:0000:0000:0001" are one host, and
// a key that kept the spelling would hand an attacker as many lockout buckets as
// they can spell their address ways. A port is tolerated because some proxies
// append the source port, and dropping the entry over it would collapse every
// caller behind that proxy onto the edge's address — the outage the whole
// setting exists to avoid.
func parseForwardedAddr(entry string) (netip.Addr, bool) {
	addr, err := netip.ParseAddr(entry)
	if err != nil {
		host, _, splitErr := net.SplitHostPort(entry)
		if splitErr != nil {
			return netip.Addr{}, false
		}
		if addr, err = netip.ParseAddr(host); err != nil {
			return netip.Addr{}, false
		}
	}
	// The zone of a link-local address is meaningless in anyone else's
	// namespace, and keeping it would file one host under several keys.
	return addr.Unmap().WithZone(""), true
}

// isTrustedProxy reports whether an address is one of the proxies in front of
// us. The address is unmapped first because a dual-stack listener reports an
// IPv4 peer as ::ffff:10.0.0.5, which no IPv4 range would ever contain — and a
// trusted proxy that failed this test would silently stop being trusted.
func isTrustedProxy(trusted []netip.Prefix, addr netip.Addr) bool {
	addr = addr.Unmap()
	for _, prefix := range trusted {
		if prefix.Contains(addr) {
			return true
		}
	}
	return false
}
