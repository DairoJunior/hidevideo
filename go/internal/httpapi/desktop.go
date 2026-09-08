package httpapi

import (
	"context"
	"log/slog"
	"net/http"
	"net/url"
	"time"

	"github.com/DairoJunior/hidevideo/go/internal/desktopauth"
	"github.com/DairoJunior/hidevideo/go/internal/users"
)

// DesktopPairing is the flow that issues a desktop client its session.
type DesktopPairing interface {
	Authorize(ctx context.Context, user users.User, in desktopauth.AuthorizeInput) (string, error)
	Challenge(ctx context.Context, code string) (string, error)
	Exchange(ctx context.Context, in desktopauth.ExchangeInput) (*desktopauth.Credentials, error)
	Refresh(ctx context.Context, refreshToken, sessionID, signature string) (*desktopauth.Credentials, error)
	Revoke(ctx context.Context, sessionID, userID, why string) error
	List(ctx context.Context, userID string) ([]desktopauth.Session, error)
}

// The pairing surface, ported from backend/api/routes_desktop_auth.py.
//
// Three of these are unauthenticated at the HTTP layer, which looks wrong until
// you see what stands in for a session. The client has no session yet — that is
// what it is here to get — so authority comes from proofs instead: the code
// (which only reached the loopback listener of the process that opened the
// browser), the PKCE verifier (which only that process holds), and an Ed25519
// signature (which only the holder of the registered private key can produce).
//
// The page itself is deliberately not served here. `GET /desktop/authorize` is
// a screen, and it belongs to the SPA; the client only ever observes the
// loopback callback, so it does not care who rendered it.
func (s *Server) registerDesktopRoutes(mux *http.ServeMux) {
	if s.desktop == nil {
		// Pairing is a feature flag on the Python side too. Without a store the
		// routes must not exist rather than fail oddly.
		return
	}
	// Authorising needs the browser session: this is the step where a human
	// says yes.
	mux.Handle("POST /api/desktop/authorize",
		s.requireUser(http.HandlerFunc(s.handleDesktopAuthorize)))

	mux.HandleFunc("POST /api/desktop/token/challenge", s.handleDesktopChallenge)
	mux.HandleFunc("POST /api/desktop/token", s.handleDesktopToken)
	mux.HandleFunc("POST /api/desktop/refresh", s.handleDesktopRefresh)

	// These two are about sessions that already exist, so they authenticate
	// normally — with the desktop token itself, or a browser cookie.
	mux.Handle("POST /api/desktop/logout",
		s.requireUser(http.HandlerFunc(s.handleDesktopLogout)))
	mux.Handle("GET /api/desktop/sessions",
		s.requireUser(http.HandlerFunc(s.handleDesktopSessions)))
	mux.Handle("DELETE /api/desktop/sessions/{session_id}",
		s.requireUser(http.HandlerFunc(s.handleDesktopRevoke)))
}

// noStore marks a response that must never be written down anywhere.
//
// Every one of these carries a credential or something that becomes one. The
// security middleware already sets Cache-Control; Pragma is here because
// Python sets it and an intermediary old enough to need it is exactly the kind
// that would cache a token.
func noStore(w http.ResponseWriter) {
	w.Header().Set("Pragma", "no-cache")
	w.Header().Set("Referrer-Policy", "no-referrer")
}

// Every refusal is the same sentence, whichever proof failed.
//
// Not vagueness for its own sake: telling a caller that the signature was fine
// but the PKCE verifier was wrong tells an attacker which half of a stolen
// bundle is good. The reason is logged, where an operator can see it and a
// client cannot.
const desktopFailed = "Desktop authorization failed"

func (s *Server) writeDesktopError(w http.ResponseWriter, r *http.Request, op string, err error) {
	if reason := desktopauth.ReasonOf(err); reason != "" {
		s.log.Info("desktop pairing refused",
			slog.String("operation", op), slog.String("reason", reason))
		writeDetail(w, http.StatusBadRequest, desktopFailed)
		return
	}
	s.log.Error("desktop pairing failed",
		slog.String("operation", op), slog.String("error", err.Error()))
	writeDetail(w, http.StatusServiceUnavailable, "Desktop authorization unavailable")
}

// --- the browser confirms -------------------------------------------------

