package jobs

import (
	"context"

	"github.com/jackc/pgx/v5/pgxpool"
)

// reconcilerLock is the advisory lock that makes the sweep single-flight
// across every instance.
//
// Session-level rather than transaction-level, because a pass spans many
// transactions. It is held on one acquired connection and released explicitly;
// if the process dies the connection dies with it and Postgres drops the lock,
// so a crash cannot wedge the sweep permanently.
//
// 884220 is outside both ranges the Python app uses — 884211-884215 for the
// enqueue, uploads and desktop sessions, and 884300 upwards for the media
// validation slots.
const reconcilerLock = 884220

// Leases hands out the exclusive right to sweep.
type Leases struct{ pool *pgxpool.Pool }

func NewLeases(pool *pgxpool.Pool) *Leases { return &Leases{pool: pool} }

// TryLock takes the reconciler lease without waiting.
//
// Non-blocking on purpose: if another instance is mid-pass there is nothing
// useful to do, and queueing behind it would only pile up sweeps that each
// find the work already done.
func (l *Leases) TryLock(ctx context.Context) (func(), bool, error) {
	conn, err := l.pool.Acquire(ctx)
	if err != nil {
		return nil, false, err
	}

	var acquired bool
	if err := conn.QueryRow(ctx, `select pg_try_advisory_lock($1)`, reconcilerLock).Scan(&acquired); err != nil {
		conn.Release()
		return nil, false, err
	}
	if !acquired {
		conn.Release()
		return nil, false, nil
	}

	return func() {
		// Best effort: a failed unlock is released anyway when the connection
		// is closed, and there is nothing useful to do about it here.
		_, _ = conn.Exec(context.WithoutCancel(ctx), `select pg_advisory_unlock($1)`, reconcilerLock)
		conn.Release()
	}, true, nil
}
