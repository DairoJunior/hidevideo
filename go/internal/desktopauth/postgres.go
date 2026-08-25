package desktopauth

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Postgres is the pairing tables, ported from
// backend/auth/desktop_session_repository.py.
//
// Two things shape every query here. A miss returns a nil row rather than an
// error, because "no such pending authorization" and "the database is down"
// must not reach a client as the same status — one is a 400 and the other a
// 503. And every write that decides something is a single conditional
// statement rather than a read followed by an update: two clients exchanging
// the same code, or refreshing the same token, race otherwise, and the loser
// has to be told so rather than both being served.
type Postgres struct {
	pool *pgxpool.Pool
}

func NewPostgres(pool *pgxpool.Pool) *Postgres { return &Postgres{pool: pool} }

// --- authorizations -------------------------------------------------------

// CreateAuthorization admits a pending pairing, or returns nil when the caller
// is already holding the maximum.
//
// The sweep first: expired and consumed rows are deleted rather than left to
// accumulate, which is also what keeps the per-user count meaningful. Python
// does the same, and it is why `expired` is unreachable as a state on this
// table even though the constraint permits it.
func (p *Postgres) CreateAuthorization(ctx context.Context, row Authorization, maxPending int) (*Authorization, error) {
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return nil, fmt.Errorf("desktopauth: begin: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	if _, err := tx.Exec(ctx, `
		delete from hidevideo.desktop_authorizations
		 where expires_at <= $1 or state <> 'pending'`, row.CreatedAt); err != nil {
		return nil, fmt.Errorf("desktopauth: sweep: %w", err)
	}

	var pending int
	if err := tx.QueryRow(ctx, `
		select count(*) from hidevideo.desktop_authorizations
		 where user_id = $1 and state = 'pending' and expires_at > $2`,
		row.UserID, row.CreatedAt).Scan(&pending); err != nil {
		return nil, fmt.Errorf("desktopauth: count pending: %w", err)
	}
	if pending >= maxPending {
		// A refusal, not a failure: the caller turns this into a 400 so the
		// client stops rather than retrying into the same wall.
		return nil, nil
	}

	if _, err := tx.Exec(ctx, `
		insert into hidevideo.desktop_authorizations
		    (id, user_id, code_hash, pkce_challenge, public_key, state_hash,
		     callback_uri, client_name, state, created_at, expires_at)
		values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)`,
		row.ID, row.UserID, row.CodeHash, row.PKCEChallenge, row.PublicKey,
		row.StateHash, row.CallbackURI, row.ClientName, row.State,
		row.CreatedAt, row.ExpiresAt); err != nil {
		return nil, fmt.Errorf("desktopauth: insert authorization: %w", err)
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, fmt.Errorf("desktopauth: commit: %w", err)
	}
	return &row, nil
}

const authorizationColumns = `id::text, user_id::text, code_hash, pkce_challenge,
	public_key, state_hash, callback_uri, client_name, state, created_at, expires_at`

func scanAuthorization(row pgx.Row) (*Authorization, error) {
	var a Authorization
	err := row.Scan(&a.ID, &a.UserID, &a.CodeHash, &a.PKCEChallenge, &a.PublicKey,
		&a.StateHash, &a.CallbackURI, &a.ClientName, &a.State, &a.CreatedAt, &a.ExpiresAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &a, nil
}

func (p *Postgres) GetAuthorization(ctx context.Context, codeHash string, now time.Time) (*Authorization, error) {
	found, err := scanAuthorization(p.pool.QueryRow(ctx, `
		select `+authorizationColumns+`
		  from hidevideo.desktop_authorizations
		 where code_hash = $1 and state = 'pending'
		   and consumed_at is null and expires_at > $2`, codeHash, now))
	if err != nil {
		return nil, fmt.Errorf("desktopauth: get authorization: %w", err)
	}
	return found, nil
}

// ConsumeAuthorization is the single-use gate.
//
// One conditional UPDATE ... RETURNING, so two clients racing the same code
// cannot both be served: the second matches no row and gets nil. Doing this as
// a read-then-write would let both pass the read.
func (p *Postgres) ConsumeAuthorization(ctx context.Context, codeHash string, now time.Time) (*Authorization, error) {
	found, err := scanAuthorization(p.pool.QueryRow(ctx, `
		update hidevideo.desktop_authorizations
		   set state = 'consumed', consumed_at = $2
		 where code_hash = $1 and state = 'pending'
		   and consumed_at is null and expires_at > $2
		returning `+authorizationColumns, codeHash, now))
	if err != nil {
		return nil, fmt.Errorf("desktopauth: consume authorization: %w", err)
	}
	return found, nil
}

// --- sessions -------------------------------------------------------------

const sessionColumns = `id::text, family_id::text, user_id::text, public_key,
	client_name, refresh_token_hash, refresh_count, state, revoked_at,
	coalesce(revoked_reason, ''), created_at, last_used_at, expires_at`

func scanSession(row pgx.Row) (*Session, error) {
	var s Session
	err := row.Scan(&s.ID, &s.FamilyID, &s.UserID, &s.PublicKey, &s.ClientName,
		&s.RefreshTokenHash, &s.RefreshCount, &s.State, &s.RevokedAt,
		&s.RevokedReason, &s.CreatedAt, &s.LastUsedAt, &s.ExpiresAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &s, nil
}

// advisoryLock is the key Python takes while admitting a session, so two
// simultaneous pairings cannot both see a count below the cap and both insert.
// Transaction-scoped: it goes when the transaction ends, however it ends.
const advisoryLock = 884215

func (p *Postgres) CreateSession(ctx context.Context, row Session, maxActive int) (*Session, error) {
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return nil, fmt.Errorf("desktopauth: begin: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	if _, err := tx.Exec(ctx, `select pg_advisory_xact_lock($1)`, advisoryLock); err != nil {
		return nil, fmt.Errorf("desktopauth: lock: %w", err)
	}

	// Sweep before counting, so a cap is not held by sessions that have already
	// run out. Lazy rather than scheduled: the only moment the answer matters
	// is the one where somebody is asking for a new session.
	if _, err := tx.Exec(ctx, `
		update hidevideo.desktop_sessions
		   set state = 'expired'
		 where state = 'active' and expires_at <= $1`, row.CreatedAt); err != nil {
		return nil, fmt.Errorf("desktopauth: expire sweep: %w", err)
	}

	var active int
	if err := tx.QueryRow(ctx, `
		select count(*) from hidevideo.desktop_sessions
		 where user_id = $1 and state = 'active' and revoked_at is null
		   and expires_at > $2`, row.UserID, row.CreatedAt).Scan(&active); err != nil {
		return nil, fmt.Errorf("desktopauth: count active: %w", err)
	}
	if active >= maxActive {
		return nil, nil
	}

	if _, err := tx.Exec(ctx, `
		insert into hidevideo.desktop_sessions
		    (id, family_id, user_id, public_key, client_name, refresh_token_hash,
		     refresh_history, refresh_count, state, created_at, last_used_at, expires_at)
		values ($1, $2, $3, $4, $5, $6, '[]'::jsonb, 0, $7, $8, $8, $9)`,
		row.ID, row.FamilyID, row.UserID, row.PublicKey, row.ClientName,
		row.RefreshTokenHash, row.State, row.CreatedAt, row.ExpiresAt); err != nil {
		return nil, fmt.Errorf("desktopauth: insert session: %w", err)
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, fmt.Errorf("desktopauth: commit: %w", err)
	}
	return &row, nil
}

// FindRefresh resolves a presented token to its session, whether it is the
// current one or a spent one.
//
// The history branch is what makes reuse detectable: a token that has been
// rotated away still resolves, and the caller compares it against the current
// hash to tell "this is the live token" from "this is a replay".
//
// Note for later: `refresh_history` is an unbounded JSONB array with no GIN
// index, so the containment branch is a sequential scan once the equality one
// misses — which is exactly the replay path. Python has the same shape. It
// wants an index, or a bounded history, before this table is large.
func (p *Postgres) FindRefresh(ctx context.Context, tokenHash string) (*Session, error) {
	found, err := scanSession(p.pool.QueryRow(ctx, `
		select `+sessionColumns+`
		  from hidevideo.desktop_sessions
		 where refresh_token_hash = $1
		    or refresh_history @> to_jsonb($1::text)
		 limit 1`, tokenHash))
	if err != nil {
		return nil, fmt.Errorf("desktopauth: find refresh: %w", err)
	}
	return found, nil
}

// RotateRefresh replaces the current token and files the old one.
//
// Guarded on the current hash as well as the id, so a rotation that lost a race
// matches nothing rather than overwriting the winner's token. The generation
// cap is in the same condition for the same reason.
func (p *Postgres) RotateRefresh(ctx context.Context, sessionID, currentHash, replacementHash string, expiresAt, now time.Time) (*Session, error) {
	found, err := scanSession(p.pool.QueryRow(ctx, `
		update hidevideo.desktop_sessions
		   set refresh_token_hash = $3,
		       refresh_history = refresh_history || to_jsonb($2::text),
		       refresh_count = refresh_count + 1,
		       last_used_at = $5,
		       expires_at = $4
		 where id = $1 and refresh_token_hash = $2 and state = 'active'
		   and revoked_at is null and expires_at > $5 and refresh_count < $6
		returning `+sessionColumns,
		sessionID, currentHash, replacementHash, expiresAt, now, MaxRefreshGenerations))
	if err != nil {
		return nil, fmt.Errorf("desktopauth: rotate refresh: %w", err)
	}
	return found, nil
}

// RevokeRefreshFamily ends every session descended from one pairing.
//
// Scoped to state='active' as well as revoked_at, which Python's is not: theirs
// can move an already-expired row to 'revoked', losing the record that it had
// simply run out. The reason column still says why, so nothing is lost by being
// precise here.
func (p *Postgres) RevokeRefreshFamily(ctx context.Context, familyID, why string, now time.Time) error {
	if _, err := p.pool.Exec(ctx, `
		update hidevideo.desktop_sessions
		   set state = 'revoked', revoked_at = $3, revoked_reason = $2
		 where family_id = $1 and state = 'active' and revoked_at is null`,
		familyID, why, now); err != nil {
		return fmt.Errorf("desktopauth: revoke family: %w", err)
	}
	return nil
}

// RevokeSession ends one session, scoped to its owner so one account cannot end
// another's. Returns nil when there was nothing live to revoke, which the
// caller treats as "not found" — a repeated logout is not an error.
func (p *Postgres) RevokeSession(ctx context.Context, sessionID, userID, why string, now time.Time) (*Session, error) {
	found, err := scanSession(p.pool.QueryRow(ctx, `
		update hidevideo.desktop_sessions
		   set state = 'revoked', revoked_at = $4, revoked_reason = $3
		 where id = $1 and user_id = $2 and revoked_at is null
		returning `+sessionColumns, sessionID, userID, why, now))
	if err != nil {
		return nil, fmt.Errorf("desktopauth: revoke session: %w", err)
	}
	return found, nil
}

// ListUserSessions is what a person sees when asking which clients are
// connected, so they can end one they do not recognise. Live sessions only:
// a revoked or expired one is not something to act on.
func (p *Postgres) ListUserSessions(ctx context.Context, userID string, now time.Time) ([]Session, error) {
	rows, err := p.pool.Query(ctx, `
		select `+sessionColumns+`
		  from hidevideo.desktop_sessions
		 where user_id = $1 and state = 'active' and revoked_at is null
		   and expires_at > $2
		 order by created_at desc`, userID, now)
	if err != nil {
		return nil, fmt.Errorf("desktopauth: list sessions: %w", err)
	}
	defer rows.Close()

	sessions := []Session{}
	for rows.Next() {
		var s Session
		if err := rows.Scan(&s.ID, &s.FamilyID, &s.UserID, &s.PublicKey, &s.ClientName,
			&s.RefreshTokenHash, &s.RefreshCount, &s.State, &s.RevokedAt,
			&s.RevokedReason, &s.CreatedAt, &s.LastUsedAt, &s.ExpiresAt); err != nil {
			return nil, fmt.Errorf("desktopauth: list sessions: %w", err)
		}
		sessions = append(sessions, s)
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("desktopauth: list sessions: %w", err)
	}
	return sessions, nil
}

// compile-time proof that the concrete store satisfies what the service needs.
var _ Repository = (*Postgres)(nil)
