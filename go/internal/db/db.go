// Package db owns the Postgres pool and the readiness gate.
package db

import (
	"context"
	"errors"
	"strconv"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// Readiness mirrors backend/persistence/database.py's DatabaseReadiness so
// /health/ready can return the same JSON the Python app returns. The reason
// strings are part of that contract — an operator's dashboards and the
// maintenance-page middleware key off them.
type Readiness struct {
	Ready    bool
	Reason   string
	Revision string
}

// Reason values, matching the Python implementation exactly.
//
// ReasonMigrationPending covers both directions: a schema behind the revision
// this binary was written against, and one it cannot order against that
// revision at all. It does not cover a schema *ahead* of it, which is now
// served — see revisionAtLeast.
const (
	ReasonReady            = "ready"
	ReasonUnreachable      = "database_unreachable"
	ReasonMigrationPending = "migration_required"
)

// Pool wraps a pgx pool with the readiness check.
type Pool struct {
	pool             *pgxpool.Pool
	expectedRevision string
}

// Open prepares the pool. It deliberately does *not* require the database to
// be reachable.
//
// A malformed DSN is a configuration error and fatal — the process can never
// work. An unreachable database is a transient condition: the Python app boots
// and serves a maintenance response in that case, and a server that refused to
// start would turn a brief database blip during a rollout into a failed deploy.
// pgxpool connects lazily, so the pool becomes usable the moment the database
// returns, and /health/ready reports the state until then.
//
// The pool is kept deliberately small. Supabase sits behind a connection
// pooler and the Python app already runs with 5+2 per process; a Go server
// with a large pool would happily exhaust the shared budget that the workers
// and the Python app also draw on.
func Open(databaseURL, expectedRevision string) (*Pool, error) {
	cfg, err := pgxpool.ParseConfig(databaseURL)
	if err != nil {
		// pgx includes the complete input in parse errors, which would put the
		// database password into application logs at startup.
		return nil, errors.New("invalid DATABASE_URL")
	}
	cfg.MaxConns = 8
	// Hold nothing open while idle, so an unreachable database does not keep a
	// failing connection attempt in flight.
	cfg.MinConns = 0
	cfg.MaxConnLifetime = 30 * time.Minute
	cfg.MaxConnIdleTime = 5 * time.Minute

	pool, err := pgxpool.NewWithConfig(context.Background(), cfg)
	if err != nil {
		return nil, err
	}
	return &Pool{pool: pool, expectedRevision: expectedRevision}, nil
}

// revisionAtLeast reports whether the schema at current is one this binary can
// serve: the revision it was written against, or a later one.
//
// Exact equality was the earlier rule, and it made every schema move an outage
// in both directions. Migrating to 0012 took every running 0011 binary out of
// service; deploying an 0012 binary before the migration did the same in
// reverse. There was no ordering without a window, and no rollback across a
// migration at all — which is the failure that reads as a working deploy, since
// the operator sees a running machine, a passing /health/live, and every API
// call returning 503.
//
// What the looser rule gives up is the guarantee that a binary never meets a
// schema it does not know, so it holds only while migrations are additive:
// expand/contract, where a column or table is added in one release and removed
// only once no binary that reads it is still running. A migration that drops or
// renames something a live revision uses will now pass this gate. That
// discipline is the price of the rule, and it is written down in
// deploy/fly/README.md rather than only here.
//
// Anything that is not a plain revision number on both sides falls back to
// exact equality. Alembic revisions here are zero-padded integers, but nothing
// enforces that, and a pair this cannot order is a pair it must not guess about.
//
// Kept in lockstep with backend/persistence/database.py's _revision_at_least.
func revisionAtLeast(current, expected string) bool {
	currentNumber, currentErr := strconv.Atoi(current)
	expectedNumber, expectedErr := strconv.Atoi(expected)
	if currentErr != nil || expectedErr != nil {
		return current == expected
	}
	return currentNumber >= expectedNumber
}

// Pool exposes the underlying pool for query code in other packages.
func (p *Pool) Pool() *pgxpool.Pool { return p.pool }

func (p *Pool) Close() { p.pool.Close() }

// Check reports whether the database is reachable and on the expected schema.
//
// Never returns an error: an unreachable database is a readiness *state* the
// caller reports as 503, not a failure to be handled separately. That mirrors
// the Python behaviour, where the app serves a maintenance page rather than
// crashing.
func (p *Pool) Check(ctx context.Context) Readiness {
	var revision *string

	// Unqualified table name, exactly as Python queries it. Alembic keeps
	// alembic_version in `public` while everything else lives in the private
	// `hidevideo` schema; resolving it through search_path rather than
	// hardcoding a schema keeps the two implementations agreeing even if a
	// deployment relocates it.
	err := p.pool.QueryRow(ctx, "select version_num from alembic_version").Scan(&revision)
	switch {
	case err != nil && errors.Is(err, context.Canceled):
		return Readiness{Ready: false, Reason: ReasonUnreachable}
	case err != nil && isNoRows(err):
		// Reachable, but nothing has been migrated yet.
		return Readiness{Ready: false, Reason: ReasonMigrationPending}
	case err != nil:
		return Readiness{Ready: false, Reason: ReasonUnreachable}
	}

	current := ""
	if revision != nil {
		current = *revision
	}
	if !revisionAtLeast(current, p.expectedRevision) {
		return Readiness{Ready: false, Reason: ReasonMigrationPending, Revision: current}
	}
	return Readiness{Ready: true, Reason: ReasonReady, Revision: current}
}
