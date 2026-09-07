// Package authstore holds the durable state that guards a session: the
// brute-force counters, the revocation list, and the desktop-session binding.
//
// All three live in Postgres rather than in memory precisely so they survive a
// restart and are shared between processes — including, during the cutover,
// between the Python app and this one. A lockout that only one stack could see
// would be no lockout at all.
package authstore

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Thresholds from backend/auth/postgres_login_attempt_repository.py. Both
// stacks read the same rows, so these have to match or a user would see a
// different lockout depending on which one answered.
const (
	maxFailures    = 5
	failureWindow  = 5 * time.Minute
	lockoutPeriod  = 15 * time.Minute
	clientKeyLimit = 128
)

// Attempts implements the login rate limiter.
type Attempts struct {
	pool *pgxpool.Pool
	now  func() time.Time
}

func NewAttempts(pool *pgxpool.Pool) *Attempts {
	return &Attempts{pool: pool, now: func() time.Time { return time.Now().UTC() }}
}

// IsLocked reports how long the identity is locked out for, zero when it is
// not. The identity is (username, client address) — locking on the username
// alone would let anyone lock a known account out on demand.
func (a *Attempts) IsLocked(ctx context.Context, username, ip string) (time.Duration, error) {
	name, client := identity(username, ip)

	var lockedUntil *time.Time
	err := a.pool.QueryRow(ctx, `
		select locked_until
		  from hidevideo.login_attempts
		 where normalized_username = $1 and client_key = $2`, name, client).Scan(&lockedUntil)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return 0, nil
		}
		return 0, err
	}
	if lockedUntil == nil {
		return 0, nil
	}
	if remaining := lockedUntil.Sub(a.now()); remaining > 0 {
		return remaining, nil
	}
	return 0, nil
}

// RecordFailure counts a bad attempt and starts a lockout at the threshold.
//
// The read is FOR UPDATE inside a transaction because two concurrent attempts
// would otherwise both read the same count and each write "n+1", letting an
// attacker spend failures faster than they are counted.
func (a *Attempts) RecordFailure(ctx context.Context, username, ip string) error {
	name, client := identity(username, ip)
	now := a.now()

	tx, err := a.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var (
		failures      int
		windowStarted time.Time
		found         bool
	)
	err = tx.QueryRow(ctx, `
		select failure_count, window_started_at
		  from hidevideo.login_attempts
		 where normalized_username = $1 and client_key = $2
		 for update`, name, client).Scan(&failures, &windowStarted)
	switch {
	case err == nil:
		found = true
	case errors.Is(err, pgx.ErrNoRows):
	default:
		return err
	}

	if !found || now.Sub(windowStarted) >= failureWindow {
		// A stale window is not evidence of an attack in progress; start over
		// rather than accumulating failures forever.
		failures, windowStarted = 1, now
	} else {
		failures++
	}

	var lockedUntil *time.Time
	if failures >= maxFailures {
		until := now.Add(lockoutPeriod)
		lockedUntil = &until
		// Python resets the counter when it locks, so the lockout itself is
		// the state and the next window starts clean when it lapses.
		failures, windowStarted = 0, now
	}

	if _, err := tx.Exec(ctx, `
		insert into hidevideo.login_attempts
			(normalized_username, client_key, failure_count, window_started_at, locked_until, updated_at)
		values ($1, $2, $3, $4, $5, $6)
		on conflict on constraint uq_login_attempts_identity do update
		   set failure_count = excluded.failure_count,
		       window_started_at = excluded.window_started_at,
		       locked_until = excluded.locked_until,
		       updated_at = excluded.updated_at`,
		name, client, failures, windowStarted, lockedUntil, now); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// RecordSuccess clears the counters for the identity.
func (a *Attempts) RecordSuccess(ctx context.Context, username, ip string) error {
	name, client := identity(username, ip)
	_, err := a.pool.Exec(ctx, `
		delete from hidevideo.login_attempts
		 where normalized_username = $1 and client_key = $2`, name, client)
	return err
}

// identity normalises the pair the counters are keyed on. client_key is a
// varchar(128), so an oversized forwarded address is truncated rather than
// failing the insert — the same truncation Python applies.
func identity(username, ip string) (string, string) {
	name := strings.ToLower(strings.TrimSpace(username))
	if len(ip) > clientKeyLimit {
		ip = ip[:clientKeyLimit]
	}
	return name, ip
}