type desktopAuthorizeRequest struct {
	PKCEChallenge string `json:"pkce_challenge"`
	PublicKey     string `json:"public_key"`
	StateHash     string `json:"state_hash"`
	CallbackURI   string `json:"callback_uri"`
	ClientName    string `json:"client_name"`
}

// desktopAuthorizeResponse hands the code back as JSON rather than redirecting.
//
// Python answers this with a 303 to the loopback callback. That cannot work
// from the SPA: the page is served under a Content-Security-Policy with
// `form-action 'self'`, which browsers apply to redirect targets as well as to
// the form's own action — so the redirect to 127.0.0.1 would be blocked. The
// SPA navigates to the callback itself instead.
//
// The desktop client cannot tell the difference. It never sees this response;
// it is blocked on its loopback listener, and all that reaches it is the
// eventual `?code=&state=` GET, unchanged.
type desktopAuthorizeResponse struct {
	Code        string `json:"code"`
	State       string `json:"state"`
	CallbackURI string `json:"callback_uri"`
	ExpiresIn   int    `json:"expires_in"`
}

func (s *Server) handleDesktopAuthorize(w http.ResponseWriter, r *http.Request) {
	var body desktopAuthorizeRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}

	code, err := s.desktop.Authorize(r.Context(), *currentUser(r), desktopauth.AuthorizeInput{
		PKCEChallenge: body.PKCEChallenge,
		PublicKey:     body.PublicKey,
		StateHash:     body.StateHash,
		CallbackURI:   body.CallbackURI,
		ClientName:    body.ClientName,
	})
	if err != nil {
		s.writeDesktopError(w, r, "authorize", err)
		return
	}

	s.log.Info("desktop client authorised",
		slog.String("user", currentUser(r).ID),
		slog.String("client", desktopauth.CollapsedName(body.ClientName)))

	noStore(w)
	writeJSON(w, http.StatusOK, desktopAuthorizeResponse{
		Code: code,
		// Echoed so the client that navigates has everything it needs without
		// re-deriving it from the query string it was rendered with.
		State:       body.StateHash,
		CallbackURI: body.CallbackURI,
		ExpiresIn:   int(desktopauth.AuthorizationTTL.Seconds()),
	})
}

// --- the client proves itself ---------------------------------------------

type desktopChallengeRequest struct {
	Code string `json:"code"`
}

func (s *Server) handleDesktopChallenge(w http.ResponseWriter, r *http.Request) {
	var body desktopChallengeRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	nonce, err := s.desktop.Challenge(r.Context(), body.Code)
	if err != nil {
		s.writeDesktopError(w, r, "challenge", err)
		return
	}
	noStore(w)
	writeJSON(w, http.StatusOK, map[string]string{"nonce": nonce})
}

type desktopTokenRequest struct {
	Code        string `json:"code"`
	Verifier    string `json:"verifier"`
	State       string `json:"state"`
	CallbackURI string `json:"callback_uri"`
	Signature   string `json:"signature"`
}

// credentialsResponse is what a paired client stores. `token_type` is the
// literal "Bearer" the client reads; `expires_in` is seconds.
type credentialsResponse struct {
	AccessToken  string `json:"access_token"`
	RefreshToken string `json:"refresh_token"`
	TokenType    string `json:"token_type"`
	ExpiresIn    int    `json:"expires_in"`
	SessionID    string `json:"session_id"`
}

func credentialsPayload(c *desktopauth.Credentials) credentialsResponse {
	return credentialsResponse{
		AccessToken:  c.AccessToken,
		RefreshToken: c.RefreshToken,
		TokenType:    "Bearer",
		ExpiresIn:    c.ExpiresIn,
		SessionID:    c.SessionID,
	}
}

func (s *Server) handleDesktopToken(w http.ResponseWriter, r *http.Request) {
	var body desktopTokenRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	credentials, err := s.desktop.Exchange(r.Context(), desktopauth.ExchangeInput{
		Code:        body.Code,
		Verifier:    body.Verifier,
		State:       body.State,
		CallbackURI: body.CallbackURI,
		Signature:   body.Signature,
	})
	if err != nil {
		s.writeDesktopError(w, r, "token", err)
		return
	}
	s.log.Info("desktop session issued", slog.String("session_id", credentials.SessionID))

	// Deliberately no Set-Cookie: this is a native client, and a cookie would
	// be a second credential nobody asked for.
	noStore(w)
	writeJSON(w, http.StatusOK, credentialsPayload(credentials))
}

