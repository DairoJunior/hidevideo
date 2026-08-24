package authstore

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/DairoJunior/hidevideo/go/internal/authcrypto"
	"github.com/DairoJunior/hidevideo/go/internal/ids"
)

// Sessions is the server-side half of session validity: the revocation list
// that makes logout mean something, and the desktop-session binding that makes
// a desktop token revocable from the server.
//
// The token itself is stateless (HS256, twelve hours), so without these checks
// a leaked or logged-out cookie would keep working until it expired.
type Sessions struct {
	pool *pgxpool.Pool
	now  func() time.Time
	// newID mints the sessions.id primary key. Injected so tests can pin it.
	newID func() (string, error)
}

func NewSessions(pool *pgxpool.Pool, newID func() (string, error)) *Sessions {
	return &Sessions{
		pool:  pool,
		now:   func() time.Time { return time.Now().UTC() },
		newID: newID,
	}
}

// Revoke records a logout. Keyed on sha256(jti) — the raw token id is never
// stored, so a dump of this table cannot be replayed as a set of sessions.
//
// Upserts on token_hash because a client may send logout more than once and
// the second call must not fail; the existing row simply keeps its revocation.
func (s *Sessions) Revoke(ctx context.Context, tokenID, userID string, expiresAt time.Time) error {
	if tokenID == "" || userID == "" {
		return nil
	}
	id, err := s.newID()
	if err != nil {
		return err
	}
	now := s.now()
	_, err = s.pool.Exec(ctx, `
		insert into hidevideo.sessions
			(id, user_id, token_hash, created_at, expires_at, revoked_at, revoked_reason)
		values ($1, $2, $3, $4, $5, $4, 'logout')
		on conflict (token_hash) do update
		   set revoked_at = $4, revoked_reason = 'logout'`,
		id, userID, authcrypto.RevocationKey(tokenID), now, expiresAt)
	return err
}

// IsRevoked reports whether a token id has been revoked and has not yet
// expired.
//
// The expires_at filter matches Python: once a token is past its own expiry the
// signature check already rejects it, so the row stops mattering and can be
// swept without changing behaviour.
func (s *Sessions) IsRevoked(ctx context.Context, tokenID string) (bool, error) {
	if tokenID == "" {
		return false, nil
	}
	var revokedAt *time.Time
	err := s.pool.QueryRow(ctx, `
		select revoked_at
		  from hidevideo.sessions
		 where token_hash = $1 and expires_at > $2`,
		authcrypto.RevocationKey(tokenID), s.now()).Scan(&revokedAt)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return false, nil
		}
		return false, err
	}
	return revokedAt != nil, nil
}

// DesktopSessionActive binds a desktop bearer token to its persisted, revocable
// session row — the port of
// backend/auth/dependencies.py::require_active_desktop_session.
//
// Desktop tokens are long-lived and sit on machines out in the field, so this
// is what lets an admin cut one off. A malformed or unknown session id is not
// active; so is one that is revoked, expired, or in any state but 'active'.
func (s *Sessions) DesktopSessionActive(ctx context.Context, sessionID, userID string, now time.Time) (bool, error) {
	if !ids.IsUUID(sessionID) || !ids.IsUUID(userID) {
		return false, nil
	}
	var (
		state     string
		revokedAt *time.Time
		expiresAt *time.Time
	)
	err := s.pool.QueryRow(ctx, `
		select state, revoked_at, expires_at
		  from hidevideo.desktop_sessions
		 where id = $1 and user_id = $2`, sessionID, userID).Scan(&state, &revokedAt, &expiresAt)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return false, nil
		}
		return false, err
	}
	if state != "active" || revokedAt != nil || expiresAt == nil {
		return false, nil
	}
	// Python compares expires_at <= now, i.e. the instant of expiry is already
	// too late. Match that boundary.
	return expiresAt.After(now), nil
}