type desktopRefreshRequest struct {
	RefreshToken string `json:"refresh_token"`
	SessionID    string `json:"session_id"`
	Signature    string `json:"signature"`
}

func (s *Server) handleDesktopRefresh(w http.ResponseWriter, r *http.Request) {
	var body desktopRefreshRequest
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	credentials, err := s.desktop.Refresh(r.Context(),
		body.RefreshToken, body.SessionID, body.Signature)
	if err != nil {
		s.writeDesktopError(w, r, "refresh", err)
		return
	}
	noStore(w)
	writeJSON(w, http.StatusOK, credentialsPayload(credentials))
}

// --- managing sessions that exist -----------------------------------------

func (s *Server) handleDesktopLogout(w http.ResponseWriter, r *http.Request) {
	user := currentUser(r)
	// The session id rides in the token's claims for a desktop caller, so a
	// client logs itself out without naming anything.
	sessionID := desktopSessionID(r)
	if sessionID == "" {
		writeDetail(w, http.StatusBadRequest, desktopFailed)
		return
	}
	if err := s.desktop.Revoke(r.Context(), sessionID, user.ID, "logout"); err != nil {
		// A session already gone is not a failed logout — the client wanted it
		// gone and it is.
		if desktopauth.ReasonOf(err) == "" {
			s.writeDesktopError(w, r, "logout", err)
			return
		}
	}
	noStore(w)
	writeJSON(w, http.StatusOK, okResponse{OK: true})
}

type desktopSessionView struct {
	SessionID  string `json:"session_id"`
	ClientName string `json:"client_name"`
	CreatedAt  string `json:"created_at"`
	LastUsedAt string `json:"last_used_at"`
	ExpiresAt  string `json:"expires_at"`
}

func (s *Server) handleDesktopSessions(w http.ResponseWriter, r *http.Request) {
	sessions, err := s.desktop.List(r.Context(), currentUser(r).ID)
	if err != nil {
		s.writeDesktopError(w, r, "sessions", err)
		return
	}

	// The public keys and token hashes stay here: a person deciding whether to
	// end a session needs to recognise it, not to audit it.
	views := make([]desktopSessionView, 0, len(sessions))
	for _, session := range sessions {
		view := desktopSessionView{
			SessionID:  session.ID,
			ClientName: session.ClientName,
			CreatedAt:  users.ISOFormat(session.CreatedAt),
			ExpiresAt:  users.ISOFormat(session.ExpiresAt),
		}
		if session.LastUsedAt != nil {
			view.LastUsedAt = users.ISOFormat(*session.LastUsedAt)
		}
		views = append(views, view)
	}
	noStore(w)
	writeJSON(w, http.StatusOK, map[string]any{"sessions": views})
}

func (s *Server) handleDesktopRevoke(w http.ResponseWriter, r *http.Request) {
	sessionID := r.PathValue("session_id")
	if _, err := url.Parse(sessionID); err != nil || sessionID == "" {
		writeDetail(w, http.StatusBadRequest, desktopFailed)
		return
	}
	err := s.desktop.Revoke(r.Context(), sessionID, currentUser(r).ID, "revoked")
	if err != nil {
		if desktopauth.ReasonOf(err) == "session_not_found" {
			// Scoped to the owner, so somebody else's session is indistinguishable
			// from one that does not exist.
			writeDetail(w, http.StatusNotFound, "Desktop session not found")
			return
		}
		s.writeDesktopError(w, r, "revoke", err)
		return
	}
	noStore(w)
	writeJSON(w, http.StatusOK, okResponse{OK: true})
}

// desktopSessionID reads the session a desktop token belongs to.
func desktopSessionID(r *http.Request) string {
	if claims := currentClaims(r); claims != nil {
		return claims.DesktopSessionID
	}
	return ""
}

// mintDesktopAccess is the Minter the pairing service needs: the same claim
// shape as a browser session, with a different client type and lifetime.
func (s *Server) mintDesktopAccess(user users.User, sessionID string, ttl time.Duration) (string, error) {
	return s.mintToken(user, "desktop", sessionID, ttl)
}
